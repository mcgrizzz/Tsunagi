"""Nested request regressions independent of the optional upstream checkout."""

import pytest

from tsunagi.adapters.settings import Settings
from tsunagi.http.compat.ankiconnect import handle_ankiconnect_rpc


def test_nested_null_parameters_are_empty(client):
    reply = client.post(
        "/",
        json={
            "action": "multi",
            "version": 6,
            "params": {
                "actions": [
                    {"action": "version", "version": 6, "params": None},
                    {"action": "version", "version": 6},
                ]
            },
        },
    ).json()
    assert reply == {
        "result": [{"result": 6, "error": None}, {"result": 6, "error": None}],
        "error": None,
    }


@pytest.mark.parametrize("version,bare", [(None, True), ("6", False)])
def test_nested_null_or_decimal_string_version_is_read(col, client, version, bare):
    reply = client.post(
        "/",
        json={
            "action": "multi",
            "version": 6,
            "params": {
                "actions": [
                    {
                        "action": "createDeck",
                        "version": version,
                        "params": {"deck": "Version write"},
                    },
                ]
            },
        },
    ).json()
    deck = col.decks.id("Version write", create=False)
    assert reply == {"result": [deck if bare else {"result": deck, "error": None}], "error": None}


@pytest.mark.parametrize("version", [{}, []])
def test_nested_bad_version_does_not_undo_completed_write(col, client, version):
    reply = client.post(
        "/",
        json={
            "action": "multi",
            "version": 6,
            "params": {
                "actions": [
                    {"action": "createDeck", "params": {"deck": "Version write"}},
                    {"action": "createDeck", "version": version, "params": {"deck": "Not written"}},
                    {"action": "version", "version": 6},
                ]
            },
        },
    ).json()
    assert reply["result"][1:] == [
        {"result": None, "error": "version must be an integer."},
        {"result": 6, "error": None},
    ]
    assert col.decks.by_name("Version write") is not None
    assert col.decks.by_name("Not written") is None


def test_nested_fractional_version_is_refused(client):
    reply = client.post(
        "/",
        json={
            "action": "multi",
            "version": 6,
            "params": {
                "actions": [
                    {"action": "version", "version": 4.5},
                ]
            },
        },
    ).json()
    assert reply == {
        "result": [{"result": None, "error": "version must be an integer."}],
        "error": None,
    }


def test_nested_permission_missing_context_fails_without_prompt():
    prompts = []
    reply = handle_ankiconnect_rpc(
        {
            "action": "multi",
            "version": 6,
            "params": {
                "actions": [
                    {"action": "requestPermission", "version": 6},
                ]
            },
        },
        settings=Settings({}),
        ask_permission=lambda origin: prompts.append(origin),
    )
    assert reply == {
        "result": [
            {
                "result": None,
                "error": (
                    "AnkiConnect.requestPermission() missing 2 required positional arguments: 'origin' and 'allowed'"
                ),
            }
        ],
        "error": None,
    }
    assert prompts == []


@pytest.mark.parametrize("allowed", [True, False, None, "yes"])
def test_nested_permission_uses_supplied_allowed_value(allowed):
    prompts = []

    def deny(origin):
        prompts.append(origin)
        return False

    reply = handle_ankiconnect_rpc(
        {
            "action": "multi",
            "version": 6,
            "params": {
                "actions": [
                    {
                        "action": "requestPermission",
                        "version": 6,
                        "params": {"origin": "", "allowed": allowed},
                    },
                ]
            },
        },
        settings=Settings({}),
        ask_permission=deny,
    )
    permission = (
        {"permission": "granted", "requireApikey": False, "version": 6}
        if allowed
        else {"permission": "denied"}
    )
    assert reply == {"result": [{"result": permission, "error": None}], "error": None}
    assert prompts == ([] if allowed else [""])
