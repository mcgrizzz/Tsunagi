import pytest
from access import key_required

from tsunagi.adapters import request_log
from tsunagi.adapters.request_reasons import explain
from tsunagi.shared.permissions import PERMISSIONS, PUBLIC, Caller, denied_message


@pytest.fixture(autouse=True)
def empty_log():
    request_log.clear()
    yield
    request_log.clear()


def test_a_v1_request_is_recorded_without_its_query_string(client, reset_settings):
    reset_settings.update(**key_required("secret-key", name="Yomitan"))
    client.get(
        "/v1/decks?api_key=secret-key",
        headers={"X-Api-Key": "secret-key", "Origin": "http://localhost"},
    )
    [e] = request_log.recent()
    assert (e["method"], e["path"], e["status"]) == ("GET", "/v1/decks", 200)
    assert (e["app"], e["origin"], e["local"], e["client"]) == (
        "Yomitan",
        "http://localhost",
        True,
        "app:Yomitan",
    )
    assert e["ms"] >= 0
    assert "secret-key" not in repr(e)


def test_keyed_requests_that_skip_the_key_check_are_still_listed_under_their_app(
    client, reset_settings
):
    reset_settings.update(**key_required("kk", name="Phone"), allowed_hosts=["pc.example.ts.net"])
    remote = {
        "X-Api-Key": "kk",
        "Host": "pc.example.ts.net",
        "Tailscale-User-Login": "me@example.com",
    }
    client.get("/v1/health", headers=remote)
    client.get("/v1/decks", headers={**remote, "Host": "other.example"})
    client.get(
        "/v1/health",
        headers={"Host": "pc.example.ts.net", "Tailscale-User-Login": "me@example.com"},
    )
    keyless, refused, health = request_log.recent()
    assert (health["path"], health["status"], health["client"]) == ("/v1/health", 200, "app:Phone")
    assert (refused["status"], refused["client"]) == (403, "app:Phone")
    assert keyless["client"] == "nokey:No key, other devices"


def test_requests_refused_before_auth_are_recorded(client):
    client.get("/v1/decks", headers={"Host": "evil.example:7777"})
    [e] = request_log.recent()
    assert e["status"] == 403 and e["client"] == "nokey:No key, other devices"


def test_ankiconnect_requests_record_the_action_and_its_error(client, reset_settings):
    reset_settings.update(**key_required("k"))
    client.post("/", json={"action": "deckNames", "version": 6, "key": "k"})
    client.post("/", json={"action": "deckNames", "version": 6})
    denied, ok = request_log.recent()
    assert (ok["action"], ok["app"], ok["error"]) == ("deckNames", "Test app", None)
    assert (denied["action"], denied["status"]) == ("deckNames", 200)
    assert denied["app"] == "No key, this computer" and "api key" in denied["error"]
    assert '"k"' not in repr(denied) and "'k'" not in repr(ok)


SITE = "https://site.example"
BLOCKED = {"X-Api-Key": "k", "Origin": SITE}


def role(*grants, **app):
    return {
        "apps": [{"name": "Tool", "key": "k", "role": "narrow", **app}],
        "roles": {"narrow": {"name": "Narrow", "grants": list(grants)}},
        "no_key_local_role": "none",
    }


@pytest.mark.parametrize(
    "config, method, path, headers, why, reason",
    [
        (role("read"), "GET", "/v1/decks", {}, "key", "It sent no key, and it needs one."),
        (
            role("read"),
            "GET",
            "/v1/decks",
            {"X-Api-Key": "old"},
            "key",
            "It sent a key that no app has.",
        ),
        (
            role("read"),
            "DELETE",
            "/v1/decks/1",
            {"X-Api-Key": "k"},
            "role",
            "Tool has the role Narrow, which can't change decks.",
        ),
        (
            role("read", enabled=False),
            "GET",
            "/v1/decks",
            {"X-Api-Key": "k"},
            "off",
            "Tool is turned off.",
        ),
        (role("read"), "GET", "/v1/decks", BLOCKED, "site", "This website isn't allowed."),
        (
            role("read"),
            "OPTIONS",
            "/v1/decks",
            {"Origin": SITE, "Access-Control-Request-Method": "GET"},
            "site",
            "This website isn't allowed.",
        ),
        (
            role("read", origin=SITE),
            "GET",
            "/v1/decks",
            {"Origin": SITE},
            "site_key",
            "This website has its own key, but didn't send it.",
        ),
        (
            role("read", origin=SITE, enabled=False),
            "GET",
            "/v1/decks",
            BLOCKED,
            "site_key",
            "Tool is turned off.",
        ),
        (
            role("read"),
            "GET",
            "/v1/decks",
            {"Host": "pc.example:7777"},
            "host",
            "It used the address pc.example:7777, which isn't allowed.",
        ),
    ],
)
def test_a_refused_v1_request_says_why(
    client, reset_settings, config, method, path, headers, why, reason
):
    reset_settings.update(**config)
    assert client.request(method, path, headers=headers).status_code in (401, 403)
    [e] = request_log.recent()
    assert (e["result"], e["refused"], e["reason"]) == ("refused", why, reason)
    assert request_log.clients()[0]["failed"] == 1


@pytest.mark.parametrize(
    "config, key, action, headers, result, reason",
    [
        (role("read"), None, "deckNames", {}, "refused", "It sent no key, and it needs one."),
        (
            role("read"),
            "k",
            "createDeck",
            {},
            "refused",
            "Tool has the role Narrow, which can't change decks.",
        ),
        (role("read", enabled=False), "k", "deckNames", {}, "refused", "Tool is turned off."),
        (
            role("read"),
            "k",
            "deckNames",
            {"Origin": SITE},
            "refused",
            "This website isn't allowed.",
        ),
        (role("read"), "k", "nope", {}, "error", "AnkiConnect has no action with this name."),
        (role("read"), "k", "deckNames", {}, "ok", None),
    ],
)
def test_an_ankiconnect_request_says_why(
    client, reset_settings, config, key, action, headers, result, reason
):
    reset_settings.update(**config)
    client.post("/", json={"action": action, "version": 6, "key": key}, headers=headers)
    [e] = request_log.recent()
    assert (e["result"], e["reason"]) == (result, reason)


@pytest.mark.parametrize("version", [4, 6])
def test_a_multi_shows_the_failures_inside_it(client, reset_settings, version):
    reset_settings.update(**role("read"))
    actions = [
        {"action": "deckNames", "key": "k"},
        {"action": "createDeck", "key": "k", "params": {"deck": "New"}},
        {"action": "nope", "key": "k"},
    ]
    client.post(
        "/",
        json={"action": "multi", "version": version, "key": "k", "params": {"actions": actions}},
    )
    client.post(
        "/",
        json={
            "action": "multi",
            "version": version,
            "key": "k",
            "params": {"actions": actions[:1]},
        },
    )
    fine, partly = request_log.recent()
    assert (fine["result"], fine["reason"]) == ("ok", None)
    assert partly["result"] == "refused"
    assert partly["reason"] == (
        "2 of 3 actions failed. createDeck: Tool has the role Narrow, which can't change decks."
    )


def test_denied_access_is_refused(client, reset_settings):
    reset_settings.update(ankiconnect_ignore_origins=[SITE])
    client.post("/", json={"action": "requestPermission", "version": 6}, headers={"Origin": SITE})
    client.post("/v1/permissions:request", headers={"Origin": SITE})
    for e in request_log.recent():
        assert (e["status"], e["result"]) == (200, "refused")
        assert e["reason"] == "It asked for access and wasn't allowed."


@pytest.mark.parametrize("uses, listed", [("http", "https"), ("https", "http")])
@pytest.mark.parametrize("path", ["/v1/decks", "/"])
def test_a_website_listed_with_the_other_scheme_says_so(client, reset_settings, uses, listed, path):
    reset_settings.update(cors_allowlist=[f"{listed}://site.example:8000"])
    headers = {"Origin": f"{uses}://site.example:8000"}
    body = {"action": "deckNames", "version": 6}
    assert client.request("POST", path, json=body, headers=headers).status_code == 403
    [e] = request_log.recent()
    assert e["reason"] == (
        f"This website uses {uses}://, but your list has {listed}://site.example:8000."
    )


def test_a_blocked_page_of_ankis_own_is_not_called_a_website(client, reset_settings, monkeypatch):
    page = "http://127.0.0.1:41234"
    monkeypatch.setattr(reset_settings, "anki_page_origin", page)
    assert client.get("/v1/decks", headers={"Origin": page}).status_code == 403
    [e] = request_log.recent()
    assert e["reason"] == "Anki's own pages aren't allowed."


def test_a_v1_error_keeps_its_message(client):
    client.get("/v1/nowhere")
    [e] = request_log.recent()
    assert (e["result"], e["reason"]) == ("error", "Not Found")


def test_every_permission_has_words_for_a_refusal():
    for permission in sorted(PERMISSIONS - {PUBLIC}) + ["addon:x/y"]:
        for enabled in (True, False):
            caller = Caller("Tool", "r", "Role, with a comma", frozenset(), "k", True, enabled)
            e = entry(1, app="Tool", status=403)
            request_log.set_caller(e, caller, "k")
            request_log.set_error(e, "importing is disabled; " + denied_message(caller, permission))
            assert e["refused"] == ("role" if enabled else "off")
            assert explain(e).startswith("Tool has the role Role" if enabled else "Tool is turned")


def test_browser_extensions_are_named_as_such():
    request_log.add(entry(1, origin="moz-extension://abc"))
    [c] = request_log.clients()
    assert (c["label"], c["kind"], c["id"]) == (
        "Browser extension",
        "extension",
        "origin:moz-extension://abc",
    )


def entry(t, app=None, origin=None, local=True, status=200, error=None, path="/v1/decks"):
    return {
        "time": t,
        "method": "GET",
        "path": path,
        "origin": origin,
        "local": local,
        "app": app,
        "action": None,
        "error": error,
        "status": status,
        "ms": 1.0,
    }


def test_requests_are_grouped_by_app_then_origin_then_source():
    request_log.add(entry(1, app="Yomitan", origin="chrome-extension://abc"))
    request_log.add(entry(2, app="No key, this computer", origin="https://site.example"))
    request_log.add(entry(3, origin="https://site.example", status=403))
    request_log.add(entry(4, app="No key, other devices", local=False))
    request_log.add(entry(5))
    got = {
        c["id"]: (c["label"], c["kind"], c["requests"], c["failed"]) for c in request_log.clients()
    }
    assert got == {
        "app:Yomitan": ("Yomitan", "app", 1, 0),
        "origin:https://site.example": ("https://site.example", "website", 2, 1),
        "nokey:No key, other devices": ("No key, other devices", "no_key", 1, 0),
        "nokey:No key, this computer": ("No key, this computer", "no_key", 1, 0),
    }
    assert [c["id"] for c in request_log.clients()][0] == "nokey:No key, this computer"


def test_a_busy_client_cannot_push_out_another():
    request_log.add(entry(0, origin="https://rare.example", status=403))
    for i in range(1, 500):
        request_log.add(entry(i, app="Yomitan"))
    [rare] = request_log.recent("origin:https://rare.example")
    assert rare["status"] == 403
    assert len(request_log.recent("app:Yomitan")) == request_log.PER_CLIENT
    yomitan = next(c for c in request_log.clients() if c["label"] == "Yomitan")
    assert yomitan["requests"] == 499


def test_keyless_clients_are_capped_but_apps_are_never_dropped():
    request_log.add(entry(0, app="Yomitan"))
    for i in range(1, request_log.MAX_KEYLESS + 10):
        request_log.add(entry(i, origin=f"https://spam{i}.example"))
    ids = [c["id"] for c in request_log.clients()]
    assert "app:Yomitan" in ids
    assert len(ids) == request_log.MAX_KEYLESS + 1
    assert "origin:https://spam1.example" not in ids


def test_filters_and_the_shown_cap():
    request_log.add(entry(1, app="A", path="/v1/notes"))
    request_log.add(entry(2, app="B", status=401))
    request_log.add(entry(3, app="B", error="valid api key must be provided"))
    assert [e["time"] for e in request_log.recent()] == [3, 2, 1]
    assert [e["time"] for e in request_log.recent(failed_only=True)] == [3, 2]
    assert [e["time"] for e in request_log.recent(text="API KEY")] == [3]
    assert [e["time"] for e in request_log.recent(text="notes")] == [1]
    assert request_log.recent("app:gone") == []
    for i in range(request_log.MAX_SHOWN + 20):
        request_log.add(entry(10 + i, origin=f"https://o{i % 40}.example"))
    assert len(request_log.recent()) == request_log.MAX_SHOWN
