"""Tests for the deprecation shims that keep 1.x call styles working."""

import inspect
import re
import warnings

import pytest

from archibald.client import ArchieClient
from archibald.serializers._query import ESRI_DISTANCE_UNITS
from archibald._deprecations import (
    QUERY_KWARG_REPLACEMENTS,
    resolve_legacy_units,
    warn_replaced_kwargs,
)
from tests.helpers import (
    REST_SERVICES_URL,
    LegacyPositionalTarget,
    renamed_kwargs_target,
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


class TestDeprecateLegacyClientArgs:
    @pytest.mark.parametrize(
        "count,named,expected_timeout",
        [
            (1, "base_url", 60.0),
            (2, "base_url, auth", 60.0),
            (3, "base_url, auth, timeout", 30.0),
        ],
        ids=["base_url", "base_url_and_auth", "base_url_auth_and_timeout"],
    )
    def test_maps_and_warns_when_legacy_args_given_positionally(
        self, static_auth, count, named, expected_timeout
    ):
        args = (REST_SERVICES_URL, static_auth, 30.0)[:count]
        kwargs = {"auth": static_auth} if count == 1 else {}
        match = re.escape(
            f"Passing {named} to ArchieClient() positionally is deprecated and will "
            "be removed in 2.0; pass auth first and base_url by keyword."
        )

        with pytest.warns(DeprecationWarning, match=match):
            client = ArchieClient(*args, **kwargs)  # type: ignore

        assert (client._base_url, client._auth, client._request_timeout) == (
            REST_SERVICES_URL,
            static_auth,
            expected_timeout,
        )

    @pytest.mark.parametrize(
        "positional,keywords",
        [
            (False, {}),
            (True, {}),
            (True, {"base_url": REST_SERVICES_URL}),
            (False, {"base_url": REST_SERVICES_URL, "auth": None}),
        ],
        ids=["no_args", "auth_only", "auth_and_base_url", "keywords_only"],
    )
    def test_does_not_warn_when_called_without_legacy_positionals(
        self, static_auth, positional, keywords
    ):
        args = (static_auth,) if positional else ()

        with warnings.catch_warnings():
            warnings.simplefilter("error")

            ArchieClient(*args, **keywords)

    def test_raises_when_too_many_legacy_positionals_given(self, static_auth):
        args = (REST_SERVICES_URL, static_auth, 60.0, 20, 4, 300.0, None, 1, 2)

        with pytest.raises(
            TypeError,
            match=re.escape(
                "ArchieClient.__init__() takes from 1 to 9 positional arguments "
                "but 10 were given"
            ),
        ):
            ArchieClient(*args)  # type: ignore

    def test_raises_when_legacy_positional_also_given_by_keyword(self, static_auth):
        with pytest.raises(
            TypeError,
            match=re.escape(
                "ArchieClient.__init__() got multiple values for argument 'auth'"
            ),
        ):
            ArchieClient(REST_SERVICES_URL, static_auth, auth=static_auth)  # type: ignore

    def test_raises_when_base_url_given_positionally_after_auth(self, static_auth):
        with pytest.raises(
            TypeError,
            match=re.escape(
                "ArchieClient.__init__() takes from 1 to 2 positional arguments "
                "but 3 were given"
            ),
        ):
            ArchieClient(static_auth, REST_SERVICES_URL)  # type: ignore

    def test_warning_points_at_caller_when_legacy_positionals_given(self, static_auth):
        with pytest.warns(DeprecationWarning) as record:
            ArchieClient(REST_SERVICES_URL, static_auth)  # type: ignore

        assert record[0].filename == __file__

    def test_signature_shows_keyword_only_params_when_decorated(self):
        signature = inspect.signature(ArchieClient.__init__)

        kinds = {name: param.kind for name, param in signature.parameters.items()}

        assert kinds == {
            "self": inspect.Parameter.POSITIONAL_OR_KEYWORD,
            "auth": inspect.Parameter.POSITIONAL_OR_KEYWORD,
            "base_url": inspect.Parameter.KEYWORD_ONLY,
            "timeout": inspect.Parameter.KEYWORD_ONLY,
            "max_concurrent_requests": inspect.Parameter.KEYWORD_ONLY,
            "max_concurrent_jobs": inspect.Parameter.KEYWORD_ONLY,
            "job_timeout": inspect.Parameter.KEYWORD_ONLY,
            "use_server_async": inspect.Parameter.KEYWORD_ONLY,
            "max_batch_bytes": inspect.Parameter.KEYWORD_ONLY,
        }


class TestDeprecateRenamedKwargs:
    @pytest.mark.parametrize(
        "kwargs,expected,listed",
        [
            (
                {"old_a": "x"},
                {"value": 0, "new_a": "x", "new_b": "b"},
                "old_a (use new_a)",
            ),
            (
                {"old_a": "x", "old_b": "y"},
                {"value": 0, "new_a": "x", "new_b": "y"},
                "old_a (use new_a), old_b (use new_b)",
            ),
            (
                {"value": 1, "old_b": "y", "new_a": "x"},
                {"value": 1, "new_a": "x", "new_b": "y"},
                "old_b (use new_b)",
            ),
        ],
        ids=["one_old_name", "two_old_names_in_one_warning", "old_mixed_with_new"],
    )
    def test_maps_and_warns_once_when_old_names_given(self, kwargs, expected, listed):
        match = re.escape(
            f"These target() kwargs are deprecated and will be removed in 2.0: {listed}."
        )

        with pytest.warns(DeprecationWarning, match=match) as record:
            result = renamed_kwargs_target(**kwargs)

        assert result == expected
        assert len(record) == 1

    @pytest.mark.parametrize(
        "args,kwargs",
        [((), {}), ((1,), {"new_a": "x", "new_b": "y"})],
        ids=["no_args", "new_names"],
    )
    def test_does_not_warn_when_no_old_name_given(self, args, kwargs):
        with warnings.catch_warnings():
            warnings.simplefilter("error")

            renamed_kwargs_target(*args, **kwargs)

    def test_raises_when_old_and_new_name_both_given(self):
        match = re.escape(
            "target() got values for both 'old_a' and its replacement 'new_a'"
        )

        with pytest.raises(TypeError, match=match):
            renamed_kwargs_target(old_a="x", new_a="y")  # type: ignore

    def test_warning_points_at_caller_when_old_name_given(self):
        with pytest.warns(DeprecationWarning) as record:
            renamed_kwargs_target(old_a="x")  # type: ignore

        assert record[0].filename == __file__

    def test_signature_shows_new_names_when_decorated(self):
        params = list(inspect.signature(renamed_kwargs_target).parameters)

        assert params == ["value", "new_a", "new_b"]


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
