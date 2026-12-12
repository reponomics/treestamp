"""Captured region selection and document-local metadata validation."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING

from treestamp.artifacts import Artifact, parse_artifact
from treestamp.document import (
    RegionDescriptor,
    extract_region,
    generate_treestamp_id,
    validate_id_change,
    validate_treestamp_id,
)
from treestamp.document_regions import region_identifier, scan_regions
from treestamp.errors import MarkerError
from treestamp.model import path_value, read_path_value
from treestamp.svg import render_svg_metadata
from treestamp_web.errors import PreviewError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from treestamp_web.cache import Snapshot
    from treestamp_web.envelope import Envelope


def artifact_baseline(artifact: Artifact, content: bytes) -> bytes:
    if artifact.format == "svg":
        return render_svg_metadata(artifact.document, artifact.appearance).encode(
            "utf-8"
        )
    return extract_region(content, region_index=artifact.region_index)


def captured_region(
    artifact: Artifact, content: bytes, *, explicit_region: bool
) -> int | None:
    # Sole/legacy sources retain stateless baseline restoration. Multi-region
    # choices additionally bind an ordinal to the cached pinned original file.
    if (
        explicit_region
        or artifact.format == "markdown"
        and len(scan_regions(content)) > 1
    ):
        return artifact.region_index
    return None


def candidate_payload(choices: tuple[RegionDescriptor, ...]) -> list[dict[str, object]]:
    result = []
    for choice in choices:
        record = asdict(choice)
        if choice.root is not None:
            record["root"] = path_value(choice.root)
        for name in ("preview", "error"):
            if isinstance(record[name], str):
                record[name] = (
                    record[name]
                    .encode("utf-8", "surrogateescape")
                    .decode("utf-8", "backslashreplace")
                )
        result.append(record)
    return result


def source_content(snapshot: Snapshot, source: Mapping[str, object]) -> bytes:
    document = read_path_value(source.get("document"))
    record = next((row for row in snapshot.records if row.path == document), None)
    content = snapshot.blobs.get(record.object_id) if record is not None else None
    if content is None:
        raise PreviewError(
            410,
            "snapshot_unavailable",
            "the captured document is unavailable; reopen it before continuing",
        )
    return content


def record_region_provenance(
    snapshot: Snapshot, document: str, artifact: Artifact
) -> None:
    """Only multiple regions make omission of a locator ambiguous.

    An explicit region-one open must not invalidate older sole-region sessions.
    """
    if (
        artifact.format == "markdown"
        and len(scan_regions(source_content(snapshot, {"document": document}))) > 1
    ):
        snapshot.region_documents.add(document)


def validate_captured_source(snapshot: Snapshot, envelope: Envelope) -> None:
    region = envelope.source.get("region")
    if region is None:
        document = read_path_value(envelope.source.get("document"))
        if document in snapshot.region_documents:
            raise PreviewError(
                400, "invalid_state", "captured source requires its region locator"
            )
        return
    assert type(region) is int
    try:
        content = source_content(snapshot, envelope.source)
        selected = parse_artifact(content, region_index=region)
        if selected.document.id != envelope.source.get("id"):
            raise MarkerError("selected region id does not match the opening source")
        if artifact_baseline(selected, content) != envelope.baseline:
            raise MarkerError("selected region does not match the captured baseline")
    except MarkerError as exc:
        raise PreviewError(400, "invalid_state", str(exc)) from None


def validate_identifier_change(
    snapshot: Snapshot, envelope: Envelope, identifier: object
) -> str | None:
    identifier = validate_treestamp_id(identifier)
    if (
        identifier is None
        or identifier == envelope.source.get("id")
        or envelope.baseline is None
    ):
        return identifier
    baseline = parse_artifact(envelope.baseline)
    if baseline.format == "svg":
        return identifier
    content = source_content(snapshot, envelope.source)
    region = envelope.source.get("region")
    if region is None:
        selected = parse_artifact(content, treestamp_id=baseline.document.id)
        region = selected.region_index
    assert type(region) is int
    validate_id_change(content, identifier, region_index=region)
    return identifier


def identifier_candidate(snapshot: Snapshot, envelope: Envelope) -> str:
    """Generate only for an explicit assignment, excluding known captured IDs."""
    existing = {
        identifier
        for identifier in (envelope.draft_id, envelope.initial_id)
        if identifier is not None
    }
    if (
        envelope.baseline is not None
        and parse_artifact(envelope.baseline).format == "markdown"
    ):
        content = source_content(snapshot, envelope.source)
        for region in scan_regions(content):
            try:
                identifier = region_identifier(content, region)
            except MarkerError:
                continue
            if identifier is not None:
                existing.add(identifier)
    return generate_treestamp_id(existing)
