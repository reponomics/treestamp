"""Save a new SVG, then insert its image reference without changing the index."""

from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING
from urllib.parse import quote

from treestamp.document import _check_current, prepare_text_insertion, publish_write
from treestamp.errors import MarkerError, TreestampError

if TYPE_CHECKING:
    from treestamp.document import DocumentSnapshot
    from treestamp.editor import EditorController


class SvgInsertion:
    """Retain a successful SVG save when the subsequent document write fails."""

    def __init__(self, editor: EditorController, path: str) -> None:
        self.editor = editor
        # No replacement confirmation: this workflow always requires a new path.
        self.prepared = editor.prepare_svg_export(path)
        self.saved: DocumentSnapshot | None = None

    def image_link(self, document: DocumentSnapshot) -> str:
        relative = os.path.relpath(self.prepared.path, document.path.parent)
        url = quote(relative.replace(os.sep, "/"), safe="/")
        return f"![Project structure]({url})"

    def insert(self, document: DocumentSnapshot, line: int) -> str:
        try:
            self._publish(document, line)
        except (TreestampError, OSError, ValueError) as exc:
            if self.saved is not None:
                raise MarkerError(
                    f"SVG was saved to {self.saved.path}; "
                    f"image link not inserted: {exc}"
                ) from exc
            raise
        return "Saved SVG and inserted image link. Nothing staged."

    def _publish(self, document: DocumentSnapshot, line: int) -> None:
        prepared_link = prepare_text_insertion(
            self.image_link(document) + "\n",
            document,
            line,
            repository=self.editor.state.snapshot.repo,
        )
        # Catch a stale document before creating an SVG. Publication checks again.
        _check_current(prepared_link)
        if self.saved is None:
            self.saved = publish_write(self.prepared)
            self.editor.accept_svg_save(self.saved)
        else:
            # A retry writes only the image link, and never overwrites a changed SVG.
            _check_current(replace(self.prepared, previous=self.saved, create=False))
        publish_write(prepared_link)

    def cancelled_message(self) -> str | None:
        if self.saved is None:
            return None
        return f"Saved SVG: {self.saved.path}. Image link not inserted. Nothing staged."
