"""Locate treestamp marker pairs and select identities without parsing sibling trees."""

from __future__ import annotations

import re
import secrets
import tomllib
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from treestamp.errors import MarkerError

START_MARKER = "<!-- treestamp:start -->"
END_MARKER = "<!-- treestamp:end -->"
CONFIG_START = "<!-- treestamp:config"
_BOUNDARY = re.compile(r"^[ \t]*<!--[ \t]*treestamp:(?:start|end)")
if TYPE_CHECKING:
    from collections.abc import Collection

_IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]+")
_BASE32 = "abcdefghijklmnopqrstuvwxyz234567"
_ID_ATTEMPTS = 32


def validate_treestamp_id(value: object) -> str | None:
    """Accept an absent identity or a portable, case-sensitive identifier."""
    if value is None:
        return None
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise MarkerError(
            "treestamp id must contain ASCII letters, digits, dots, "
            "underscores, or hyphens"
        )
    return value


def generate_treestamp_id(existing: Collection[str] = ()) -> str:
    """Generate an explicit creation default from 20 cryptographically random bits."""
    for _ in range(_ID_ATTEMPTS):
        bits = secrets.randbits(20)
        identifier = "tree-" + "".join(
            _BASE32[(bits >> shift) & 31] for shift in (15, 10, 5, 0)
        )
        if identifier not in existing:
            return identifier
    raise MarkerError("could not generate an unused id; choose an id explicitly")


def metadata_values(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except RecursionError:
        raise MarkerError("document metadata is nested too deeply") from None
    except tomllib.TOMLDecodeError as exc:
        raise MarkerError(f"invalid document metadata: {exc}") from exc


def _trim_blank_lines(text: str) -> str:
    lines = text.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join(lines).lstrip()


def _split_metadata(text: str) -> tuple[str, str]:
    first, separator, rest = text.partition("\n")
    if first.strip() != CONFIG_START or not separator:
        raise MarkerError("malformed metadata wrapper")
    payload, separator, tree = ("\n" + rest).partition("\n-->")
    payload = payload.removeprefix("\n")
    if not separator or "<!--" in payload or "-->" in payload:
        raise MarkerError("invalid or unterminated metadata wrapper")
    return payload, _trim_blank_lines(tree)


class _FenceTracker:
    def __init__(self) -> None:
        self.char = ""
        self.length = 0

    def update(self, line: str) -> bool:
        match = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if self.char:
            if (
                match
                and match[1][0] == self.char
                and len(match[1]) >= self.length
                and not match[2].strip()
            ):
                self.char = ""
            return True
        if match:
            self.char, self.length = match[1][0], len(match[1])
            return True
        return False


@dataclass(frozen=True)
class Region:
    marker_start: int
    start: int
    end: int
    marker_end: int
    eol: bytes


@dataclass(frozen=True)
class RegionDescriptor:
    index: int
    id: str | None
    root: str | None
    start_line: int
    end_line: int
    preview: str
    error: str | None = None
    identity_known: bool = True
    preview_truncated: bool = False


class SelectionRequired(MarkerError):  # noqa: N818 - explicit selection protocol
    """A caller may choose a healthy region from these exact captured bytes."""

    def __init__(
        self, message: str, content: bytes, *, location: str = "<memory>"
    ) -> None:
        from treestamp.document_catalog import catalog_treestamps

        self.content = content
        self.choices = catalog_treestamps(content, location=location)
        super().__init__(message, location=location)


def validate_region_index(value: object) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise MarkerError("region index must be a positive 1-based integer")
    return value


def _marker_kind(body: str, location: str) -> str | None:
    if not _BOUNDARY.match(body):
        return None
    if body.startswith((" ", "\t")):
        raise MarkerError(
            "treestamp boundary markers must not be indented", location=location
        )
    kind = body.rstrip()
    if kind not in (START_MARKER, END_MARKER):
        raise MarkerError("malformed treestamp boundary marker", location=location)
    return kind


def _check_marker_order(kind: str | None, is_open: bool, location: str) -> None:
    if kind == START_MARKER and is_open:
        raise MarkerError("duplicate or nested start marker", location=location)
    if kind == END_MARKER and not is_open:
        raise MarkerError("unmatched or misordered end marker", location=location)


def scan_regions(content: bytes, location: str = "<memory>") -> tuple[Region, ...]:
    """Ignore fenced examples outside regions and reject malformed framing globally."""
    regions: list[Region] = []
    fences = _FenceTracker()
    opening: tuple[int, int, bytes] | None = None
    offset = 0
    for line in content.splitlines(keepends=True):
        body = line.rstrip(b"\r\n").decode("utf-8", "surrogateescape")
        if offset == 0:
            body = body.removeprefix("\ufeff")
        kind = (
            _marker_kind(body, location)
            if opening is not None or not fences.update(body)
            else None
        )
        _check_marker_order(kind, opening is not None, location)
        if kind == START_MARKER:
            opening = (
                offset,
                offset + len(line),
                b"\r\n" if line.endswith(b"\r\n") else b"\n",
            )
        elif kind == END_MARKER:
            assert opening is not None
            marker_start, start, eol = opening
            regions.append(Region(marker_start, start, offset, offset + len(line), eol))
            opening = None
        offset += len(line)
    if opening is not None:
        raise MarkerError(
            "unmatched start marker; missing end marker", location=location
        )
    return tuple(regions)


def region_identifier(content: bytes, region: Region) -> str | None:
    interior = (
        content[region.start : region.end]
        .decode("utf-8", "surrogateescape")
        .replace("\r\n", "\n")
    )
    text = _trim_blank_lines(interior)
    if not text.startswith(CONFIG_START):
        return None
    payload, _ = _split_metadata(text)
    return validate_treestamp_id(metadata_values(payload).get("id"))


def _known_identifier(content: bytes, region: Region) -> tuple[str | None, bool]:
    try:
        return region_identifier(content, region), True
    except MarkerError:
        return None, False


def identity_warnings(content: bytes) -> tuple[str, ...]:
    """Report identity diagnostics without inspecting unrelated stored tree rows."""
    identities = tuple(
        _known_identifier(content, region) for region in scan_regions(content)
    )
    warnings: list[str] = []
    counts = Counter(
        identifier
        for identifier, known in identities
        if known and identifier is not None
    )
    if any(count > 1 for count in counts.values()):
        warnings.append(
            "This document contains duplicate treestamp IDs; "
            "use region numbers to distinguish them."
        )
    if any(not known for _, known in identities):
        warnings.append(
            "Some sibling treestamp metadata is unreadable; "
            "ID uniqueness cannot be established for a new or changed ID."
        )
    return tuple(warnings)


def validate_id_change(
    content: bytes, new_id: str | None, *, region_index: int | None = None
) -> None:
    """Only a newly assigned nonempty ID needs a provably unique destination."""
    identifier = validate_treestamp_id(new_id)
    selected = validate_region_index(region_index)
    regions = scan_regions(content)
    if selected is not None and selected > len(regions):
        raise MarkerError("region index was not found")
    if identifier is None:
        return
    identities = tuple(_known_identifier(content, region) for region in regions)
    if selected is not None and identities[selected - 1] == (identifier, True):
        return
    others = [
        identity for index, identity in enumerate(identities, 1) if index != selected
    ]
    _require_unique_identifier(identifier, others)


def _require_unique_identifier(
    identifier: str, identities: Collection[tuple[str | None, bool]]
) -> None:
    if any(not known for _, known in identities):
        raise MarkerError(
            "cannot prove a new id is unique while sibling metadata is unreadable"
        )
    if any(identity == identifier for identity, _ in identities):
        raise MarkerError(
            f"treestamp id {identifier!r} is already used by another region"
        )


def select_region(
    content: bytes,
    location: str = "<memory>",
    *,
    treestamp_id: str | None = None,
    region_index: int | None = None,
) -> Region | None:
    selector = validate_treestamp_id(treestamp_id)
    ordinal = validate_region_index(region_index)
    if selector is not None and ordinal is not None:
        raise MarkerError("select by id or region index, not both")
    regions = scan_regions(content, location)
    if ordinal is not None:
        if ordinal > len(regions):
            raise MarkerError("region index was not found", location=location)
        return regions[ordinal - 1]
    if not regions:
        if selector is not None:
            raise MarkerError(
                f"treestamp id {selector!r} was not found", location=location
            )
        return None
    if selector is None:
        if len(regions) > 1:
            raise SelectionRequired(
                "multiple treestamps; choose a region or a unique id",
                content,
                location=location,
            )
        return regions[0]
    return _select_identifier_region(content, regions, selector, location)


def _select_identifier_region(
    content: bytes, regions: tuple[Region, ...], selector: str, location: str
) -> Region:
    identities = tuple(_known_identifier(content, region) for region in regions)
    matches = [
        region
        for region, (identity, known) in zip(regions, identities, strict=True)
        if known and identity == selector
    ]
    if any(not known for _, known in identities) or len(matches) > 1:
        raise SelectionRequired(
            "treestamp id is not provably unique; choose a region",
            content,
            location=location,
        )
    if matches:
        return matches[0]
    raise MarkerError(f"treestamp id {selector!r} was not found", location=location)


def resolve_region_index(
    content: bytes,
    *,
    treestamp_id: str | None = None,
    region_index: int | None = None,
    location: str = "<memory>",
) -> int | None:
    selected = select_region(
        content, location, treestamp_id=treestamp_id, region_index=region_index
    )
    return (
        scan_regions(content, location).index(selected) + 1
        if selected is not None
        else None
    )
