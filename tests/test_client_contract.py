"""Contract examples that should fail before a client tries to run them."""

import json

import pytest

from packages.spec.cases import contract
from packages.spec.cases.source import build


@pytest.fixture(scope="module")
def api():
    path = build.ROOT / "tests/snapshots/openapi.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def names():
    return {"resources": {}, "keys": {}, "types": {}, "operations": {}}


@pytest.fixture
def example():
    return {
        "name": "read the server version",
        "call": {"method": "health", "args": []},
        "exchanges": [
            {
                "request": {"method": "GET", "path": "/v1/health"},
                "response": {"status": 200, "body": {}},
            }
        ],
        "result": None,
    }


@pytest.mark.parametrize(
    "change, message",
    [
        ({"error": {"kind": "protocol"}}, "exactly one"),
        ({"reslut": 42}, "reslut"),
        ({"call": {"method": None, "args": []}}, "method must"),
        ({"call": {"method": "health", "args": [{"$bytes": None}]}}, "base64 string"),
        ({"script": []}, "unknown fields"),
        (
            {"call": {"method": "raw.request", "args": ["GET /v1/missing-fixture/{id}"]}},
            "unknown raw",
        ),
        ({"call": {"method": "raw.request", "args": []}}, "raw.request needs a route"),
        ({"call": {"method": "raw.request", "args": ["GET /v1/events"]}}, "without a stream"),
        ({"call": {"method": "raw.request", "args": ["GET /v1/media/{filename}"]}}, "JSON"),
        ({"call": {"query": "typo", "steps": [], "run": ["take", 1]}}, "unknown query"),
    ],
)
def test_invalid_case_reports_suite_and_name(example, change, message, api, names):
    example.update(change)
    with pytest.raises(ValueError, match="extra.py / read the server version: .*" + message):
        contract.validate({"extra": [example]}, names, api)


def test_void_outcome_must_be_explicit(example, api, names):
    del example["result"]
    with pytest.raises(ValueError, match="exactly one"):
        contract.validate({"extra": [example]}, names, api)


@pytest.mark.parametrize(
    "change, message",
    [
        ({"path": "/v1/missing-fixture/9"}, "unknown request"),
        ({"query": {"limti": "5"}}, "limti.*Allowed parameters: none"),
        ({"keyed": True}, "keyed=False"),
        ({"method": "PATCH", "path": "/v1/notes/1"}, "keyed=True"),
        ({"keyd": True}, "keyd"),
    ],
)
def test_request_must_match_openapi(example, change, message, api, names):
    example["exchanges"][0]["request"].update(change)
    with pytest.raises(ValueError, match=message):
        contract.validate({"extra": [example]}, names, api)


def test_named_operation_needs_its_own_example(example, api, names):
    names["operations"]["health"] = "GET /v1/health"
    contract.validate({"extra": [example]}, names, api)
    example["call"] = {"method": "raw.request", "args": ["GET /v1/health"]}
    with pytest.raises(ValueError, match="add shared examples.*GET /v1/health"):
        contract.validate({"extra": [example]}, names, api)
    names["operations"]["health"] = "GET /v1/typo"
    with pytest.raises(ValueError, match="names.json.*typo"):
        contract.validate({"extra": [example]}, names, api)


def test_new_read_only_post_uses_shared_policy(example, api, names):
    route = "POST /v1/something:new"
    names["operations"]["inspect"] = route
    names["readOnlyPosts"] = ["inspect"]
    paths = {**api["paths"], "/v1/something:new": api["paths"]["/v1/notes:check"]}
    api = {**api, "paths": paths}
    example["call"]["method"] = "inspect"
    request = example["exchanges"][0]["request"]
    request.update(method="POST", path="/v1/something:new")
    contract.validate({"extra": [example]}, names, api)
    example["call"] = {"method": "raw.request", "args": [route]}
    with pytest.raises(ValueError, match="keyed=True"):
        contract.validate({"extra": [example]}, names, api)


def test_older_raw_form_can_address_a_newer_server(example, api, names):
    example["call"] = {"method": "raw.request", "args": ["GET", "/v1/new"]}
    example["exchanges"][0]["request"]["path"] = "/v1/new"
    contract.validate({"extra": [example]}, names, api)


@pytest.mark.parametrize("steps", [None, {}, [{}], [[]], ["select"], [[1]], [["  "]]])
def test_bad_steps_cannot_satisfy_expected_argument_error(steps, api, names):
    names["resources"] = {"/v1/notes": "notes"}
    names["types"] = {"notes": "Note"}
    case = {
        "name": "invalid field",
        "call": {"query": "notes", "steps": steps, "run": ["take", 1]},
        "exchanges": [],
        "error": {"kind": "argument"},
    }
    with pytest.raises(ValueError, match="query.py / invalid field: call: steps"):
        contract.validate({"query": [case]}, names, api)


def test_nested_step_instructions_in_queries_and_script_arguments():
    bad = {"$steps": [{}]}
    query = {"query": "notes", "steps": [["narrow", bad]], "run": ["take", 1]}
    with pytest.raises(ValueError, match=r"steps\[0\].args\[0\].\$steps\[0\]"):
        contract.check_call(query, {}, {"notes"}, scripted=False)
    script = {"query": "notes", "steps": [], "method": "watch", "args": [{"options": [bad]}]}
    with pytest.raises(ValueError, match=r"args\[0\].options\[0\].\$steps\[0\]"):
        contract.check_call(script, {}, {"notes"}, scripted=True)


def test_case_instructions_preserve_invalid_client_arguments_and_literal_data():
    query = {"query": "notes", "steps": [["narrow", {"$steps": [["select"]]}]], "run": ["take", -1]}
    contract.check_call(query, {}, {"notes"}, scripted=False)
    with pytest.raises(ValueError, match="run must"):
        contract.check_call({**query, "run": [None]}, {}, {"notes"}, scripted=False)
    literal = {"$steps": [{}], "other": True}
    contract.check_call({"method": "example", "args": [literal]}, {}, set(), scripted=False)


def test_query_needs_an_actual_request_but_plain_list_does_not(example, api, names):
    names["resources"] = {"/v1/addons": "addons", "/v1/media": "media"}
    names["types"] = {"addons": "Addon", "media": "MediaFile"}
    example["call"] = {"query": "media", "steps": [], "run": ["take", 1]}
    example["exchanges"][0]["request"]["path"] = "/v1/media"
    contract.validate({"extra": [example]}, names, api)
    example["exchanges"] = []
    with pytest.raises(ValueError, match="add shared examples.*GET /v1/media"):
        contract.validate({"extra": [example]}, names, api)


@pytest.mark.parametrize(
    "last, message",
    [
        ({"call": {"method": "health"}}, 'call name in "as"'),
        ({"retry": "a"}, 'call name in "as"'),
        ({"settle": "a", "error": "argument"}, "error kind in an object"),
        ({"settle": "missing", "ok": True}, "unknown call"),
        ({"settle": "a", "error": {}}, "expected an error kind"),
        ({"settle": "a", "ok": True, "result": None}, "exactly one"),
        ({"retry": "a", "as": "a"}, "repeated call"),
        ({"heard": "missing", "calls": []}, "known listener"),
        ({"quiet": True, "close": True}, "exactly one"),
        ({"expect": {}, "response": {}, "stream": True}, "exactly one"),
    ],
)
def test_invalid_script_identifies_the_step(last, message):
    with pytest.raises(ValueError, match="step 2: .*" + message):
        contract.check_script([{"call": {"method": "access"}, "as": "a"}, last])


def test_bad_script_call_reports_original_step_and_source(api, names):
    case = {
        "name": "read twice",
        "script": [
            {"call": {"method": "health"}, "as": "a"},
            {"settle": "a", "ok": True},
            {"call": {"method": "raw.request"}, "as": "b"},
            {"settle": "b", "ok": True},
        ],
    }
    with pytest.raises(ValueError, match="cases/source/extra.py / read twice: step 3: raw.request"):
        contract.validate({"extra": [case]}, names, api)


def test_second_exchange_reports_its_position(example, api, names):
    example["exchanges"].append(
        {"request": {"method": "GET", "path": "/typo"}, "response": {"status": 200, "body": {}}}
    )
    with pytest.raises(ValueError, match="exchange 2: unknown request"):
        contract.validate({"extra": [example]}, names, api)


def test_script_cannot_open_a_stream_on_a_json_endpoint(api, names):
    case = {
        "name": "stream",
        "script": [
            {"call": {"method": "access"}, "as": "a"},
            {"expect": {"method": "GET", "path": "/v1/health"}, "stream": True},
            {"settle": "a", "ok": True},
        ],
    }
    with pytest.raises(ValueError, match="step 2: .*stream requires"):
        contract.validate({"extra": [case]}, names, api)


def test_listener_can_be_checked_without_waiting_for_it_to_end():
    start = {"call": {"method": "onAccessChange"}, "as": "sub", "listener": "changes"}
    contract.check_script([start, {"heard": "changes", "calls": []}])
    with pytest.raises(ValueError, match="settle or heard"):
        contract.check_script([start, {"quiet": True}])


def test_generated_cases_must_match_source_even_when_filenames_match(tmp_path):
    expected = {"sample": '{"cases":[{"name":"first"},{"name":"second"}]}'}
    path = tmp_path / "sample.json"
    with pytest.raises(ValueError, match="sample.json"):
        build.check_files(expected, tmp_path)
    path.write_text('{"cases":[{"name":"first"}]}')
    with pytest.raises(ValueError, match="sample.json"):
        build.check_files(expected, tmp_path)
    assert "second" not in path.read_text()
    path.write_text(expected["sample"])
    build.check_files(expected, tmp_path)
    (tmp_path / "obsolete.json").write_text("{}")
    with pytest.raises(ValueError, match="obsolete.json"):
        build.check_files(expected, tmp_path)
