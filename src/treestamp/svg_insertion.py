"""Insert a reference to an already saved SVG without changing Git or the SVG."""

from __future__ import annotations

import html
import os
import re
from typing import TYPE_CHECKING, Literal
from urllib.parse import quote

from treestamp.document import _read_snapshot, prepare_text_insertion, publish_write
from treestamp.errors import MarkerError

if TYPE_CHECKING:
    from treestamp.document import DocumentSnapshot
    from treestamp.editor import EditorController

ImageSyntax = Literal["picture", "markdown", "html"]


class SvgInsertion:
    """Keep the saved artifact independent of optional document insertion."""

    def __init__(self, editor: EditorController, saved: DocumentSnapshot) -> None:
        self.editor = editor
        self.saved = saved
        self.alt_text = "Project structure"
        self.syntax: ImageSyntax = "picture"

    def image_link(
        self, document: DocumentSnapshot, syntax: ImageSyntax | None = None
    ) -> str:
        relative = os.path.relpath(self.saved.path, document.path.parent)
        url = quote(relative.replace(os.sep, "/"), safe="/")
        syntax = syntax or self.syntax
        # Keep each reference on one source line, including pasted alt text.
        alt = self.alt_text.replace("\r", " ").replace("\n", " ")
        if syntax == "markdown":
            alt = re.sub(r"([\\`*_{}\[\]<>()!#&])", r"\\\1", alt)
            return f"![{alt}]({url})"
        image = f'<img src="{url}" alt="{html.escape(alt, quote=True)}" />'
        return f"<picture>{image}</picture>" if syntax == "picture" else image

    def insert(self, document: DocumentSnapshot, line: int) -> str:
        if _read_snapshot(self.saved.path) != self.saved:
            raise MarkerError("Saved SVG changed; export it again before inserting")
        prepared = prepare_text_insertion(
            self.image_link(document) + "\n",
            document,
            line,
            repository=self.editor.state.snapshot.repo,
        )
        saved = publish_write(prepared)
        self.editor.accept_document_insertion(document, saved)
        return f"Saved SVG: {self.saved.path}. Inserted image in {document.path.name}."

    def cancelled_message(self) -> str:
        return f"Saved SVG: {self.saved.path}. Image not inserted."
