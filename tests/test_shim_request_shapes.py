"""HTTP and multi request boundaries, without an upstream checkout dependency."""

import pytest


@pytest.mark.parametrize("params", [None, []])
def test_null_or_empty_list_params_are_empty(client, params):
    # AnkiConnect since its rewrite (legacy.py legacy_request); before, a schema error.
    response = client.post("/", json={"action": "version", "version": 6, "params": params})
    assert response.json() == {"result": 6, "error": None}


@pytest.mark.parametrize(
    "body,error",
    [
        ({"action": "version", "version": {}}, "version must be an integer."),
        ({"action": "version", "version": 6.5}, "version must be an integer."),
        ({"action": "version", "version": True}, "version must be an integer."),
        ({"action": "version", "version": 6, "params": "x"}, "params must be an object."),
        ([1], "Legacy requests must be objects."),
    ],
)
def test_invalid_envelopes_get_ankiconnects_messages(client, monkeypatch, body, error):
    from tsunagi.http.compat.registry import registry

    def unexpected_dispatch(*args, **kwargs):
        pytest.fail("invalid HTTP params reached an action handler")

    monkeypatch.setattr(registry, "handle", unexpected_dispatch)
    response = client.post("/", json=body)
    assert response.status_code == 200
    assert response.json() == {"result": None, "error": error}


@pytest.mark.parametrize("malformed", [None, "invalid", []])
def test_multi_stops_after_malformed_entry_without_rolling_back(col, client, malformed):
    response = client.post(
        "/",
        json={
            "action": "multi",
            "version": 6,
            "params": {
                "actions": [
                    {"action": "createDeck", "params": {"deck": "Shape prefix"}},
                    malformed,
                    {"action": "createDeck", "params": {"deck": "Shape suffix"}},
                ]
            },
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "result": None,
        "error": (f"'{type(malformed).__name__}' object has no attribute 'get'"),
    }
    assert col.decks.by_name("Shape prefix") is not None
    assert col.decks.by_name("Shape suffix") is None


@pytest.mark.parametrize("actions", [[], {}, ""])
def test_multi_accepts_empty_iterables(client, actions):
    response = client.post(
        "/",
        json={
            "action": "multi",
            "version": 6,
            "params": {"actions": actions},
        },
    )
    assert response.json() == {"result": [], "error": None}
