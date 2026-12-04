"""Tests for the deprecation shims on layer methods."""

import inspect
import re
import warnings

import pytest

from tests.helpers import LegacyPositionalTarget


class TestDeprecatePositional:
    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "args,expected,named",
        [
            (
                (["A"],),
                {"out_fields": ["A"]},
                "out_fields",
            ),
            (
                (["A"], False),
                {"out_fields": ["A"], "return_geometry": False},
                "out_fields, return_geometry",
            ),
            (
                (["A"], False, 2876),
                {"out_fields": ["A"], "return_geometry": False, "out_sr": 2876},
                "out_fields, return_geometry, out_sr",
            ),
            (
                (["A"], False, 2876, True),
                {
                    "out_fields": ["A"],
                    "return_geometry": False,
                    "out_sr": 2876,
                    "apply_coded_values": True,
                },
                "out_fields, return_geometry, out_sr, apply_coded_values",
            ),
        ],
        ids=["one", "two", "three", "four"],
    )
    async def test_maps_and_warns_when_legacy_args_given_positionally(
        self, legacy_positional_target, args, expected, named
    ):
        pronoun = "it" if len(args) == 1 else "them"
        match = re.escape(
            f"Passing {named} to method() positionally is deprecated and will be "
            f"removed in 2.0; pass {pronoun} by keyword."
        )

        with pytest.warns(DeprecationWarning, match=match):
            result = await legacy_positional_target.method("Status = 1", *args)

        assert result == {
            "where": "Status = 1",
            "out_fields": None,
            "return_geometry": True,
            "out_sr": None,
            "apply_coded_values": False,
            **expected,
        }

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "args,kwargs",
        [
            ((), {}),
            (("Status = 1",), {}),
            (("Status = 1",), {"out_fields": ["A"], "return_geometry": False}),
            ((), {"where": "Status = 1", "out_sr": 2876}),
        ],
        ids=["no_args", "where_only", "where_and_keywords", "keywords_only"],
    )
    async def test_does_not_warn_when_no_legacy_args_given_positionally(
        self, legacy_positional_target, args, kwargs
    ):
        with warnings.catch_warnings():
            warnings.simplefilter("error")

            await legacy_positional_target.method(*args, **kwargs)

    @pytest.mark.anyio
    async def test_raises_when_too_many_positional_args_given(
        self, legacy_positional_target
    ):
        with pytest.raises(
            TypeError,
            match=re.escape(
                "method() takes from 1 to 6 positional arguments but 7 were given"
            ),
        ):
            await legacy_positional_target.method("1=1", ["A"], False, 2876, True, 1)

    @pytest.mark.anyio
    async def test_raises_when_legacy_arg_also_given_by_keyword(
        self, legacy_positional_target
    ):
        with pytest.raises(
            TypeError,
            match=re.escape("method() got multiple values for argument 'out_fields'"),
        ):
            await legacy_positional_target.method("1=1", ["A"], out_fields=["B"])

    @pytest.mark.anyio
    async def test_warning_points_at_caller_when_legacy_args_given(
        self, legacy_positional_target
    ):
        with pytest.warns(DeprecationWarning) as record:
            await legacy_positional_target.method("1=1", ["A"])

        assert record[0].filename == __file__

    def test_signature_shows_keyword_only_params_when_decorated(self):
        signature = inspect.signature(LegacyPositionalTarget.method)

        kinds = {name: param.kind for name, param in signature.parameters.items()}

        assert kinds == {
            "self": inspect.Parameter.POSITIONAL_OR_KEYWORD,
            "where": inspect.Parameter.POSITIONAL_OR_KEYWORD,
            "out_fields": inspect.Parameter.KEYWORD_ONLY,
            "return_geometry": inspect.Parameter.KEYWORD_ONLY,
            "out_sr": inspect.Parameter.KEYWORD_ONLY,
            "apply_coded_values": inspect.Parameter.KEYWORD_ONLY,
        }
