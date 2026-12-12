"""Printed-tree documents and atomic publication, independent of any editor."""

from __future__ import annotations

import re
import stat
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, overload

from treestamp.codec import detect_style, parse_tree, render_tree_with_paths
from treestamp.document_catalog import catalog_treestamps as catalog_treestamps
from treestamp.document_format import (
    _array_text,
    _metadata,
    _path_literal,
    _quote,
    _Spacing,
)
from treestamp.document_io import (
    DocumentSnapshot as DocumentSnapshot,
)
from treestamp.document_io import (
    PreparedWrite as PreparedWrite,
)
from treestamp.document_io import (
    _check_expected as _check_expected,
)
from treestamp.document_io import (
    _read_snapshot as _read_snapshot,
)
from treestamp.document_io import (
    insertion_point,
)
from treestamp.document_io import (
    prepare_text_insertion as prepare_text_insertion,
)
from treestamp.document_io import (
    publish_write as publish_write,
)
from treestamp.document_io import (
    read_insertion_document as read_insertion_document,
)
from treestamp.document_regions import (
    CONFIG_START as CONFIG_START,
)
from treestamp.document_regions import (
    END_MARKER as END_MARKER,
)
from treestamp.document_regions import (
    START_MARKER as START_MARKER,
)
from treestamp.document_regions import (
    RegionDescriptor as RegionDescriptor,
)
from treestamp.document_regions import (
    SelectionRequired as SelectionRequired,
)
from treestamp.document_regions import (
    _split_metadata,
    _trim_blank_lines,
    scan_regions,
    select_region,
)
from treestamp.document_regions import (
    generate_treestamp_id as generate_treestamp_id,
)
from treestamp.document_regions import (
    resolve_region_index as resolve_region_index,
)
from treestamp.document_regions import (
    validate_id_change as validate_id_change,
)
from treestamp.document_regions import (
    validate_treestamp_id as validate_treestamp_id,
)
from treestamp.errors import MarkerError
from treestamp.gitio import checked_path
from treestamp.model import Node, Settings, tree_path

if TYPE_CHECKING:
    from pathlib import Path


@dataclass(frozen=True)
class Document:
    tree: Node
    settings: Settings = Settings()
    hidden: frozenset[str] = frozenset()
    id: str | None = None

    def __post_init__(self) -> None:
        validate_treestamp_id(self.id)


ATTRIBUTION_URL = "https://github.com/reponomics/treestamp"
ATTRIBUTION = f"Maintained with [treestamp]({ATTRIBUTION_URL})"
DEFAULT_DOCUMENT_FILE = "README.md"


def _unfence(text: str) -> str:
    if not text.startswith(("```", "~~~")):
        return text
    lines = text.splitlines()
    match = re.fullmatch(r"(`{3,}|~{3,})(?:[A-Za-z]+)?", lines[0])
    if not match:
        return text
    if len(lines) < 3 or lines[-1].rstrip() != match[1]:
        raise MarkerError("invalid tree code fence")
    return "\n".join(lines[1:-1])


def _split_attribution(text: str) -> tuple[str, bool]:
    tree_text, separator, last_line = text.rpartition("\n")
    if separator and last_line == ATTRIBUTION:
        return _trim_blank_lines(tree_text), True
    return text, False


def _parse_interior(interior: bytes) -> Document:
    text = _trim_blank_lines(
        interior.decode("utf-8", "surrogateescape").replace("\r\n", "\n")
    )
    settings = Settings()
    hidden: frozenset[str] = frozenset()
    special: dict[int, str] = {}
    identifier = None
    if text.startswith(CONFIG_START):
        payload, text = _split_metadata(text)
        settings, hidden, special, identifier = _metadata(payload)
    text, attribution = _split_attribution(text)
    body = _unfence(text)
    style = detect_style(body, fenced=body != text)
    tree = parse_tree(
        body,
        style,
        root=settings.root,
        special_paths=special,
        align_annotations=settings.align_annotations,
    )
    collapsed = [node for node in tree.walk() if node.is_dir and not node.children]
    visibility = {bool(node.files or node.dirs) for node in collapsed}
    if len(visibility) > 1:
        raise MarkerError("collapsed directories must use consistent count visibility")
    settings = replace(
        settings,
        style=style,
        show_counts=next(iter(visibility), True),
        attribution=attribution,
    )
    document = Document(tree, settings, hidden, identifier)
    if normalized_hidden(document) != hidden:
        raise MarkerError("hidden paths require a printed expanded parent")
    return document


@overload
def parse_document(
    content: bytes,
    *,
    location: str = "<memory>",
    allow_absent: Literal[False] = False,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> Document: ...


@overload
def parse_document(
    content: bytes,
    *,
    location: str = "<memory>",
    allow_absent: bool,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> Document | None: ...


def parse_document(
    content: bytes,
    *,
    location: str = "<memory>",
    allow_absent: bool = False,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> Document | None:
    """Read once; optional loads allow absent regions, never empty or malformed ones."""
    region = select_region(
        content, location, treestamp_id=treestamp_id, region_index=region_index
    )
    if region is None:
        if allow_absent:
            return None
        raise MarkerError("document has no treestamp marker pair", location=location)
    interior = content[region.start : region.end]
    return _parse_interior(interior)


def extract_region(
    content: bytes,
    *,
    location: str = "<memory>",
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> bytes:
    """Return exact bytes for one selected region, including its boundary lines."""
    region = select_region(
        content, location, treestamp_id=treestamp_id, region_index=region_index
    )
    if region is None:
        raise MarkerError("document has no treestamp marker pair", location=location)
    return content[region.marker_start : region.marker_end]


def load_document(
    path: Path,
    *,
    allow_absent: bool = False,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> tuple[Document | None, DocumentSnapshot | None]:
    validate_treestamp_id(treestamp_id)
    snapshot = _read_snapshot(
        path,
        allow_missing=allow_absent and treestamp_id is None and region_index is None,
    )
    if snapshot is None:
        return None, None
    document = parse_document(
        snapshot.content,
        location=str(snapshot.path),
        allow_absent=allow_absent,
        treestamp_id=treestamp_id,
        region_index=region_index,
    )
    return document, snapshot


def normalized_hidden(document: Document) -> frozenset[str]:
    """Project explicit repository-relative hiding onto printed expanded parents."""
    nodes = {node.path: node for node in [document.tree, *document.tree.walk()]}
    expanded = {
        path
        for path, node in nodes.items()
        if node.is_dir and (node.children or not path)
    }
    result = set()
    for path in document.hidden:
        relative = tree_path(path, document.settings.root)
        if relative in nodes:
            raise MarkerError(f"path is both printed and hidden: {path!r}")
        if relative.rpartition("/")[0] in expanded:
            result.add(path)
    return frozenset(result)


def _settings_text(document: Document, registered: dict[int, str]) -> str:
    rows = []
    if document.id is not None:
        rows.append(f"id = {_quote(document.id)}")
    if document.settings.root != ".":
        rows.append(f"root = {_path_literal(document.settings.root)}")
    if document.settings.align_annotations:
        rows.append("align_annotations = true")
    hidden = normalized_hidden(document)
    if hidden:
        values = [_path_literal(path) for path in sorted(hidden)]
        rows.append(_array_text("hidden", values))
    if registered:
        values = [
            f"{{row = {row}, path = {_path_literal(path)}}}"
            for row, path in registered.items()
        ]
        rows.append(_array_text("special_paths", values))
    return "".join(row + "\n" for row in rows)


def _config_text(
    payload: str, previous: bytes | None, *, preserve_config_bytes: bool
) -> str:
    """Retain equivalent TOML when permitted by the caller."""
    generated = f"{CONFIG_START}\n{payload}-->" if payload else ""
    if previous is None:
        return generated
    text = previous.decode("utf-8", "surrogateescape").replace("\r\n", "\n")
    text = text.lstrip("\n")
    if not text.startswith(CONFIG_START + "\n"):
        return generated
    try:
        old_payload, _ = _split_metadata(text)
        if _metadata(old_payload) == _metadata(payload):
            retained = text.partition("\n-->")[0] + "\n-->"
            if not preserve_config_bytes:
                retained.encode("utf-8")
            return retained
    except (MarkerError, UnicodeEncodeError):
        # Regenerate invalid destination config or non-UTF-8 retained comments.
        pass
    return generated


def render_interior(
    document: Document,
    root: str | None = None,
    *,
    spacing: _Spacing | None = None,
    previous: bytes | None = None,
    preserve_config_bytes: bool = False,
) -> str:
    """Render the interior using repository-relative config identities."""
    spacing = spacing or _Spacing()
    if root is not None:
        document = replace(document, settings=replace(document.settings, root=root))
    body, registered = render_tree_with_paths(
        document.tree, document.settings, fenced=True
    )
    config = _config_text(
        _settings_text(document, registered),
        previous,
        preserve_config_bytes=preserve_config_bytes,
    )
    gap = "\n" if spacing.after_config else ""
    output = f"{config}\n{gap}{body}" if config else body
    if document.settings.attribution:
        output += f"\n{ATTRIBUTION}\n"
    output = "\n" * spacing.after_start + output + "\n" * spacing.before_end
    # Validate framing and metadata together before any bytes can be published.
    _parse_interior(output.encode("utf-8", "surrogateescape"))
    return output


def same_content(left: Document, right: Document, root: str) -> bool:
    """Compare both documents in the current format, ignoring serialization noise."""
    return render_interior(left, root) == render_interior(right, root)


def render_region(document: Document, root: str | None = None) -> str:
    """Render the complete treestamp, markers included."""
    return f"{START_MARKER}\n{render_interior(document, root)}{END_MARKER}\n"


def validate_source_tree(tree: Node, settings: Settings) -> None:
    """Preflight every selected source entry, irrespective of display curation."""
    try:
        render_region(Document(tree, settings))
    except MarkerError as exc:
        raise MarkerError(
            "this selected tree contains entries that this release cannot load "
            f"safely: {exc}"
        ) from exc


def prepare_content(
    document: Document,
    root: str,
    previous: bytes,
    *,
    location: str = "<memory>",
    preserve_config_bytes: bool = False,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> bytes:
    """Splice the rendered region into existing bytes, as a write would.

    The region keeps the document's line-ending convention and zero or one blank
    line at each block boundary. Bytes outside the marker pair are untouched.
    Checks can retain non-UTF-8 bytes in equivalent configuration.
    """
    regions = scan_regions(previous, location)
    selector = (
        treestamp_id
        if treestamp_id is not None
        else document.id
        if len(regions) > 1 and region_index is None
        else None
    )
    region = select_region(
        previous,
        location,
        treestamp_id=selector,
        region_index=region_index,
    )
    if region is None:
        raise MarkerError("document has no treestamp marker pair", location=location)
    validate_id_change(previous, document.id, region_index=regions.index(region) + 1)
    old_interior = previous[region.start : region.end]
    spacing = _Spacing.from_interior(old_interior)
    interior = render_interior(
        document,
        root,
        spacing=spacing,
        previous=old_interior,
        preserve_config_bytes=preserve_config_bytes,
    ).encode("utf-8", "surrogateescape")
    interior = interior.replace(b"\n", region.eol)
    content = previous[: region.start] + interior + previous[region.end :]
    scan_regions(content, location)
    return content


def prepare_write(
    document: Document,
    destination: Path,
    *,
    create: bool = False,
    expected: DocumentSnapshot | None = None,
    repository: Path | None = None,
    preserve_config_bytes: bool = False,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> PreparedWrite:
    """Prepare complete bytes without loading any discarded destination config."""
    destination = checked_path(destination)
    if create:
        if destination.exists():
            raise MarkerError(
                "file already exists; Create requires a new path",
                location=str(destination),
            )
        content = render_region(document).encode("utf-8", "surrogateescape")
        return PreparedWrite(destination, content, None, True, None, repository)
    previous = _read_snapshot(destination)
    assert previous is not None
    _check_expected(previous, expected)
    content = prepare_content(
        document,
        document.settings.root,
        previous.content,
        location=str(destination),
        preserve_config_bytes=preserve_config_bytes,
        treestamp_id=treestamp_id,
        region_index=region_index,
    )
    mode = stat.S_IMODE(destination.stat().st_mode)
    return PreparedWrite(destination, content, previous, False, mode, repository)


def prepare_insertion(
    document: Document,
    previous: DocumentSnapshot,
    line: int,
    *,
    repository: Path,
) -> PreparedWrite:
    """Insert before a zero-based source line, or after the last source line.

    Preserve surrounding bytes and a UTF-8 BOM; validate the inserted region's
    actual position and the resulting collection before publication.
    """
    prepared = prepare_text_insertion(
        render_region(document), previous, line, repository=repository
    )
    regions = scan_regions(prepared.content, str(previous.path))
    old_regions = scan_regions(previous.content, str(previous.path))
    validate_id_change(previous.content, document.id)
    if len(regions) != len(old_regions) + 1:
        raise MarkerError("Inserted treestamp is not recognized at the selected line")
    offset = insertion_point(previous.content, line).marker_start
    if not any(region.marker_start == offset for region in regions):
        raise MarkerError("Cannot insert a treestamp inside a fence or another region")
    return prepared


def write_document(
    document: Document,
    destination: Path,
    *,
    create: bool = False,
    expected: DocumentSnapshot | None = None,
    repository: Path | None = None,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> DocumentSnapshot:
    return publish_write(
        prepare_write(
            document,
            destination,
            create=create,
            expected=expected,
            repository=repository,
            treestamp_id=treestamp_id,
            region_index=region_index,
        )
    )
