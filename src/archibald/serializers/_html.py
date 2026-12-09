"""Convert the HTML that portals store in item text fields to plain text."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import ClassVar


class _TextExtractor(HTMLParser):
    """Collect an HTML document's text, with block tags as line breaks."""

    _BLOCK_TAGS: ClassVar[frozenset[str]] = frozenset(
        {"br", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "p", "tr"}
    )
    _SKIPPED_TAGS: ClassVar[frozenset[str]] = frozenset({"script", "style"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip_depth = 0

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def text(self) -> str:
        """The text collected so far, before whitespace cleanup."""
        return "".join(self._parts)

    # ------------------------------------------------------------------
    # Public methods
    # ------------------------------------------------------------------

    def handle_data(self, data: str) -> None:
        """Keep text outside skipped tags, with HTML whitespace as spaces."""
        if not self._skip_depth:
            self._parts.append(re.sub(r"\s+", " ", data))

    def handle_endtag(self, tag: str) -> None:
        """Close a skipped tag, or end a block with a line break."""
        if tag in self._SKIPPED_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        """Treat a self-closing block tag (``<br />``) as one line break."""
        if tag in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_starttag(self, tag: str, attrs: list) -> None:
        """Open a skipped tag, or start a block with a line break."""
        if tag in self._SKIPPED_TAGS:
            self._skip_depth += 1
        elif tag in self._BLOCK_TAGS:
            self._parts.append("\n")


def strip_html(text: str | None) -> str | None:
    """Convert HTML to plain text.

    Entities are unescaped and links keep only their text. Block tags
    (``p``, ``div``, ``br``, ``li``, ``h1``-``h6``, ``tr``) become line
    breaks, ``script`` and ``style`` content is dropped, runs of spaces
    (``&nbsp;`` included) collapse to one, at most one blank line is kept in
    a row, and the ends are trimmed. Plain text passes through with its
    whitespace collapsed.

    Args:
        text: The HTML, or None.

    Returns:
        The plain text, or None when *text* is None or nothing is left.
    """
    if text is None:
        return None
    parser = _TextExtractor()
    parser.feed(text)
    parser.close()
    lines = (
        re.sub(r" +", " ", line.replace("\xa0", " ")).strip()
        for line in parser.text.split("\n")
    )
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return result or None
