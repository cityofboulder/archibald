"""Tests for the deprecation shims that keep 1.x call styles working."""

import inspect
import re
import warnings

import pytest

from archibald.serializers._query import ESRI_DISTANCE_UNITS
from archibald._deprecations import (
    QUERY_KWARG_REPLACEMENTS,
    resolve_legacy_units,
    warn_if_user_subclass,
    warn_replaced_kwargs,
)
from tests.helpers import (
    DeprecatedTarget,
    LegacyPositionalTarget,
)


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


class TestDeprecatedClassEntry:
    def test_warns_once_at_callers_line_when_nested_entry_runs(self):
        with pytest.warns(DeprecationWarning) as record:
            DeprecatedTarget(nested=True)

        assert [(str(w.message), w.filename) for w in record] == [
            ("DeprecatedTarget is deprecated", __file__)
        ]

    @pytest.mark.anyio
    async def test_warns_once_at_callers_line_when_async_entry_is_awaited(self):
        with pytest.warns(DeprecationWarning) as record:
            await DeprecatedTarget.build()

        assert [(str(w.message), w.filename) for w in record] == [
            ("DeprecatedTarget is deprecated", __file__)
        ]

    def test_warns_again_when_called_after_an_entry_raised(self):
        with pytest.warns(DeprecationWarning), pytest.raises(ValueError, match="boom"):
            DeprecatedTarget.fail()

        with pytest.warns(DeprecationWarning) as record:
            DeprecatedTarget()

        assert len(record) == 1


class TestWarnIfUserSubclass:
    def test_warns_at_callers_line_when_module_is_outside_archibald(self):
        subclass = type("Subclass", (DeprecatedTarget,), {"__module__": "mypackage"})

        with pytest.warns(DeprecationWarning) as record:
            warn_if_user_subclass(subclass)

        assert [(str(w.message), w.filename) for w in record] == [
            ("DeprecatedTarget is deprecated", __file__)
        ]

    @pytest.mark.parametrize(
        "module",
        ["archibald", "archibald.services.layers.feature_layer"],
        ids=["package", "submodule"],
    )
    def test_does_not_warn_when_archibald_defines_the_subclass(self, module):
        subclass = type("Subclass", (DeprecatedTarget,), {"__module__": module})

        with warnings.catch_warnings():
            warnings.simplefilter("error")

            warn_if_user_subclass(subclass)


class TestResolveLegacyUnits:
    @pytest.mark.parametrize(
        "esri_name,simple",
        [(esri, simple) for simple, esri in ESRI_DISTANCE_UNITS.items()],
        ids=list(ESRI_DISTANCE_UNITS),
    )
    def test_maps_and_warns_when_units_is_an_esri_name(self, esri_name, simple):
        match = re.escape(
            f"Passing units={esri_name!r} to query() is deprecated and will be "
            f"removed in 2.0; pass units={simple!r}."
        )

        with pytest.warns(DeprecationWarning, match=match):
            result = resolve_legacy_units("query", esri_name, stacklevel=1)

        assert result == simple

    @pytest.mark.parametrize(
        "units",
        ["meters", "us_nautical_miles", None],
        ids=["meters", "us_nautical_miles", "none"],
    )
    def test_returns_units_unchanged_when_not_an_esri_name(self, units):
        with warnings.catch_warnings():
            warnings.simplefilter("error")

            result = resolve_legacy_units("query", units, stacklevel=1)

        assert result == units

    def test_warning_points_at_caller_when_units_is_an_esri_name(self):
        with pytest.warns(DeprecationWarning) as record:
            resolve_legacy_units("query", "esriSRUnit_Meter", stacklevel=1)  # type: ignore

        assert record[0].filename == __file__


class TestWarnReplacedKwargs:
    @pytest.mark.parametrize(
        "kwargs,listed",
        [
            ({"orderByFields": "Name DESC"}, "orderByFields (use order_by)"),
            (
                {"geometryType": "esriGeometryPoint"},
                "geometryType (drop it; it's inferred from geometry)",
            ),
            (
                {
                    "orderByFields": "Name DESC",
                    "resultType": "tile",
                    "spatialRel": "esriSpatialRelWithin",
                },
                "orderByFields (use order_by), spatialRel (use spatial_rel "
                "with simple names, e.g. 'intersects')",
            ),
        ],
        ids=["one_key", "geometry_type", "mixed_keys_listed_in_one_warning"],
    )
    def test_warns_once_naming_each_replacement_when_kwargs_have_one(
        self, kwargs, listed
    ):
        match = re.escape(
            f"These query() kwargs are deprecated and will be removed in 2.0: {listed}."
        )

        with pytest.warns(DeprecationWarning, match=match) as record:
            warn_replaced_kwargs(
                "query", kwargs, QUERY_KWARG_REPLACEMENTS, stacklevel=1
            )

        assert len(record) == 1

    @pytest.mark.parametrize(
        "kwargs",
        [{}, {"resultType": "tile"}],
        ids=["no_kwargs", "unreplaced_kwarg"],
    )
    def test_does_not_warn_when_no_kwarg_has_a_replacement(self, kwargs):
        with warnings.catch_warnings():
            warnings.simplefilter("error")

            warn_replaced_kwargs(
                "query", kwargs, QUERY_KWARG_REPLACEMENTS, stacklevel=1
            )

    def test_warning_points_at_caller_when_kwargs_have_a_replacement(self):
        with pytest.warns(DeprecationWarning) as record:
            warn_replaced_kwargs(
                "query",
                {"orderByFields": "Name DESC"},
                QUERY_KWARG_REPLACEMENTS,
                stacklevel=1,
            )

        assert record[0].filename == __file__
