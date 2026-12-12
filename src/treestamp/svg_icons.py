"""Original static file-type symbols, selected only from accepted entry facts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from treestamp.errors import MarkerError
from treestamp.model import KIND_DIR, KIND_GITLINK, KIND_SYMLINK

if TYPE_CHECKING:
    from collections.abc import Iterable

    from treestamp.model import Node

ICON_SIZE = 16
ICON_CELL = 24


@dataclass(frozen=True)
class IconRun:
    x: int
    y: int
    kind: str


_KINDS = {KIND_DIR: "folder", KIND_SYMLINK: "symlink", KIND_GITLINK: "gitlink"}
_BASENAMES = {
    "readme": "readme",
    "license": "license",
    "licence": "license",
    "copying": "license",
    "changelog": "changelog",
    "changes": "changelog",
    "history": "changelog",
    "makefile": "makefile",
    "gnumakefile": "makefile",
    "privacy": "privacy",
    "dockerfile": "config",
}
_EXTENSIONS = {
    **dict.fromkeys(("py", "pyi", "pyw"), "python"),
    **dict.fromkeys(("js", "jsx", "mjs", "cjs"), "javascript"),
    **dict.fromkeys(("ts", "tsx", "mts", "cts"), "typescript"),
    **dict.fromkeys(
        (
            "c",
            "h",
            "cc",
            "cpp",
            "hpp",
            "cs",
            "go",
            "rs",
            "rb",
            "java",
            "swift",
            "kt",
            "php",
        ),
        "code",
    ),
    **dict.fromkeys(("sh", "bash", "zsh", "fish", "ps1", "bat", "cmd"), "shell"),
    **dict.fromkeys(
        (
            "toml",
            "ini",
            "cfg",
            "conf",
            "yaml",
            "yml",
            "env",
            "gitignore",
            "gitattributes",
            "dockerignore",
        ),
        "config",
    ),
    **dict.fromkeys(("json", "jsonl", "ndjson", "csv", "tsv", "xml", "sql"), "data"),
    **dict.fromkeys(
        ("svg", "png", "jpg", "jpeg", "gif", "webp", "ico", "avif"), "image"
    ),
    **dict.fromkeys(("md", "markdown", "rst", "txt", "adoc"), "text"),
}


def icon_for(node: Node) -> str:
    """Kinds outrank basenames; basenames outrank extensions; unknowns are files."""
    if node.kind in _KINDS:
        return _KINDS[node.kind]
    name = node.name.casefold()
    basename = name.partition(".")[0]
    if basename in _BASENAMES:
        return _BASENAMES[basename]
    _, separator, extension = name.rpartition(".")
    return _EXTENSIONS.get(extension, "file") if separator else "file"


# All geometry and colors are authored here. Symbols contain no text, CSS,
# resource URLs, or stroked groups affected by the adaptive branch selector.
_SYMBOLS = {
    "folder": (
        '<path d="M1 4h5l2 2h7v8H1z" fill="#c49831"/><path d="M1 4V2h5l2 '
        '2h7v2H8L6 4z" fill="#a97e20"/>'
    ),
    "file": (
        '<path d="M3 1h6l4 4v10H3zM9 1v4h4" fill="none" stroke="#84878f" '
        'stroke-width="1.4"/>'
    ),
    "symlink": (
        '<path d="M2 12V7h11M9 3l4 4-4 4" fill="none" stroke="#389b9b" '
        'stroke-width="2" stroke-linejoin="round"/>'
    ),
    "gitlink": (
        '<path d="M1 2h6v6H1zM9 8h6v6H9zM6 11h4M6 11V7" fill="none" '
        'stroke="#9b77c5" stroke-width="1.6"/>'
    ),
    "readme": (
        '<path d="M1 2h5l2 2 2-2h5v12h-5l-2 1-2-1H1z" fill="none" '
        'stroke="#3d91bb" stroke-width="1.5"/><path d="M8 4v10" stroke="#3d91bb" '
        'stroke-width="1.2"/>'
    ),
    "license": (
        '<path d="M8 1v13M3 14h10M2 4h12M4 4l-3 6h6zM12 4l-3 6h6z" fill="none" '
        'stroke="#b78b28" stroke-width="1.2" stroke-linejoin="round"/>'
    ),
    "changelog": (
        '<path d="M3 2h10v13H3z" fill="none" stroke="#4f9b70" '
        'stroke-width="1.4"/><path d="M5 1v3M11 1v3M5 7h6M5 10h4" '
        'stroke="#4f9b70" stroke-width="1.5"/>'
    ),
    "makefile": (
        '<path d="M10 1a4 4 0 0 0-5 5L1 12l3 3 6-5a4 4 0 0 0 5-5l-3 3-3-3z" '
        'fill="none" stroke="#b77658" stroke-width="1.4" '
        'stroke-linejoin="round"/>'
    ),
    "privacy": (
        '<path d="M8 1l6 3v4c0 3-3 5-6 7-3-2-6-4-6-7V4z" fill="none" '
        'stroke="#9975b8" stroke-width="1.5"/><path d="M5 8l2 2 4-4" fill="none" '
        'stroke="#9975b8" stroke-width="1.5"/>'
    ),
    "python": (
        '<path d="M8 1H5a3 3 0 0 0-3 3v4h7V6H5V4h7V3a2 2 0 0 0-2-2z" '
        'fill="#4585b4"/><path d="M8 15h3a3 3 0 0 0 3-3V8H7v2h4v2H4v1a2 2 0 0 0 2'
        ' 2z" fill="#cfac37"/>'
    ),
    "javascript": (
        '<path d="M1 1h14v14H1z" fill="#c2a62b"/><path d="M5 5v6H3M12 '
        '5H8v3h4v3H8" fill="none" stroke="#3c3828" stroke-width="1.5"/>'
    ),
    "typescript": (
        '<path d="M1 1h14v14H1z" fill="#417fbd"/><path d="M3 5h5M5.5 5v6M13 '
        '5H9v3h4v3H9" fill="none" stroke="#f7fbff" stroke-width="1.3"/>'
    ),
    "code": (
        '<path d="M5 3L1 8l4 5M11 3l4 5-4 5M9 2L7 14" fill="none" '
        'stroke="#7988c9" stroke-width="1.7" stroke-linejoin="round"/>'
    ),
    "shell": (
        '<path d="M1 2h14v12H1z" fill="none" stroke="#579b78" '
        'stroke-width="1.5"/><path d="M3 5l3 3-3 3M8 11h4" fill="none" '
        'stroke="#579b78" stroke-width="1.5"/>'
    ),
    "config": (
        '<path d="M3 1v14M8 1v14M13 1v14" stroke="#8a8490" '
        'stroke-width="1.3"/><path d="M1 5h4M6 10h4M11 4h4" stroke="#8a8490" '
        'stroke-width="3"/>'
    ),
    "data": (
        '<path d="M2 2h12v12H2zM2 6h12M2 10h12M6 2v12M10 2v12" fill="none" '
        'stroke="#b98246" stroke-width="1.3"/>'
    ),
    "image": (
        '<path d="M1 2h14v12H1zM2 12l4-5 3 3 2-2 3 4" fill="none" '
        'stroke="#b873a1" stroke-width="1.4"/><circle cx="11" cy="5" r="1.3" '
        'fill="#b873a1"/>'
    ),
    "text": (
        '<path d="M3 1h10v14H3zM5 5h6M5 8h6M5 11h4" fill="none" stroke="#638e99" '
        'stroke-width="1.4"/>'
    ),
}


def render_icons(icons: Iterable[IconRun]) -> str:
    """Serialize a finite symbol set plus one local reference per tree row."""
    rows = tuple(icons)
    kinds = sorted({row.kind for row in rows})
    if any(kind not in _SYMBOLS for kind in kinds):
        raise MarkerError("unsupported SVG icon category")
    parts = ["<defs>"]
    for kind in kinds:
        parts.append(
            f'<symbol id="ts-icon-{kind}" viewBox="0 0 16 16">{_SYMBOLS[kind]}</symbol>'
        )
    parts.append('</defs>\n<g aria-hidden="true">')
    for row in rows:
        parts.append(
            f'<use href="#ts-icon-{row.kind}" x="{row.x}" y="{row.y}" '
            f'width="{ICON_SIZE}" height="{ICON_SIZE}"/>'
        )
    parts.append("</g>")
    return "\n".join(parts)
