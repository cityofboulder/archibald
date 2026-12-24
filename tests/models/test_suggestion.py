"""Tests for Suggestion."""

from archibald.models.suggestion import Suggestion


class TestFromEsri:
    def test_returns_suggestion_when_entry_given(self):
        entry = {
            "text": "1777 BROADWAY, BOULDER, CO, 80302",
            "magicKey": "dHA9MCN0dj04OTc5MGI3YyNsb2M9MTA4MQ==",
            "isCollection": False,
        }

        result = Suggestion._from_esri(entry)

        assert result == Suggestion(
            text="1777 BROADWAY, BOULDER, CO, 80302",
            magic_key="dHA9MCN0dj04OTc5MGI3YyNsb2M9MTA4MQ==",
            is_collection=False,
        )
