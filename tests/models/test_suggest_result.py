"""Tests for SuggestResult."""

from archibald.models.suggest_result import SuggestResult
from archibald.models.suggestion import Suggestion


class TestToFrame:
    def test_returns_one_row_per_suggestion_in_order_when_suggestions_found(self):
        suggestions = (
            Suggestion(text="Coffee Shop", magic_key="key-1", is_collection=True),
            Suggestion(text="1777 BROADWAY", magic_key="key-2", is_collection=False),
        )

        result = SuggestResult(suggestions=suggestions).to_frame()

        assert result.to_dict("records") == [vars(s) for s in suggestions]

    def test_has_a_column_per_suggestion_field_when_none_found(self):
        result = SuggestResult(suggestions=()).to_frame()

        assert list(result.columns) == ["text", "magic_key", "is_collection"]
