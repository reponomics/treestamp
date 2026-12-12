"""Validated hosted envelopes keep captured source separate from mutable metadata."""

from __future__ import annotations

import base64
import binascii
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING

from treestamp.artifacts import Artifact, parse_artifact
from treestamp.document import validate_treestamp_id
from treestamp.errors import MarkerError
from treestamp.session import SessionState
from treestamp.svg import SvgAppearance, render_svg_metadata
from treestamp_web.errors import PreviewError
from treestamp_web.export import parse_appearance

if TYPE_CHECKING:
    from collections.abc import Mapping


def _baseline(value: object) -> bytes | None:
    if value is None:
        return None
    try:
        if not isinstance(value, str):
            raise ValueError
        decoded = base64.b64decode(value, validate=True)
        artifact = parse_artifact(decoded)
        return (
            render_svg_metadata(artifact.document, artifact.appearance).encode("utf-8")
            if artifact.format == "svg"
            else decoded
        )
    except (ValueError, binascii.Error, MarkerError):
        raise PreviewError(400, "invalid_state", "invalid document baseline") from None


def _session_identity(data: Mapping[str, object]) -> tuple[str, int]:
    generation, revision = data["generation"], data["revision"]
    if (
        not isinstance(generation, str)
        or not generation
        or type(revision) is not int
        or revision < 0
    ):
        raise PreviewError(
            400, "invalid_state", "invalid session generation or revision"
        )
    return generation, revision


def _validate_source_identity(
    source: Mapping[str, object], baseline: Artifact | None
) -> None:
    """Bind a named baseline to its source while retaining anonymous envelopes."""
    identity = validate_treestamp_id(source.get("id"))
    if "id" in source and identity is None:
        raise MarkerError("anonymous session source must omit id")
    if baseline is not None and baseline.document.id != identity:
        raise MarkerError("document baseline id does not match the session source")
    if baseline is not None and source.get("document") == "":
        raise MarkerError("a loaded baseline requires a source document")
    if "region" in source and (
        type(source["region"]) is not int or source["region"] < 1 or baseline is None
    ):
        raise MarkerError("source region requires a positive index and loaded baseline")


def _identifier_metadata(
    data: Mapping[str, object], source: Mapping[str, object]
) -> tuple[str | None, str | None, bool]:
    opening_id = validate_treestamp_id(source.get("id"))
    draft_id = validate_treestamp_id(data.get("draft_id", opening_id))
    initial_id = validate_treestamp_id(data.get("initial_id", opening_id))
    include_id = data.get("include_id", draft_id is not None)
    if type(include_id) is not bool or include_id and draft_id is None:
        raise MarkerError("included id requires a retained identifier")
    if initial_id != opening_id:
        raise MarkerError("initial id does not match the opening source")
    return draft_id, initial_id, include_id


@dataclass(frozen=True)
class Envelope:
    curation: SessionState
    source: Mapping[str, object]
    baseline: bytes | None
    generation: str
    revision: int = 0
    initial_curation: SessionState | None = None
    svg_appearance: SvgAppearance | None = None
    draft_id: str | None = None
    initial_id: str | None = None
    include_id: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "version": 1,
            "curation": self.curation.to_dict(),
            "source": dict(self.source),
            "baseline": None
            if self.baseline is None
            else base64.b64encode(self.baseline).decode("ascii"),
            "generation": self.generation,
            "revision": self.revision,
            **(
                {"initial_curation": self.initial_curation.to_dict()}
                if self.initial_curation is not None
                else {}
            ),
            **(
                {"svg_appearance": asdict(self.svg_appearance)}
                if self.svg_appearance is not None
                else {}
            ),
            **(
                {"draft_id": self.draft_id, "initial_id": self.initial_id}
                if self.draft_id != self.source.get("id")
                or self.initial_id != self.source.get("id")
                else {}
            ),
            **(
                {"include_id": self.include_id}
                if self.include_id != (self.draft_id is not None)
                else {}
            ),
        }

    @classmethod
    def from_dict(cls, data: object) -> Envelope:
        if (
            not isinstance(data, dict)
            or set(data)
            - {
                "initial_curation",
                "svg_appearance",
                "draft_id",
                "initial_id",
                "include_id",
            }
            != {"version", "curation", "source", "baseline", "generation", "revision"}
            or data["version"] != 1
        ):
            raise PreviewError(400, "invalid_state", "invalid session envelope")
        generation, revision = _session_identity(data)
        decoded = _baseline(data["baseline"])
        source = data["source"]
        if not isinstance(source, dict):
            raise PreviewError(400, "invalid_state", "invalid session source")
        try:
            appearance = (
                parse_appearance(data["svg_appearance"])
                if "svg_appearance" in data
                else None
            )
            baseline_artifact = parse_artifact(decoded) if decoded is not None else None
            _validate_source_identity(source, baseline_artifact)
            draft_id, initial_id, include_id = _identifier_metadata(data, source)
            if appearance is not None and (
                baseline_artifact is None or baseline_artifact.format != "svg"
            ):
                raise MarkerError("SVG source appearance requires an SVG baseline")
            if baseline_artifact is not None and baseline_artifact.format == "svg":
                appearance = appearance or baseline_artifact.appearance
            state = SessionState.from_dict(data["curation"])
            initial = (
                SessionState.from_dict(data["initial_curation"])
                if "initial_curation" in data
                else None
            )
        except MarkerError as exc:
            raise PreviewError(400, "invalid_state", str(exc)) from None
        return cls(
            state,
            source,
            decoded,
            generation,
            revision,
            initial,
            appearance,
            draft_id,
            initial_id,
            include_id,
        )
