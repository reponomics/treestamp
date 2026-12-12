"""Open and edit a document against one immutable repository snapshot."""

from __future__ import annotations

import asyncio
import base64
import json
import posixpath
import time
import uuid
from collections import Counter
from dataclasses import asdict, dataclass, replace
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from urllib.parse import urlencode

from treestamp.artifacts import Artifact, parse_artifact
from treestamp.codec import format_counts, render_tree
from treestamp.document import (
    Document,
    SelectionRequired,
    extract_region,
    generate_treestamp_id,
    prepare_content,
    render_region,
    validate_source_tree,
    validate_treestamp_id,
)
from treestamp.errors import MarkerError
from treestamp.maintenance import update
from treestamp.model import (
    KIND_SYMLINK,
    Settings,
    path_value,
    read_path_value,
    repo_path,
    tree_path,
    validate_path,
)
from treestamp.reconcile import Reconciliation
from treestamp.session import TreeSession
from treestamp.sources import tree_from_records
from treestamp.svg import SvgAppearance
from treestamp_web.cache import Snapshot, SnapshotCache
from treestamp_web.envelope import Envelope as Envelope
from treestamp_web.errors import PreviewError as PreviewError
from treestamp_web.examples import bundled_default_branch, bundled_tree
from treestamp_web.github import BODY_CAP, TooLargeError
from treestamp_web.links import LinkError, Repository, parse_link, repository
from treestamp_web.source_selection import (
    artifact_baseline,
    candidate_payload,
    captured_region,
    identifier_candidate,
    record_region_provenance,
    validate_captured_source,
    validate_identifier_change,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from treestamp.model import Node
    from treestamp_web.config import Config
    from treestamp_web.github import GitHubClient, Resolved
    from treestamp_web.placement import PlacementRequest

DEFAULT_DOCUMENT = "README.md"
DOCUMENT_CAP = 1024 * 1024
OPEN_NOTICE = "Treestamp updated"
SVG_NOTICE = "Treestamp loaded from SVG metadata."
OPERATIONS = (
    "restore",
    "reset",
    "present",
    "toggle",
    "expand",
    "collapse",
    "hide",
    "unhide",
    "unhide_all",
    "annotate",
    "identifier",
    "assign_identifier",
)
PARAMETERS = (
    "url",
    "owner",
    "repo",
    "ref",
    "root",
    "document",
    "id",
    "region",
    "no_id",
)


def _path_text(value: object, what: str) -> str:
    try:
        return read_path_value(value)
    except MarkerError as exc:
        raise PreviewError(400, "invalid_state", f"{what}: {exc}") from None


def _display(value: str) -> str:
    return value.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


def _root(raw: str | None) -> str:
    # Normalize dialog spelling without resolving '..' before validation.
    root = PurePosixPath(raw or ".").as_posix()
    try:
        Settings(root=root)
    except MarkerError as exc:
        raise PreviewError(400, "invalid_settings", f"invalid root: {exc}") from None
    return root


def _document(raw: str | None) -> str:
    if raw == "":
        return ""
    document = DEFAULT_DOCUMENT if raw is None else raw
    try:
        validate_path(document)
    except MarkerError as exc:
        raise PreviewError(
            400, "invalid_settings", f"invalid document: {exc}"
        ) from None
    if posixpath.normpath(document) != document:
        raise PreviewError(
            400, "invalid_settings", "document must be a normalized path"
        )
    return document


def _treestamp_id(value: object) -> str | None:
    try:
        return validate_treestamp_id(value)
    except MarkerError as exc:
        raise PreviewError(400, "invalid_settings", str(exc)) from None


def _region_index(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        try:
            value = int(value)
        except ValueError:
            raise PreviewError(
                400, "invalid_settings", "region must be a positive integer"
            ) from None
    if type(value) is not int or value < 1:
        raise PreviewError(400, "invalid_settings", "region must be a positive integer")
    return value


@dataclass(frozen=True)
class PreviewRequest:
    repository: Repository
    root: str = "."
    document: str = DEFAULT_DOCUMENT
    explicit_document: bool = False
    notice: str | None = None
    treestamp_id: str | None = None
    region_index: int | None = None
    no_id: bool = False


def parse_request(params: Mapping[str, str | None]) -> PreviewRequest:
    unknown = params.keys() - set(PARAMETERS)
    if unknown:
        raise PreviewError(
            400, "invalid_settings", f"unknown parameters: {', '.join(sorted(unknown))}"
        )
    url, owner, name, ref = (params.get(k) for k in ("url", "owner", "repo", "ref"))
    notice = None
    try:
        if url:
            parsed = parse_link(url)
            repo, notice = parsed.repository, parsed.notice
        elif owner and name:
            repo = repository(owner, name, ref or "HEAD")
        else:
            raise LinkError("Provide a repository link, or an owner and repo.")
    except LinkError as exc:
        raise PreviewError(400, "invalid_link", str(exc)) from None
    if repo.ref != "HEAD" and not repo.pinned:
        raise PreviewError(
            400,
            "invalid_link",
            "branches and tags are not supported; the editor reads the default branch",
        )
    return _source_request(repo, params, notice)


def _source_request(
    repo: Repository, params: Mapping[str, str | None], notice: str | None
) -> PreviewRequest:
    identity = _treestamp_id(params.get("id"))
    region_index = _region_index(params.get("region"))
    if identity is not None and region_index is not None:
        raise PreviewError(
            400, "invalid_settings", "id and region are mutually exclusive"
        )
    if params.get("document") == "" and region_index is not None:
        raise PreviewError(
            400, "invalid_settings", "region selects an existing document"
        )
    no_id = params.get("no_id", "false")
    if no_id not in ("true", "false"):
        raise PreviewError(400, "invalid_settings", "no_id must be a boolean")
    if no_id == "true" and (identity is not None or region_index is not None):
        raise PreviewError(
            400, "invalid_settings", "no_id cannot be combined with a selector"
        )
    return PreviewRequest(
        repo,
        _root(params.get("root")),
        _document(params.get("document")),
        bool(params.get("document")),
        notice,
        identity,
        region_index,
        no_id == "true",
    )


def parse_preview_body(data: object) -> PreviewRequest:
    """Decode explicit source identities before applying ordinary Open validation."""
    if not isinstance(data, dict):
        raise PreviewError(400, "invalid_settings", "request body must be an object")
    params: dict[str, str | None] = {}
    for name, value in data.items():
        if name == "no_id" and type(value) is bool:
            params[name] = str(value).lower()
        elif name == "region" and type(value) is int:
            params[name] = str(value)
        elif name in ("root", "document"):
            params[name] = _path_text(value, name)
        elif isinstance(value, str):
            params[name] = value
        else:
            raise PreviewError(400, "invalid_settings", f"{name} must be a string")
    return parse_request(params)


@dataclass(frozen=True)
class Operation:
    type: str
    path: str = ""
    text: str = ""

    @classmethod
    def from_dict(cls, data: object) -> Operation:
        if not isinstance(data, dict) or data.get("type") not in OPERATIONS:
            raise PreviewError(
                400, "invalid_op", f"op.type must be one of {', '.join(OPERATIONS)}"
            )
        if data.keys() - {"type", "path", "text"}:
            raise PreviewError(400, "invalid_op", "unknown operation fields")
        path = _path_text(data.get("path", ""), "op.path")
        text = data.get("text", "")
        if not isinstance(text, str):
            raise PreviewError(400, "invalid_op", "op.text must be a string")
        return cls(str(data["type"]), path, text)

    def apply(self, session: TreeSession) -> None:
        actions = {
            "toggle": session.toggle,
            "expand": session.expand,
            "collapse": session.collapse,
            "hide": session.hide,
            "unhide": session.unhide,
        }
        try:
            if self.type in actions:
                actions[self.type](self.path)
            elif self.type == "unhide_all":
                session.unhide_all()
            elif self.type == "annotate":
                session.set_annotation(self.path, self.text)
        except MarkerError as exc:
            raise PreviewError(400, "invalid_op", str(exc)) from None


@dataclass(frozen=True)
class OpRequest:
    repository: Repository
    root: str
    envelope: Envelope
    op: Operation
    reveal: bool = False
    document: str = DEFAULT_DOCUMENT
    treestamp_id: str | None = None
    region_index: int | None = None


def _draft_identifier(request: OpRequest, snapshot: Snapshot) -> str | None:
    if request.op.type == "reset":
        return request.envelope.initial_id
    if request.op.type == "identifier":
        return request.op.text or None
    if request.op.type == "assign_identifier":
        return identifier_candidate(snapshot, request.envelope)
    return request.envelope.draft_id


def _fresh_identifier(request: PreviewRequest) -> str | None:
    if request.treestamp_id is not None:
        return request.treestamp_id
    return None if request.no_id else generate_treestamp_id()


def _source(
    repo: Repository,
    commit: str,
    root: str,
    document: str,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> dict[str, object]:
    return {
        "owner": repo.owner,
        "repo": repo.name,
        "commit": commit,
        "root": path_value(root),
        "document": path_value(document),
        **({"id": treestamp_id} if treestamp_id is not None else {}),
        **({"region": region_index} if region_index is not None else {}),
    }


def _operation_repository(data: Mapping[str, object]) -> Repository:
    owner, name, ref = (data.get(k) for k in ("owner", "repo", "ref"))
    if not all(isinstance(v, str) and v for v in (owner, name, ref)):
        raise PreviewError(400, "invalid_link", "owner, repo, and ref are required")
    try:
        repo = repository(str(owner), str(name), str(ref))
    except LinkError as exc:
        raise PreviewError(400, "invalid_link", str(exc)) from None
    if not repo.pinned:
        raise PreviewError(400, "invalid_link", "ref must be a 40-character commit id")
    return repo


def parse_op_request(data: object) -> OpRequest:
    if not isinstance(data, dict):
        raise PreviewError(400, "invalid_op", "request body must be an object")
    if data.keys() - {
        "owner",
        "repo",
        "ref",
        "root",
        "document",
        "state",
        "op",
        "reveal",
        "id",
        "region",
    }:
        raise PreviewError(400, "invalid_op", "unknown request fields")
    repo = _operation_repository(data)
    root = _root(_path_text(data.get("root", "."), "root"))
    document = _document(_path_text(data.get("document", DEFAULT_DOCUMENT), "document"))
    identity = _treestamp_id(data.get("id"))
    region_index = _region_index(data.get("region"))
    op = Operation.from_dict(data.get("op"))
    envelope = Envelope.from_dict(data.get("state"))
    if (
        envelope.source
        != _source(repo, repo.ref, root, document, identity, region_index)
        or envelope.curation.settings.root != root
        or (
            envelope.initial_curation is not None
            and envelope.initial_curation.settings.root != root
        )
    ):
        raise PreviewError(
            400, "invalid_state", "session source does not match the request"
        )
    reveal = data.get("reveal", False)
    if not isinstance(reveal, bool):
        raise PreviewError(400, "invalid_op", "reveal must be a boolean")
    return OpRequest(repo, root, envelope, op, reveal, document, identity, region_index)


def _row(session: TreeSession, node: Node, depth: int) -> dict[str, object]:
    row: dict[str, object] = {
        "path": path_value(node.path),
        "key": node.path.encode("utf-8", "surrogateescape").hex(),
        "name": _display(node.name) if node.path else ".",
        "kind": node.kind,
        "depth": depth,
        "annotation": session.annotations.get(node.path, ""),
        "hidden": bool(node.path) and session.is_hidden(node.path),
    }
    if node.is_dir:
        files, dirs = session.immediate_counts(node.path)
        row["collapsed"] = bool(node.path) and session.is_visibly_collapsed(node.path)
        row["files"], row["dirs"] = files, dirs
        row["counts"] = format_counts(
            files if session.show_counts else None,
            dirs if session.show_counts else None,
        )
    if node.kind == KIND_SYMLINK and node.target is not None:
        row["target"] = _display(node.target)
    return row


def _rows(session: TreeSession, reveal: bool) -> list[dict[str, object]]:
    session.show_hidden = reveal
    try:
        return [_row(session, node, depth) for node, depth in session.visible_rows()]
    finally:
        session.show_hidden = False


@dataclass(frozen=True)
class Preview:
    repository: Repository
    commit: str
    tree_id: str
    root: str
    settings: Settings
    entries: int
    root_children: int
    tree: str
    region: str
    warnings: list[str]
    state: dict[str, object]
    rows: list[dict[str, object]]
    document: str
    loaded: bool
    dirty: bool
    notice: str | None = None
    default_branch: str | None = None
    placement: dict[str, object] | None = None
    source_format: str = "markdown"
    svg_appearance: SvgAppearance = SvgAppearance()

    def permalink(self, public_base_url: str | None) -> str:
        root, document = path_value(self.root), path_value(self.document)
        query = {"root": root} if isinstance(root, str) else {}
        if isinstance(document, str) and document != DEFAULT_DOCUMENT:
            query["document"] = document
        source = self.state.get("source")
        if isinstance(source, dict):
            if type(source.get("region")) is int:
                query["region"] = str(source["region"])
            elif isinstance(source.get("id"), str):
                query["id"] = source["id"]
        path = (
            f"/{self.repository.owner}/{self.repository.name}@{self.commit}"
            f"?{urlencode(query)}"
        )
        if not isinstance(root, str) or not isinstance(document, str):
            encoded = json.dumps(self.state, ensure_ascii=True).encode("ascii")
            fragment = base64.urlsafe_b64encode(encoded).decode("ascii").rstrip("=")
            path += "#s=" + fragment
        return f"{public_base_url.rstrip('/')}{path}" if public_base_url else path

    def to_dict(self, public_base_url: str | None) -> dict[str, object]:
        settings: dict[str, object] = asdict(self.settings)
        settings["root"] = path_value(self.settings.root)
        result: dict[str, object] = {
            "repository": {
                "owner": self.repository.owner,
                "name": self.repository.name,
                "url": self.repository.url,
                "default_branch": self.default_branch,
            },
            "ref": {
                "requested": self.repository.ref,
                "commit": self.commit,
                "tree": self.tree_id,
            },
            "root": path_value(self.root),
            "document": path_value(self.document),
            "loaded": self.loaded,
            "dirty": self.dirty,
            "notice": self.notice,
            "settings": settings,
            "entries": self.entries,
            "root_children": self.root_children,
            "tree": self.tree,
            "region": self.region,
            "warnings": list(self.warnings),
            "permalink": self.permalink(public_base_url),
            "state": self.state,
            "rows": self.rows,
            "source_format": self.source_format,
            "svg_appearance": asdict(self.svg_appearance),
        }
        if self.placement is not None:
            result["placement"] = self.placement
        return result


@dataclass
class _Target:
    resolved: Resolved
    root: str
    node: Node
    default_branch: str | None = None


def _browse_entries(root: Node) -> list[dict[str, object]]:
    """Expose source structure without reading document or symlink contents."""
    entries: list[dict[str, object]] = []
    pending: list[tuple[Node, str | None]] = [(root, None)]
    while pending:
        node, parent = pending.pop()
        path = node.path or "."
        kind = "dir" if node.is_dir else "file" if node.kind == "file" else "other"
        entries.append(
            {
                "path": path_value(path),
                "parent": path_value(parent) if parent is not None else None,
                "name": path_value(node.name),
                "kind": kind,
            }
        )
        pending.extend((child, path) for child in reversed(node.children))
    return entries


def _require_new_root(snapshot: Snapshot, root: str) -> None:
    if root != "." and not any(
        row.path == root or row.path.startswith(root + "/") for row in snapshot.records
    ):
        raise PreviewError(
            404,
            "root_not_found",
            f"Tree root {_display(root)!r} does not exist in this repository snapshot.",
        )


def _check_plain_document(content: bytes, document: str) -> None:
    try:
        content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise PreviewError(
            422, "curation", f"{_display(document)} is not a UTF-8 text document."
        ) from None
    if b"\0" in content:
        raise PreviewError(
            422, "curation", f"{_display(document)} is not a text document."
        )


def _loaded_document(
    content: bytes, request: PreviewRequest
) -> tuple[Artifact, bytes, int | None] | None:
    try:
        parsed = parse_artifact(
            content,
            location=request.document,
            allow_absent=True,
            treestamp_id=request.treestamp_id,
            region_index=request.region_index,
        )
        if parsed is not None:
            baseline = artifact_baseline(parsed, content)
            region = captured_region(
                parsed, content, explicit_region=request.region_index is not None
            )
            return parsed, baseline, region
    except SelectionRequired:
        raise
    except MarkerError as exc:
        raise PreviewError(422, "curation", str(exc)) from None
    if request.explicit_document:
        _check_plain_document(content, request.document)
        raise PreviewError(
            422,
            "document_has_no_treestamp",
            f"No treestamp found in {_display(request.document)}.",
        )
    return None


class PreviewService:
    def __init__(
        self,
        client: GitHubClient,
        config: Config,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._client, self._config = client, config
        self._snapshots = SnapshotCache(config, clock)

    def stats(self) -> dict[str, int]:
        return self._snapshots.stats()

    def close(self) -> None:
        self._snapshots.close()

    async def browse(self, repo: Repository) -> dict[str, object]:
        snapshot, acquired = await self._preview_snapshot(repo)
        entries = _browse_entries(tree_from_records(snapshot.records))
        if acquired:
            self._snapshots.put(repo, snapshot)
        return {
            "repository": {"owner": repo.owner, "name": repo.name},
            "entries": entries,
        }

    async def preview(self, request: PreviewRequest) -> Preview:
        repo = request.repository
        snapshot, acquired = await self._preview_snapshot(repo)
        loaded = await self._load_opening_document(snapshot, request, acquired)
        if loaded is not None and request.no_id:
            raise PreviewError(
                400, "invalid_settings", "no_id applies only to a fresh treestamp"
            )
        selected_document = request.document if loaded is not None else ""
        root = request.root if loaded is None else loaded[0].document.settings.root
        if loaded is None:
            _require_new_root(snapshot, root)
        # A region chooser continues an explicit open against cached, validated
        # document bytes. Resolve remaining facts only by this pinned tree's SHAs;
        # ordinary operations and restores remain strictly cache-only.
        acquire_target = (
            acquired or loaded is not None and request.region_index is not None
        )
        if acquire_target and not acquired:
            snapshot = replace(
                snapshot,
                blobs=dict(snapshot.blobs),
                region_documents=set(snapshot.region_documents),
            )
        if loaded is not None and loaded[2] is not None:
            record_region_provenance(snapshot, selected_document, loaded[0])
        target = await self._target(repo, snapshot, root, acquire_target)
        result = self._compose_opening(request, snapshot, target, loaded)
        if acquire_target:
            self._snapshots.put(repo, snapshot)
        return result

    async def _load_opening_document(
        self, snapshot: Snapshot, request: PreviewRequest, acquired: bool
    ) -> tuple[Artifact, bytes, int | None] | None:
        try:
            return await self._load_document(snapshot, request, acquired)
        except SelectionRequired as exc:
            if acquired:
                self._snapshots.put(request.repository, snapshot)
            raise PreviewError(
                409,
                "selection_required",
                str(exc),
                extra={
                    "candidates": candidate_payload(exc.choices),
                    "source": {
                        "owner": request.repository.owner,
                        "repo": request.repository.name,
                        "ref": snapshot.resolved.commit,
                        "root": path_value(request.root),
                        "document": path_value(request.document),
                    },
                },
            ) from None

    def _compose_opening(
        self,
        request: PreviewRequest,
        snapshot: Snapshot,
        target: _Target,
        loaded: tuple[Artifact, bytes, int | None] | None,
    ) -> Preview:
        root = target.root
        settings = (
            Settings(root=root) if loaded is None else loaded[0].document.settings
        )
        self._preflight(target.node, settings)
        if loaded is None:
            session = TreeSession(target.node, Settings(root=root))
            baseline = None
            identifier = _fresh_identifier(request)
            selected_document = ""
            appearance = None
            warnings: list[str] = []
        else:
            artifact, baseline, _ = loaded
            document = artifact.document
            identifier = document.id
            selected_document = request.document
            appearance = artifact.appearance if artifact.format == "svg" else None
            warnings = list(artifact.warnings)
            hidden = frozenset(tree_path(path, root) for path in document.hidden)
            curated = update(
                document.tree, target.node, document.settings, hidden=hidden
            )
            session = TreeSession(target.node, document.settings, curated, hidden)
        envelope = Envelope(
            session.state(),
            _source(
                request.repository,
                snapshot.resolved.commit,
                root,
                selected_document,
                identifier,
                loaded[2] if loaded is not None else None,
            ),
            baseline,
            str(uuid.uuid4()),
            initial_curation=session.state(),
            svg_appearance=appearance,
            draft_id=identifier,
            initial_id=identifier,
        )
        result = self._compose(
            request.repository,
            target,
            session,
            selected_document,
            envelope,
            opening=True,
            warnings=([request.notice] if request.notice else []) + warnings,
        )
        if loaded is not None:
            from treestamp_web.placement import summary

            review = Reconciliation(loaded[0].document.tree, session)
            if review.total:
                result = replace(result, placement=summary(review, session))
        return result

    async def apply(self, request: OpRequest) -> Preview:
        snapshot = self._cached_snapshot(request.repository)
        if snapshot is None:
            raise _snapshot_unavailable()
        validate_captured_source(snapshot, request.envelope)
        target = await self._target(request.repository, snapshot, request.root, False)
        initial = request.envelope.initial_curation or request.envelope.curation
        self._preflight(target.node, request.envelope.curation.settings)
        self._preflight(target.node, initial.settings)
        try:
            initial_session = TreeSession.restore(target.node, initial)
            session = TreeSession.restore(target.node, request.envelope.curation)
        except MarkerError as exc:
            raise PreviewError(400, "invalid_state", str(exc)) from None
        if request.op.type == "reset":
            session = initial_session
        appearance = request.envelope.svg_appearance
        if request.op.type == "reset" and appearance is not None:
            assert request.envelope.baseline is not None
            appearance = parse_artifact(request.envelope.baseline).appearance
        request.op.apply(session)
        try:
            identifier = validate_identifier_change(
                snapshot, request.envelope, _draft_identifier(request, snapshot)
            )
        except MarkerError as exc:
            raise PreviewError(400, "invalid_op", str(exc)) from None
        envelope = replace(
            request.envelope,
            curation=session.state(),
            revision=request.envelope.revision + int(request.op.type != "restore"),
            initial_curation=initial,
            svg_appearance=appearance,
            draft_id=identifier,
        )
        result = self._compose(
            request.repository,
            target,
            session,
            request.document,
            envelope,
            reveal=request.reveal,
        )
        if request.op.type != "restore":
            self._snapshots.renew(request.repository)
        return result

    async def place(self, request: PlacementRequest) -> Preview:
        from treestamp_web.placement import replay, summary

        opening = request.opening
        snapshot = self._cached_snapshot(opening.repository)
        if snapshot is None:
            raise _snapshot_unavailable()
        validate_captured_source(snapshot, opening.envelope)
        target = await self._target(opening.repository, snapshot, opening.root, False)
        self._preflight(target.node, opening.envelope.curation.settings)
        session, review = replay(target.node, request)
        envelope = replace(
            opening.envelope,
            curation=session.state(),
            revision=len(request.decisions),
            initial_curation=session.state(),
        )
        result = self._compose(
            opening.repository, target, session, opening.document, envelope
        )
        placement = summary(
            review, session, expanded=request.expanded, reveal=opening.reveal
        )
        if request.decisions:
            self._snapshots.renew(opening.repository)
        return replace(result, placement=placement)

    async def _load_document(
        self, snapshot: Snapshot, request: PreviewRequest, acquired: bool
    ) -> tuple[Artifact, bytes, int | None] | None:
        if not request.document:
            return None
        record = next(
            (row for row in snapshot.records if row.path == request.document), None
        )
        if record is None:
            if (
                request.explicit_document
                or request.treestamp_id is not None
                or request.region_index is not None
            ):
                raise PreviewError(
                    404,
                    "not_found",
                    f"{request.document} does not exist in this snapshot",
                )
            return None
        if record.mode not in ("100644", "100755"):
            raise PreviewError(
                422,
                "curation",
                f"{request.document} is not a regular file in this snapshot",
            )
        try:
            content = await self._blob(
                request.repository, snapshot, record.object_id, acquired, DOCUMENT_CAP
            )
        except TooLargeError:
            raise PreviewError(
                422, "curation", f"{request.document} is larger than the service reads"
            ) from None
        return _loaded_document(content, request)

    async def _blob(
        self,
        repo: Repository,
        snapshot: Snapshot,
        object_id: str,
        acquired: bool,
        cap: int = BODY_CAP,
    ) -> bytes:
        content = snapshot.blobs.get(object_id)
        if content is None:
            if not acquired:
                raise _snapshot_unavailable()
            content = await self._client.blob(repo.owner, repo.name, object_id, cap=cap)
            snapshot.blobs[object_id] = content
        if len(content) > cap:
            raise TooLargeError("a GitHub response exceeds the size limit")
        return content

    def _cached_snapshot(self, repo: Repository) -> Snapshot | None:
        # These are shipped offline fixtures, not evidence authorizing any
        # GitHub acquisition. Missing fixture objects never fall through to it.
        if bundled := bundled_tree(repo):
            resolved, records = bundled
            return Snapshot(0, resolved, records, bundled_default_branch(repo), {})
        return self._snapshots.get(repo)

    async def _preview_snapshot(self, repo: Repository) -> tuple[Snapshot, bool]:
        if repo.pinned and (cached := self._cached_snapshot(repo)) is not None:
            return cached, False
        metadata = await self._client.public_repository(repo.owner, repo.name)
        self._snapshots.discard_other_identities(repo, metadata.identity)
        resolved = await self._client.resolve(
            repo.owner, repo.name, metadata.default_branch
        )
        if repo.pinned and repo.ref != resolved.commit:
            raise _snapshot_unavailable()
        previous = self._snapshots.get(repo.at(resolved.commit))
        records = (
            previous.records
            if previous is not None
            else await self._client.tree(repo.owner, repo.name, resolved.tree)
        )
        snapshot = Snapshot(
            metadata.identity,
            resolved,
            records,
            metadata.default_branch,
            dict(previous.blobs) if previous is not None else {},
            set(previous.region_documents) if previous is not None else set(),
        )
        return snapshot, True

    @staticmethod
    def _preflight(node: Node, settings: Settings) -> None:
        try:
            validate_source_tree(node, settings)
        except MarkerError as exc:
            raise PreviewError(422, "curation", str(exc)) from None

    async def _target(
        self, repo: Repository, snapshot: Snapshot, root: str, acquired: bool
    ) -> _Target:
        records = snapshot.records
        if root != "." and any(
            row.path == root and row.type != "tree" for row in records
        ):
            raise PreviewError(
                422,
                "curation",
                f"selected root {root!r} is not a directory in this snapshot",
            )
        prefix = "" if root == "." else root + "/"
        targets = await self._symlink_targets(repo, snapshot, prefix, acquired)
        try:
            node = tree_from_records(records, prefix=prefix, symlink_targets=targets)
        except MarkerError as exc:
            raise PreviewError(422, "curation", str(exc)) from None
        return _Target(snapshot.resolved, root, node, snapshot.default_branch)

    def _compose(
        self,
        repo: Repository,
        target: _Target,
        session: TreeSession,
        document: str,
        envelope: Envelope,
        *,
        reveal: bool = False,
        opening: bool = False,
        warnings: list[str] | None = None,
    ) -> Preview:
        tree = session.printed_tree()
        hidden = frozenset(
            repo_path(path, target.root) for path in session.saved_hidden()
        )
        printed = Document(
            tree,
            session.settings,
            hidden,
            id=envelope.draft_id,
        )
        try:
            baseline = (
                parse_artifact(envelope.baseline)
                if envelope.baseline is not None
                else None
            )
            dirty = baseline is None or printed != baseline.document
            if baseline is not None and baseline.format == "markdown":
                # Preserve authored Markdown formatting for copying, independently
                # of the decoded model comparison used by the hosted editor.
                assert envelope.baseline is not None
                content = prepare_content(
                    printed,
                    target.root,
                    envelope.baseline,
                    region_index=1,
                )
                region = extract_region(content, region_index=1).decode(
                    "utf-8-sig", "surrogateescape"
                )
            else:
                region = render_region(printed)
            rendered_tree = render_tree(printed.tree, printed.settings)
        except MarkerError as exc:
            raise PreviewError(422, "curation", str(exc)) from None
        return Preview(
            repo,
            target.resolved.commit,
            target.resolved.tree,
            target.root,
            session.settings,
            len(session.root.walk()),
            len(tree.children),
            rendered_tree,
            region,
            warnings or [],
            envelope.to_dict(),
            _rows(session, reveal),
            document,
            envelope.baseline is not None,
            dirty,
            SVG_NOTICE
            if opening and envelope.svg_appearance is not None
            else OPEN_NOTICE
            if opening and dirty and envelope.baseline is not None
            else None,
            target.default_branch,
            source_format="svg" if envelope.svg_appearance is not None else "markdown",
            svg_appearance=envelope.svg_appearance or SvgAppearance(),
        )

    async def _symlink_targets(
        self, repo: Repository, snapshot: Snapshot, prefix: str, acquired: bool
    ) -> dict[str, bytes]:
        wanted = Counter(
            row.object_id
            for row in snapshot.records
            if row.mode == "120000" and row.path.startswith(prefix)
        )
        limit = self._config.symlink_fetch_limit
        if len(wanted) > limit:
            raise PreviewError(
                422,
                "source_unavailable",
                f"this subtree needs {len(wanted)} symlink targets; "
                f"the service limit is {limit}",
            )
        try:
            bodies = await asyncio.gather(
                *(
                    self._blob(
                        repo,
                        snapshot,
                        oid,
                        acquired,
                        cap=self._config.symlink_target_max_bytes,
                    )
                    for oid in wanted
                )
            )
        except TooLargeError:
            raise PreviewError(
                422,
                "source_unavailable",
                "a symlink target exceeds the service limit of "
                f"{self._config.symlink_target_max_bytes} bytes",
            ) from None
        # Blob fetches are deduplicated, but decoding and rendering repeat each
        # target per path. Charge every reference before constructing the tree.
        expanded = sum(
            wanted[oid] * len(body) for oid, body in zip(wanted, bodies, strict=True)
        )
        if expanded > self._config.symlink_expanded_max_bytes:
            raise PreviewError(
                422,
                "source_unavailable",
                f"this subtree needs {expanded} expanded symlink target bytes; "
                f"the service limit is {self._config.symlink_expanded_max_bytes}",
            )
        return dict(zip(wanted, bodies, strict=True))


def _snapshot_unavailable() -> PreviewError:
    return PreviewError(
        410,
        "snapshot_unavailable",
        "this snapshot is unavailable; reopen the public default branch "
        "to start a new session",
    )
