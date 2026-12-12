"""Shared TOML value formatting and supported Markdown boundary spacing."""

from __future__ import annotations

import json
from dataclasses import dataclass

from treestamp.document_regions import (
    CONFIG_START,
    metadata_values,
    validate_treestamp_id,
)
from treestamp.errors import MarkerError
from treestamp.model import Settings, read_path_value, tree_path


def _quote(value: str) -> str:
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("\x7f", "\\u007f")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def _path_literal(value: str) -> str:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        encoded = value.encode("utf-8", "surrogateescape").hex()
        return f'{{git_bytes = "{encoded}"}}'
    return _quote(value)


def _array_text(key: str, values: list[str]) -> str:
    """Pack whole TOML values into lines with an 80-character target."""
    inline = f"{key} = [{', '.join(values)}]"
    if len(inline) <= 80:
        return inline
    rows = [f"{key} = ["]
    line = "    "
    for value in values:
        entry = value + ","
        if line.strip() and len(line) + 1 + len(entry) > 80:
            rows.append(line)
            line = "    "
        line += (" " if line.strip() else "") + entry
    return "\n".join([*rows, line, "]"])


@dataclass(frozen=True)
class _Spacing:
    """Optional blank lines at the three Markdown block boundaries."""

    after_start: bool = True
    after_config: bool = True
    before_end: bool = True

    @classmethod
    def from_interior(cls, interior: bytes) -> _Spacing:
        text = interior.decode("utf-8", "surrogateescape").replace("\r\n", "\n")
        if not text.strip():
            return cls()
        metadata = text.lstrip("\n")
        after_config = True
        if metadata.startswith(CONFIG_START + "\n"):
            _, separator, rest = metadata.partition("\n-->")
            if separator:
                after_config = rest.startswith("\n\n")
        return cls(text.startswith("\n"), after_config, text.endswith("\n\n"))


def _path_array(value: object, key: str, root: str) -> frozenset[str]:
    if not isinstance(value, list):
        raise MarkerError(f"{key} must be an array of exact paths")
    paths = [read_path_value(item) for item in value]
    for path in paths:
        tree_path(path, root)
    if len(set(paths)) != len(paths):
        raise MarkerError(f"{key} contains duplicate paths")
    return frozenset(paths)


def _special_path_record(item: object) -> tuple[int, object]:
    if isinstance(item, str) or isinstance(item, dict) and set(item) == {"git_bytes"}:
        raise MarkerError("legacy special_paths format; regenerate this treestamp")
    if not isinstance(item, dict) or set(item) != {"row", "path"}:
        raise MarkerError("each special_paths record must contain row and path")
    row = item["row"]
    if type(row) is not int or row <= 0:
        raise MarkerError("special-path row must be a positive integer")
    return row, item["path"]


def _special_path_array(value: object) -> dict[int, str]:
    if not isinstance(value, list):
        raise MarkerError("special_paths must be an array of row/path records")
    result: dict[int, str] = {}
    for item in value:
        row, path = _special_path_record(item)
        if row in result:
            raise MarkerError("special_paths contains duplicate rows")
        result[row] = read_path_value(path)
    return result


def _metadata(text: str) -> tuple[Settings, frozenset[str], dict[int, str], str | None]:
    values = metadata_values(text)
    unknown = values.keys() - {
        "root",
        "hidden",
        "special_paths",
        "align_annotations",
        "id",
    }
    if unknown:
        raise MarkerError(f"unknown document settings: {', '.join(sorted(unknown))}")
    settings = Settings(
        root=read_path_value(values.get("root", ".")),
        align_annotations=values.get("align_annotations", False),
    )
    hidden = _path_array(values.get("hidden", []), "hidden", settings.root)
    special = _special_path_array(values.get("special_paths", []))
    return settings, hidden, special, validate_treestamp_id(values.get("id"))
