"""Permissions: every route and action declares a fitting one, and roles enforce them (6.5a)."""

import pytest
from access import key_required
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from tsunagi.adapters.anki.decks import create_deck_if_missing
from tsunagi.app import app
from tsunagi.http.compat import ankiconnect
from tsunagi.http.compat.registry import AnkiConnectRegistry, registry
from tsunagi.http.middleware import ApiKeyAuthMiddleware, check_route_permission
from tsunagi.shared.permissions import (
    BUILTIN_ROLES,
    PERMISSIONS,
    allows,
    declaration_problem,
    requires,
)


def test_every_route_permission_fits_its_path():
    # app.py checks this too, but only for the routes above its check.
    routes = [route for route in app.routes if isinstance(route, APIRoute)]
    problems = [declaration_problem(r.methods, r.path, r.openapi_extra) for r in routes]
    assert routes and [p for p in problems if p] == []


@pytest.mark.parametrize(
    ("method", "path", "extra"),
    [
        ("GET", "/v1/tags/{id}", requires("read:tags")),
        ("POST", "/v1/note-types/query", requires("read:note_types")),
        ("PUT", "/v1/note-types/{id}/fields:order", requires("write:note_types")),
        ("POST", "/v1/gui:browse", requires("gui")),
        ("POST", "/v1/notes:check", requires("read:notes", because="Only checks")),
        ("GET", "/v1/version", requires("public", because="No user data")),
    ],
)
def test_permission_that_fits_its_path_or_says_why_is_accepted(method, path, extra):
    assert declaration_problem({method}, path, extra) is None


@pytest.mark.parametrize(
    ("method", "path", "extra", "problem"),
    [
        ("GET", "/v1/tags/count", requires("read:notes"), "implies read:tags"),
        ("POST", "/v1/tags", requires("read:tags"), "implies write:tags"),
        ("GET", "/v1/tags", requires("write:tags"), "implies read:tags"),
        ("DELETE", "/v1/tags/query", requires("read:tags"), "implies write:tags"),
        ("GET", "/v1/public", requires("public"), "no known permission"),
        ("GET", "/stats", requires("public"), "no known permission"),
        ("GET", "/v1/tags", requires("read:notes", because=" "), "implies read:tags"),
        ("GET", "/v1/tags", requires("read:tags", because="Reads"), "Remove the reason"),
        ("GET", "/v1/tags", None, "declares no known permission"),
    ],
)
def test_permission_that_does_not_fit_its_path_is_rejected(method, path, extra, problem):
    message = declaration_problem({method}, path, extra)
    assert message.startswith(f"{method} {path}") and problem in message


@pytest.mark.parametrize(
    ("permission", "saved"), [("read:decks", False), ("public", False), ("write:decks", True)]
)
def test_a_route_that_declares_a_read_cannot_write(col, reset_settings, permission, saved):
    probe = FastAPI(dependencies=[Depends(check_route_permission)])
    probe.add_middleware(ApiKeyAuthMiddleware, settings=reset_settings)
    probe.get("/v1/probe", openapi_extra=requires(permission))(
        lambda: create_deck_if_missing("New")
    )
    http = TestClient(probe, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    if saved:
        assert http.get("/v1/probe").status_code == 200
    else:
        with pytest.raises(
            RuntimeError, match=rf"GET /v1/probe \({permission}\) started .*create_deck_if_missing"
        ):
            http.get("/v1/probe")
    assert bool(col.decks.id_for_name("New")) is saved


@pytest.mark.parametrize(
    ("permission", "saved"),
    [("read:decks", False), ("public", False), ("write:decks", True)],
)
def test_an_action_that_declares_a_read_cannot_write(
    col, reset_settings, monkeypatch, caplog, permission, saved
):
    probe = AnkiConnectRegistry()
    probe.register("guiBrowse", permission=permission)(
        lambda _params: create_deck_if_missing("New")
    )
    monkeypatch.setattr(ankiconnect, "registry", probe)
    reply = ankiconnect.handle_ankiconnect_rpc({"action": "guiBrowse", "version": 6})
    assert (reply["error"] is None) is saved
    assert bool(col.decks.id_for_name("New")) is saved
    assert saved or f"action guiBrowse ({permission}) started" in caplog.text


def test_every_compat_action_declares_a_known_permission():
    undeclared = [
        a for a in registry.list_actions() if registry.permission_of(a) not in PERMISSIONS
    ]
    assert registry.list_actions() and not undeclared


def test_default_role_allows_every_ankiconnect_action():
    # Swapping Tsunagi in for AnkiConnect must just work.
    grants = frozenset(BUILTIN_ROLES["default"]["grants"])
    assert [
        a for a in registry.list_actions() if not allows(grants, registry.permission_of(a))
    ] == []


def test_unknown_permission_is_rejected():
    with pytest.raises(ValueError):
        requires("write:everything")
    with pytest.raises(ValueError):
        AnkiConnectRegistry().register("x", permission="write:everything")


def test_an_area_grant_covers_its_names_but_a_name_does_not_cover_the_area():
    assert allows(frozenset({"write"}), "write:notes")
    assert allows(frozenset({"write"}), "write")
    assert not allows(frozenset({"write:notes"}), "write")  # undo needs all of write
    assert not allows(frozenset({"write:notes"}), "write:cards")


@pytest.fixture()
def read_only(reset_settings):
    reset_settings.update(**key_required("ro", role="read_only", name="Dashboard"))
    return {"X-Api-Key": "ro"}


def test_read_only_app_reads_but_cannot_write_through_v1(client, col, read_only):
    assert client.get("/v1/decks", headers=read_only).status_code == 200
    resp = client.post("/v1/decks", json={"name": "Nope"}, headers=read_only)
    assert resp.status_code == 403
    assert resp.json()["detail"] == (
        "Dashboard has the role 'Read-only', which does not allow write:decks; "
        "change it in Tsunagi's settings"
    )
    assert "Nope" not in [d.name for d in col.decks.all_names_and_ids()]


def test_read_only_app_reads_but_cannot_write_through_ankiconnect(client, col, read_only):
    names = client.post("/", json={"action": "deckNames", "version": 6, "key": "ro"}).json()
    assert names == {"result": ["Default"], "error": None}
    denied = client.post(
        "/", json={"action": "createDeck", "version": 6, "key": "ro", "params": {"deck": "Nope"}}
    ).json()
    assert denied["result"] is None and "does not allow write:decks" in denied["error"]
    assert "Nope" not in [d.name for d in col.decks.all_names_and_ids()]


def test_an_app_turned_off_is_refused_and_does_not_fall_back_to_no_key(client, col, reset_settings):
    # This computer's No key row stays Default, so falling back would let it in.
    reset_settings.update(
        apps=[{"name": "Yomitan", "key": "yk", "role": "default", "enabled": False}]
    )
    resp = client.get("/v1/decks", headers={"X-Api-Key": "yk"})
    assert resp.status_code == 403
    assert resp.json()["detail"] == (
        "Yomitan is turned off; turn it on under Apps & keys in Tsunagi's settings"
    )
    denied = client.post("/", json={"action": "deckNames", "version": 6, "key": "yk"}).json()
    assert denied["result"] is None and "Yomitan is turned off" in denied["error"]
    assert client.get("/v1/decks").status_code == 200  # keyless callers are unaffected


def test_undo_needs_all_of_write(client, reset_settings):
    reset_settings.update(
        roles={"notes": {"name": "Notes", "grants": ["write:notes", "gui"]}},
        no_key_local_role="notes",
    )
    resp = client.post("/v1/gui:undo")
    assert resp.status_code == 403 and "does not allow write" in resp.json()["detail"]


def test_capabilities_show_the_calling_apps_permissions(client, read_only):
    ops = client.get("/v1/capabilities", headers=read_only).json()["operations"]
    assert ops["GET /v1/decks"]["status"] == "available"
    assert ops["POST /v1/decks"]["status"] == "disabled"
    assert ops["POST /v1/decks"]["setting"] == "permissions.write:decks"
