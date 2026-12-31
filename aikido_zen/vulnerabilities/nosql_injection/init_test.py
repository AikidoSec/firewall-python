from unittest.mock import patch

import pytest
from aikido_zen.helpers.try_decode_as_jwt import try_decode_as_jwt
from aikido_zen.vulnerabilities.nosql_injection import (
    MAX_TRAVERSAL_DEPTH,
    collect_filter_parts_with_operators,
    detect_nosql_injection,
)
from aikido_zen.context import Context
from collections import defaultdict, OrderedDict, ChainMap
from collections.abc import Mapping
from django.utils.datastructures import MultiValueDict


@pytest.fixture
def create_context():
    def _create_context(
        query=None, headers=None, body=None, cookies=None, route_params=None
    ):
        class RequestContext:
            remote_address = "::1"
            method = "GET"
            url = "http://localhost:4000"
            query = {}
            headers = {}
            body = None
            cookies = {}
            route_params = {}
            source = "express"
            route = "/posts/:id"

        RequestContext.query = query if query else {}
        RequestContext.headers = headers if headers else {}
        RequestContext.body = body
        RequestContext.cookies = cookies if cookies else {}
        RequestContext.route_params = route_params if route_params else {}
        return RequestContext()

    return _create_context


def test_empty_filter_and_request(create_context):
    assert detect_nosql_injection(create_context(), {}) == {}


def test_ignore_if_filter_not_object(create_context):
    assert detect_nosql_injection(create_context(), "abc") == {}


def test_ignore_if_and_not_array(create_context):
    assert detect_nosql_injection(create_context(), {"$and": "abc"}) == {}


def test_ignore_if_or_not_array(create_context):
    assert detect_nosql_injection(create_context(), {"$or": "abc"}) == {}


def test_ignore_if_nor_not_array(create_context):
    assert detect_nosql_injection(create_context(), {"$nor": "abc"}) == {}


def test_ignore_if_nor_empty_array(create_context):
    assert detect_nosql_injection(create_context(), {"$nor": []}) == {}


def test_ignore_if_not_not_object(create_context):
    assert detect_nosql_injection(create_context(), {"$not": "abc"}) == {}


def test_filter_with_string_value_and_empty_request(create_context):
    assert detect_nosql_injection(create_context(), {"title": {"title": "title"}}) == {}


def test_filter_with_ne_and_empty_request(create_context):
    assert detect_nosql_injection(create_context(), {"title": {"$ne": None}}) == {}


def test_filter_with_string_value(create_context):
    assert (
        detect_nosql_injection(
            create_context(body={"title": {"title": "title", "a": "b"}}),
            {"title": {"title": "title", "a": "b"}},
        )
        == {}
    )


def test_using_gt_in_query_parameter(create_context):
    assert detect_nosql_injection(
        create_context(query={"title": {"$gt": ""}}), {"title": {"$gt": ""}}
    ) == {
        "injection": True,
        "source": "query",
        "pathToPayload": ".title",
        "payload": {"$gt": ""},
    }


def test_safe_filter(create_context):
    assert (
        detect_nosql_injection(
            create_context(query={"title": "title"}), {"$and": [{"title": "title"}]}
        )
        == {}
    )


def test_using_ne_in_body(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}), {"title": {"$ne": None}}
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_nan_in_body(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": float("nan")}}),
        {"title": {"$ne": float("nan")}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": float("nan")},
    }


def test_using_nin_with_nested_nan_in_body(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$nin": ["a", {"b": float("nan")}]}}),
        {"title": {"$nin": ["a", {"b": float("nan")}]}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$nin": ["a", {"b": float("nan")}]},
    }


def test_does_not_flag_when_only_one_value_is_nan(create_context):
    assert (
        detect_nosql_injection(
            create_context(body={"title": {"$ne": float("nan")}}),
            {"title": {"$ne": 1.5}},
        )
        == {}
    )
    assert (
        detect_nosql_injection(
            create_context(body={"title": {"$ne": 1.5}}),
            {"title": {"$ne": float("nan")}},
        )
        == {}
    )


def test_does_not_change_a_filter_with_nan(create_context):
    nan = float("nan")
    nosql_filter = {"title": {"$nin": [nan]}}
    detect_nosql_injection(create_context(), nosql_filter)
    assert nosql_filter["title"]["$nin"][0] is nan


def test_using_ne_in_body_with_chainmap(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}),
        ChainMap({"title": {"$ne": None}}, {}),
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_in_body_with_ordereddict(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}),
        OrderedDict({"title": {"$ne": None}}),
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_in_body_different_name(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}), {"myTitle": {"$ne": None}}
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_in_headers_with_different_name(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}), {"someField": {"$ne": None}}
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_inside_and(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}),
        {"$and": [{"title": {"$ne": None}}, {"published": True}]},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_inside_or(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}),
        {"$or": [{"title": {"$ne": None}}, {"published": True}]},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_inside_nor(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}),
        {"$nor": [{"title": {"$ne": None}}, {"published": True}]},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_inside_not(create_context):
    assert detect_nosql_injection(
        create_context(body={"title": {"$ne": None}}),
        {"$not": {"title": {"$ne": None}}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".title",
        "payload": {"$ne": None},
    }


def test_using_ne_nested_in_body(create_context):
    assert detect_nosql_injection(
        create_context(body={"nested": {"nested": {"$ne": None}}}),
        {"$not": {"title": {"$ne": None}}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".nested.nested",
        "payload": {"$ne": None},
    }


def test_using_ne_in_jwt_in_headers(create_context):
    assert detect_nosql_injection(
        create_context(
            # JWT token with the following payload:
            # {
            #   "sub": "1234567890",
            #   "username": {
            #     "$ne": null
            #   },
            #   "iat": 1516239022
            # }
            headers={
                "Authorization": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwidXNlcm5hbWUiOnsiJG5lIjpudWxsfSwiaWF0IjoxNTE2MjM5MDIyfQ._jhGJw9WzB6gHKPSozTFHDo9NOHs3CNOlvJ8rWy6VrQ"
            }
        ),
        {"username": {"$ne": None}},
    ) == {
        "injection": True,
        "source": "headers",
        "pathToPayload": ".Authorization<jwt>.username",
        "payload": {"$ne": None},
    }


def test_using_ne_in_jwt_in_bearer_header(create_context):
    assert detect_nosql_injection(
        create_context(
            # JWT token with the following payload:
            # {
            #   "sub": "1234567890",
            #   "username": {
            #     "$ne": null
            #   },
            #   "iat": 1516239022
            # }
            headers={
                "Authorization": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwidXNlcm5hbWUiOnsiJG5lIjpudWxsfSwiaWF0IjoxNTE2MjM5MDIyfQ._jhGJw9WzB6gHKPSozTFHDo9NOHs3CNOlvJ8rWy6VrQ"
            }
        ),
        {"username": {"$ne": None}},
    ) == {
        "injection": True,
        "source": "headers",
        "pathToPayload": ".Authorization<jwt>.username",
        "payload": {"$ne": None},
    }


def test_using_ne_in_jwt_in_cookies(create_context):
    assert detect_nosql_injection(
        create_context(
            # JWT token with the following payload:
            # {
            #   "sub": "1234567890",
            #   "username": {
            #     "$ne": null
            #   },
            #   "iat": 1516239022
            # }
            cookies={
                "session": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwidXNlcm5hbWUiOnsiJG5lIjpudWxsfSwiaWF0IjoxNTE2MjM5MDIyfQ._jhGJw9WzB6gHKPSozTFHDo9NOHs3CNOlvJ8rWy6VrQ"
            }
        ),
        {"username": {"$ne": None}},
    ) == {
        "injection": True,
        "source": "cookies",
        "pathToPayload": ".session<jwt>.username",
        "payload": {"$ne": None},
    }


def test_jwt_lookalike(create_context):
    assert (
        detect_nosql_injection(
            create_context(
                cookies={
                    "session": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwidXNlcm5hbW!iOnsiJG5lIjpudWxsfSwiaWF0IjoxNTE2MjM5MDIyfQ._jhGJw9WzB6gHKPSozTFHDo9NOHs3CNOlvJ8rWy6VrQ"
                }
            ),
            {"username": {"$ne": None}},
        )
        == {}
    )


def test_using_gt_in_query_parameter(create_context):
    assert detect_nosql_injection(
        create_context(query={"age": {"$gt": "21"}}), {"age": {"$gt": "21"}}
    ) == {
        "injection": True,
        "source": "query",
        "pathToPayload": ".age",
        "payload": {"$gt": "21"},
    }


def test_using_gt_in_query_parameter_with_other_params(create_context):
    assert detect_nosql_injection(
        create_context(query={"age": {"$gt": "21"}}),
        {"age": {"$gt": "21", "test": "true"}},
    ) == {
        "injection": True,
        "source": "query",
        "pathToPayload": ".age",
        "payload": {"$gt": "21"},
    }


def test_using_filter_as_body(create_context):
    assert detect_nosql_injection(
        create_context(body={"$gt": "21", "pswd": "Test"}),
        {"$gt": "21", "pswd": "Test"},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".",
        "payload": {"$gt": "21"},
    }


def test_using_gt_and_lt_in_query_parameter(create_context):
    assert detect_nosql_injection(
        create_context(body={"age": {"$gt": "21", "$lt": "100"}}),
        {"age": {"$gt": "21", "$lt": "100"}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".age",
        "payload": {"$gt": "21", "$lt": "100"},
    }


def test_using_gt_and_lt_in_query_parameter_different_name(create_context):
    assert detect_nosql_injection(
        create_context(body={"age": {"$gt": "21", "$lt": "100"}}),
        {"myAge": {"$gt": "21", "$lt": "100"}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".age",
        "payload": {"$gt": "21", "$lt": "100"},
    }


def test_using_gt_and_lt_in_query_parameter_nested(create_context):
    assert detect_nosql_injection(
        create_context(
            body={"nested": {"nested": {"age": {"$gt": "21", "$lt": "100"}}}}
        ),
        {"$and": [{"someAgeField": {"$gt": "21", "$lt": "100"}}]},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".nested.nested.age",
        "payload": {"$gt": "21", "$lt": "100"},
    }


def test_using_gt_and_lt_in_query_parameter_root(create_context):
    assert detect_nosql_injection(
        create_context(body={"$and": [{"someAgeField": {"$gt": "21", "$lt": "100"}}]}),
        {"$and": [{"someAgeField": {"$gt": "21", "$lt": "100"}}]},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".",
        "payload": {"$and": [{"someAgeField": {"$gt": "21", "$lt": "100"}}]},
    }


def test_where(create_context):
    assert detect_nosql_injection(
        create_context(body={"$and": [{"$where": "sleep(1000)"}]}),
        {"$and": [{"$where": "sleep(1000)"}]},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".",
        "payload": {"$and": [{"$where": "sleep(1000)"}]},
    }


def test_array_body(create_context):
    assert detect_nosql_injection(
        create_context(
            body=[
                {
                    "$where": "sleep(1000)",
                },
            ]
        ),
        {
            "$and": [
                {
                    "$where": "sleep(1000)",
                },
            ],
        },
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".[0]",
        "payload": {"$where": "sleep(1000)"},
    }


def test_safe_email_password(create_context):
    assert (
        detect_nosql_injection(
            create_context(
                body={
                    "email": "email",
                    "password": "password",
                }
            ),
            {
                "email": "email",
                "password": "password",
            },
        )
        == {}
    )


def test_flags_pipeline_aggregations(create_context):
    assert detect_nosql_injection(
        create_context(
            body=[
                {
                    "$lookup": {
                        "from": "users",
                        "localField": "Dummy-IdontExist",
                        "foreignField": "Dummy-IdontExist",
                        "as": "user_docs",
                    },
                },
                {
                    "$limit": 1,
                },
            ]
        ),
        [
            {
                "$lookup": {
                    "from": "users",
                    "localField": "Dummy-IdontExist",
                    "foreignField": "Dummy-IdontExist",
                    "as": "user_docs",
                },
            },
            {
                "$limit": 1,
            },
        ],
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".[0]",
        "payload": {
            "$lookup": {
                "from": "users",
                "localField": "Dummy-IdontExist",
                "foreignField": "Dummy-IdontExist",
                "as": "user_docs",
            },
        },
    }

    assert detect_nosql_injection(
        create_context(
            body={
                "username": {
                    "$gt": "",
                },
            }
        ),
        [
            {
                "$match": {
                    "username": {
                        "$gt": "",
                    },
                },
            },
            {
                "$group": {
                    "_id": "$username",
                    "count": {"$sum": 1},
                },
            },
        ],
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {
            "$gt": "",
        },
    }


def test_ignores_safe_pipeline_aggregations(create_context):
    assert (
        detect_nosql_injection(
            create_context(
                body={
                    "username": "admin",
                }
            ),
            [
                {
                    "$match": {
                        "username": "admin",
                    },
                },
                {
                    "$group": {
                        "_id": "$username",
                        "count": {"$sum": 1},
                    },
                },
            ],
        )
        == {}
    )


def test_detects_injection_when_app_merges_user_operators_with_own_dollar_keys(
    create_context,
):
    assert detect_nosql_injection(
        create_context(body={"username": {"$ne": None}}),
        {"title": {"$ne": None, "$exists": True}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": None, "$exists": True},
    }


def test_detects_injection_when_app_prepends_own_dollar_key_before_user_operators(
    create_context,
):
    assert detect_nosql_injection(
        create_context(body={"username": {"$gt": ""}}),
        {"title": {"$exists": True, "$gt": ""}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$exists": True, "$gt": ""},
    }


def test_does_not_flag_when_user_operator_value_differs(create_context):
    assert (
        detect_nosql_injection(
            create_context(body={"username": {"$ne": "different"}}),
            {"title": {"$ne": None, "$exists": True}},
        )
        == {}
    )


def test_detects_injection_when_app_adds_non_dollar_key_to_subobject(create_context):
    assert detect_nosql_injection(
        create_context(body={"field": {"$elemMatch": {"$gt": 5}}}),
        {"items": {"$elemMatch": {"$gt": 5, "verified": True}}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".field.$elemMatch",
        "payload": {"$gt": 5},
    }


def test_does_not_flag_when_user_sends_empty_object(create_context):
    assert (
        detect_nosql_injection(
            create_context(body={"username": {}}),
            {"title": {"$exists": True}},
        )
        == {}
    )


def test_does_not_flag_when_user_object_has_only_non_dollar_keys(create_context):
    assert (
        detect_nosql_injection(
            create_context(body={"username": {"name": "alice"}}),
            {"title": {"$exists": True}},
        )
        == {}
    )


def test_does_not_flag_when_user_dollar_key_absent_from_filter(create_context):
    assert (
        detect_nosql_injection(
            create_context(body={"username": {"$ne": None}}),
            {"title": {"$exists": True}},
        )
        == {}
    )


def test_does_not_flag_when_filter_uses_subset_of_user_operators(create_context):
    assert (
        detect_nosql_injection(
            create_context(body={"username": {"$ne": None, "$gt": 0}}),
            {"title": {"$ne": None}},
        )
        == {}
    )


def test_does_not_flag_when_app_ignores_user_operators_and_uses_hardcoded_filter(
    create_context,
):
    assert (
        detect_nosql_injection(
            create_context(body={"username": {"$ne": None}}),
            {"username": "hardcoded"},
        )
        == {}
    )


def nested_list(depth, leaf):
    current = [leaf]
    for _ in range(depth):
        current = [current]
    return current


def nested_dict(depth, leaf):
    current = leaf
    for _ in range(depth):
        current = {"a": current}
    return current


def test_deeply_nested_body_does_not_hide_injection(create_context):
    assert detect_nosql_injection(
        create_context(
            body={"nested": nested_list(100_000, "x"), "username": {"$ne": None}}
        ),
        {"username": {"$ne": None}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": None},
    }


def test_matches_user_operators_up_to_max_depth_only(create_context):
    assert detect_nosql_injection(
        create_context(body=nested_dict(MAX_TRAVERSAL_DEPTH - 1, {"$ne": None})),
        {"username": {"$ne": None}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".a" * (MAX_TRAVERSAL_DEPTH - 1),
        "payload": {"$ne": None},
    }
    assert (
        detect_nosql_injection(
            create_context(body=nested_dict(MAX_TRAVERSAL_DEPTH, {"$ne": None})),
            {"username": {"$ne": None}},
        )
        == {}
    )


def counting_jwt_checks():
    # Every string in user input is tried as a JWT once per walk.
    return patch(
        "aikido_zen.vulnerabilities.nosql_injection.try_decode_as_jwt",
        wraps=try_decode_as_jwt,
    )


def test_walks_user_input_without_operators_once_per_check(create_context):
    context = create_context(body={"items": [{"name": f"name-{i}"} for i in range(10)]})
    with counting_jwt_checks() as decode:
        assert (
            detect_nosql_injection(
                context,
                {"$and": [{"owner": {"$in": ["a"]}}, {"deleted": {"$ne": True}}]},
            )
            == {}
        )
    assert decode.call_count == 10


def test_checks_a_source_again_after_it_changes_in_place(create_context):
    context = create_context(body={"username": "alice"})
    assert detect_nosql_injection(context, {"username": {"$ne": None}}) == {}
    context.body["username"] = {"$ne": None}
    assert detect_nosql_injection(context, {"username": {"$ne": None}}) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": None},
    }


def test_does_not_walk_user_input_for_a_filter_without_operators(create_context):
    context = create_context(body={"items": [{"name": f"name-{i}"} for i in range(10)]})
    with counting_jwt_checks() as decode:
        assert detect_nosql_injection(context, {"_id": "abc"}) == {}
    assert decode.call_count == 0


def test_walks_user_input_with_operators_once_per_check(create_context):
    body = {"q": {"$ne": 5}, "items": [{"name": f"name-{i}"} for i in range(10)]}
    with counting_jwt_checks() as decode:
        assert (
            detect_nosql_injection(
                create_context(body=body),
                {"$and": [{"owner": {"$in": ["a"]}}, {"deleted": {"$ne": True}}]},
            )
            == {}
        )
    assert decode.call_count == 10


def test_reports_the_first_injection_in_the_user_input(create_context):
    assert detect_nosql_injection(
        create_context(body={"a": {"$gt": ""}, "b": {"$ne": None}}),
        {"x": {"$ne": None}, "y": {"$gt": ""}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".a",
        "payload": {"$gt": ""},
    }


@pytest.mark.parametrize("leaf", ["leaf", float("nan")])
def test_checks_a_filter_nested_deeper_than_the_recursion_limit(create_context, leaf):
    nested = leaf
    for _ in range(3000):
        nested = {"d": nested}
    assert detect_nosql_injection(
        create_context(body={"username": {"$ne": None}}),
        {"nested": nested, "username": {"$ne": None}},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": None},
    }


@pytest.mark.parametrize("age", [5, float("nan")])
def test_checks_a_filter_that_contains_itself(create_context, age):
    nosql_filter = {"username": {"$ne": None}, "age": age}
    nosql_filter["self"] = nosql_filter
    assert detect_nosql_injection(
        create_context(body={"username": {"$ne": None}}), nosql_filter
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": None},
    }


class OperatorsBuiltOnTheFly(Mapping):
    def __init__(self, *keys):
        self._keys = keys

    def __getitem__(self, key):
        return [{"$ne": key}]

    def __iter__(self):
        return iter(self._keys)

    def __len__(self):
        return len(self._keys)


def test_checks_a_filter_with_values_built_on_the_fly(create_context):
    assert detect_nosql_injection(
        create_context(body={"username": {"$ne": "b"}}),
        {"$or": [OperatorsBuiltOnTheFly("a"), OperatorsBuiltOnTheFly("b")]},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": "b"},
    }


def test_checks_a_filter_with_nan_and_values_built_on_the_fly(create_context):
    assert detect_nosql_injection(
        create_context(body={"username": {"$ne": "a"}}),
        {
            "$or": [
                {"username": OperatorsBuiltOnTheFly("a")},
                {"username": OperatorsBuiltOnTheFly("b")},
            ],
            "age": float("nan"),
        },
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": "a"},
    }


def test_checks_a_multi_value_dict_in_a_filter_with_nan(create_context):
    assert detect_nosql_injection(
        create_context(body={"username": {"$ne": "a"}}),
        {"username": MultiValueDict({"$ne": ["a"]}), "age": float("nan")},
    ) == {
        "injection": True,
        "source": "body",
        "pathToPayload": ".username",
        "payload": {"$ne": "a"},
    }


def test_collects_filter_parts_without_copying_them():
    condition = {"$ne": True, "verified": True}
    assert collect_filter_parts_with_operators({"deleted": condition})[0] is condition
