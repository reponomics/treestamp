"""Bounded stored previews and diagnostics for an explicitly invoked region chooser."""

from __future__ import annotations

from treestamp.document_regions import RegionDescriptor, region_identifier, scan_regions
from treestamp.errors import MarkerError

MAX_PREVIEW_CHARS = 800
MAX_CATALOG_PREVIEW_CHARS = 32_000
MAX_DIAGNOSTIC_CHARS = 400
_TRUNCATED = "\n[Stored preview truncated]"


def catalog_treestamps(
    content: bytes, *, location: str = "<memory>"
) -> tuple[RegionDescriptor, ...]:
    from treestamp.document import _parse_interior, _split_attribution, _unfence
    from treestamp.document_regions import (
        CONFIG_START,
        _split_metadata,
        _trim_blank_lines,
    )

    choices: list[RegionDescriptor] = []
    budget = MAX_CATALOG_PREVIEW_CHARS
    consumed, source_line = 0, 1
    for index, region in enumerate(scan_regions(content, location), 1):
        start_line = source_line + content.count(b"\n", consumed, region.marker_start)
        source_line = start_line + content.count(
            b"\n", region.marker_start, region.marker_end
        )
        consumed = region.marker_end
        end_line = source_line - int(
            content[region.marker_end - 1 : region.marker_end] == b"\n"
        )
        identifier, root, error = None, None, None
        known = True
        interior = content[region.start : region.end]
        preview = ""
        truncated = False
        try:
            identifier = region_identifier(content, region)
        except MarkerError as exc:
            known, error = False, str(exc)[:MAX_DIAGNOSTIC_CHARS]
        try:
            document = _parse_interior(interior)
            root = document.settings.root
            text = _trim_blank_lines(
                interior.decode("utf-8", "surrogateescape").replace("\r\n", "\n")
            )
            if text.startswith(CONFIG_START):
                _, text = _split_metadata(text)
            text, _ = _split_attribution(text)
            stored = _unfence(text)
            limit = min(budget, MAX_PREVIEW_CHARS)
            truncated = len(stored) > limit
            preview = (
                stored
                if not truncated
                else stored[: max(0, limit - len(_TRUNCATED))] + _TRUNCATED
                if limit >= len(_TRUNCATED)
                else ""
            )
            budget -= len(preview)
        except MarkerError as exc:
            error = str(exc)[:MAX_DIAGNOSTIC_CHARS]
        choices.append(
            RegionDescriptor(
                index,
                identifier,
                root,
                start_line,
                end_line,
                preview,
                error,
                known,
                truncated,
            )
        )
    return tuple(choices)
