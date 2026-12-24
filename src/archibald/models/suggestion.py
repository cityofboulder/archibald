"""Suggestion: one address or place a locator suggested."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True)
class Suggestion:
    """An address or place that matches the text typed so far.

    Attributes:
        text: The suggested address or place, as the locator writes it.
        magic_key: The locator's key for this suggestion, to pass with
            ``text`` to ``GeocodeService.find_candidates()``.
        is_collection: Whether it stands for a group of places, such as
            "Coffee shops", rather than one.
    """

    text: str
    magic_key: str
    is_collection: bool

    # ------------------------------------------------------------------
    # Private methods
    # ------------------------------------------------------------------

    @classmethod
    def _from_esri(cls, entry: dict) -> Self:
        """Parse one entry of a response's ``suggestions``.

        Args:
            entry: The entry, ``{text, magicKey, isCollection}``.
        """
        return cls(
            text=entry["text"],
            magic_key=entry["magicKey"],
            is_collection=entry["isCollection"],
        )
