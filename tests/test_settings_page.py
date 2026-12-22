import json
import socket
from types import SimpleNamespace

import pytest

from tsunagi.adapters import request_log
from tsunagi.adapters import settings_page as page
from tsunagi.adapters.config import DEFAULTS, _migrate
from tsunagi.adapters.settings import Settings
from tsunagi.shared.permissions import BUILTIN_ROLES, PERMISSIONS, PUBLIC


def fresh():
    return _migrate({})[0]


FSRS_HELPER = "759844606"


def draft_of(cfg):
    return page.page_draft(page.page_state(cfg, {}))


def test_catalog_labels_every_permission():
    catalog = page.permission_catalog()
    listed = {a["area"] for a in catalog} | {n["name"] for a in catalog for n in a["names"]}
    assert {p for p in PERMISSIONS if p != PUBLIC} <= listed
    assert all(n["label"] and n["description"] for a in catalog for n in a["names"])


@pytest.mark.parametrize(
    "grants, enabled, sentence",
    [
        (
            BUILTIN_ROLES["default"]["grants"],
            {},
            (
                "Can see, change and delete everything in your collection. Can open Anki's "
                "windows, sync, import and export decks, switch profile and close Anki."
            ),
        ),
        (
            BUILTIN_ROLES["read_only"]["grants"],
            {},
            "Can see your whole collection. Can't change or delete anything.",
        ),
        (
            BUILTIN_ROLES["everything"]["grants"],
            {"cards/wipe": "destructive"},
            (
                "Can see, change and delete everything in your collection. Can open Anki's "
                "windows, sync, import and export decks, switch profile and close Anki. Can read "
                "any file you can open and save over your files. Can overwrite FSRS memory. Can "
                "run add-on actions, including destructive ones."
            ),
        ),
        ([], {}, "Can't do anything."),
        (["events:changes"], {}, "Can't do anything."),
        (
            ["read", "write:notes", "write:media"],
            {},
            "Can see your whole collection. Can change and delete notes and media.",
        ),
        (
            ["read:cards", "read:decks", "read:reviews"],
            {},
            (
                "Can see cards with their text, decks and review history. "
                "Can't change or delete anything."
            ),
        ),
        (["write:reviews"], {}, "Can add to your review history."),
        (["write"], {}, "Can change and delete everything in your collection."),
        (
            ["read:tags", "local_files"],
            {},
            "Can see tags. Can read any file you can open. Can't change or delete anything.",
        ),
        (["addon:cards/tidy"], {"cards/tidy": "undoable"}, "Can run add-on actions."),
        (["addon:cards/tidy"], {}, "Can't do anything."),
    ],
)
def test_a_role_is_described_by_what_it_allows(grants, enabled, sentence):
    assert page.role_sentence(grants, enabled) == sentence


def test_untouched_draft_saves_the_same_config():
    cfg = fresh()
    new_cfg, restart, errors = page.config_from_page(cfg, draft_of(cfg))
    assert (new_cfg, restart, errors) == (cfg, False, [])


def test_apps_rows_and_roles_are_saved():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["apps"] = [{"name": " Yomitan ", "key": "k" * 32, "role": "read_only"}]
    draft["no_key_local_role"] = "none"
    draft["roles"].append({"id": "custom_1", "name": "Tagger", "grants": ["read", "write:tags"]})
    new_cfg, restart, errors = page.config_from_page(cfg, draft)
    assert errors == [] and restart is False
    assert new_cfg["apps"] == [{"name": "Yomitan", "key": "k" * 32, "role": "read_only"}]
    assert new_cfg["no_key_local_role"] == "none"
    assert new_cfg["roles"] == {"custom_1": {"name": "Tagger", "grants": ["read", "write:tags"]}}


def test_turning_an_app_off_is_saved_and_shown():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["apps"] = [
        {"name": "On", "key": "a" * 32, "role": "default", "enabled": True},
        {"name": "Off", "key": "b" * 32, "role": "read_only", "enabled": False},
    ]
    new_cfg, _, errors = page.config_from_page(cfg, draft)
    assert errors == []
    assert new_cfg["apps"] == [
        {"name": "On", "key": "a" * 32, "role": "default"},
        {"name": "Off", "key": "b" * 32, "role": "read_only", "enabled": False},
    ]
    assert [a["enabled"] for a in page.page_state(new_cfg, {})["apps"]] == [True, False]


def test_a_website_apps_origin_survives_saving():
    cfg = {
        **fresh(),
        "apps": [
            {
                "name": "site.test",
                "key": "s" * 32,
                "role": "read_only",
                "origin": "https://site.test",
            },
            {"name": "Yomitan", "key": "y" * 32, "role": "default"},
        ],
    }
    state = page.page_state(cfg, {})
    assert [a["origin"] for a in state["apps"]] == ["https://site.test", ""]
    new_cfg, _, errors = page.config_from_page(cfg, page.page_draft(state))
    assert errors == [] and new_cfg["apps"] == cfg["apps"]


def test_only_edited_built_ins_are_stored_and_reset_removes_them():
    cfg = fresh()
    draft = draft_of(cfg)
    default = next(g for g in draft["roles"] if g["id"] == "default")
    default["grants"] = [g for g in default["grants"] if g != "manage"]
    edited, _, _ = page.config_from_page(cfg, draft)
    assert edited["roles"]["default"]["grants"] == sorted(
        {"read", "write", "gui", "sync", "events:changes"}
    )
    state = page.page_state(edited, {})
    row = next(g for g in state["roles"] if g["id"] == "default")
    assert row["default"]["grants"] != row["grants"]
    reset, _, _ = page.config_from_page(edited, draft_of(cfg))
    assert reset["roles"] == {}


def test_add_on_grants_survive_an_unrelated_save():
    cfg = fresh()
    cfg["addon_enabled"] = {"fsrs_helper/easy_days": "undoable"}
    cfg["roles"] = {"phone": {"name": "Phone", "grants": ["addon:fsrs_helper/easy_days", "read"]}}
    new_cfg, _, errors = page.config_from_page(cfg, draft_of(cfg))
    assert errors == [] and new_cfg == cfg


def test_default_shows_its_approved_add_on_actions_and_keeps_them_when_edited():
    cfg = fresh()
    cfg["addon_enabled"] = {"fsrs_helper/easy_days": "undoable", "fsrs_helper/wipe": "destructive"}
    state = page.page_state(cfg, {})
    row = next(g for g in state["roles"] if g["id"] == "default")
    assert "addon:fsrs_helper/easy_days" in row["grants"]
    assert "addon:fsrs_helper/wipe" not in row["grants"]
    assert not any(g.startswith("addon:") for g in row["default"]["grants"])
    assert state["addon_enabled"] == cfg["addon_enabled"]
    draft = draft_of(cfg)
    default = next(g for g in draft["roles"] if g["id"] == "default")
    default["grants"] = [g for g in default["grants"] if g != "manage"]
    edited, _, _ = page.config_from_page(cfg, draft)
    assert "addon:fsrs_helper/easy_days" in edited["roles"]["default"]["grants"]


def test_approvals_are_saved_and_default_stays_unedited():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["addon_enabled"] = {"fsrs_helper/easy_days": "undoable"}
    default = next(g for g in draft["roles"] if g["id"] == "default")
    default["grants"].append("addon:fsrs_helper/easy_days")
    new_cfg, _, errors = page.config_from_page(cfg, draft)
    assert errors == []
    assert new_cfg["addon_enabled"] == {"fsrs_helper/easy_days": "undoable"}
    assert new_cfg["roles"] == {}


@pytest.mark.parametrize("approvals", [{"fsrs_helper/easy_days": "read"}, {"no slash": "undoable"}])
def test_invalid_approvals_are_refused(approvals):
    cfg = fresh()
    draft = draft_of(cfg)
    draft["addon_enabled"] = approvals
    _, _, errors = page.config_from_page(cfg, draft)
    assert any("Add-on setting" in e for e in errors)


def test_the_page_lists_providers_and_their_actions():
    providers = {p["id"]: p for p in page.providers_for_page({FSRS_HELPER})}
    fsrs = providers["fsrs_helper"]
    assert fsrs["unsupported"]
    assert {a["key"]: a["impact"] for a in fsrs["actions"]}["fsrs_helper/easy_dates"] == "read"


def test_the_page_hides_a_bundled_provider_whose_addon_is_not_installed():
    assert "fsrs_helper" not in {p["id"] for p in page.providers_for_page(set())}


def with_websites(text, cfg=None, **changes):
    cfg = cfg or fresh()
    draft = draft_of(cfg)
    draft["values"]["cors_allowlist"] = text
    return page.config_from_page(cfg, {**draft, **changes})


@pytest.mark.parametrize(
    "typed, stored",
    [
        ("https://app.asbplayer.dev/", "https://app.asbplayer.dev"),
        ("HTTPS://App.Asbplayer.dev:443", "https://app.asbplayer.dev"),
        ("http://pc_1.lan:80/", "http://pc_1.lan"),
        ("http://192.168.1.5:3000", "http://192.168.1.5:3000"),
        ("http://[::1]:8080", "http://[::1]:8080"),
        ("app.asbplayer.dev", "https://app.asbplayer.dev"),
        ("App.asbplayer.dev:8443/player?x=1", "https://app.asbplayer.dev:8443"),
        ("https://a.example/app/", "https://a.example"),
        ("localhost:3000", "http://localhost:3000"),
        ("192.168.1.5:8080", "http://192.168.1.5:8080"),
        ("pc.local", "http://pc.local"),
        ("[::1]:3000", "http://[::1]:3000"),
        ("chrome-extension://likgccmbimhjbgkjambclfkhldnlhbnn/", None),
        ("safari-web-extension://4F2A-B1", "safari-web-extension://4F2A-B1"),
        ("app://obsidian.md", "app://obsidian.md"),
        ("file://", "file://"),
        ("null", "null"),
    ],
)
def test_a_website_is_stored_as_the_browser_sends_it(typed, stored):
    new_cfg, _, errors = with_websites("http://localhost\n" + typed)
    assert errors == []
    assert new_cfg["cors_allowlist"] == ["http://localhost", stored or typed.rstrip("/")]


@pytest.mark.parametrize(
    "typed",
    [
        "https://*.example.com",
        "https://",
        "https://a.example, https://b.example",
        "a.example b.example",
        "my site",
    ],
)
def test_a_line_that_is_no_website_is_refused(typed):
    _, _, errors = with_websites(typed)
    [error] = errors
    assert "is not a website address" in error and (error.page, error.field) == (
        "web",
        "cors_allowlist",
    )


def test_a_website_saved_before_the_check_does_not_block_other_changes():
    cfg = {**fresh(), "cors_allowlist": ["old.example"]}
    draft = draft_of(cfg)
    draft["values"]["log_level"] = "info"
    new_cfg, _, errors = page.config_from_page(cfg, draft)
    assert errors == [] and new_cfg["cors_allowlist"] == ["old.example"]


def test_allowing_every_website_needs_confirming_once():
    _, _, errors = with_websites("*")
    assert [(e.page, e.field) for e in errors] == [("web", "confirmAnySite")]
    new_cfg, _, errors = with_websites("*", confirm_any_site=True)
    assert errors == [] and new_cfg["cors_allowlist"] == ["*"]
    assert with_websites("*\nhttps://a.example", new_cfg)[2] == []


def test_blocked_websites_and_programs_can_be_removed():
    cfg = {
        **fresh(),
        "ankiconnect_ignore_origins": ["https://a.example", ["odd"], "https://a.example", "same"],
        "ignored_programs": ["same"],
    }
    draft = draft_of(cfg)
    assert [(b["kind"], b["name"]) for b in draft["blocked"]] == [
        ("website", "https://a.example"),
        ("website", "same"),
        ("program", "same"),
    ]
    assert (
        page.config_from_page(cfg, draft)[0]["ankiconnect_ignore_origins"]
        == (cfg["ankiconnect_ignore_origins"])
    )
    draft["blocked"][0]["blocked"] = draft["blocked"][2]["blocked"] = False
    meanwhile = {**cfg, "ignored_programs": ["same", "blocked while the page was open"]}
    new_cfg, _, errors = page.config_from_page(meanwhile, draft)
    assert errors == []
    assert new_cfg["ankiconnect_ignore_origins"] == [["odd"], "same"]
    assert new_cfg["ignored_programs"] == ["blocked while the page was open"]


@pytest.mark.parametrize(
    "change, message",
    [
        (
            lambda d: d["apps"].append({"name": "", "key": "x" * 20, "role": "default"}),
            "needs a name",
        ),
        (
            lambda d: d["apps"].extend(
                [
                    {"name": "A", "key": "x" * 20, "role": "default"},
                    {"name": "A", "key": "y" * 20, "role": "default"},
                ]
            ),
            "same name",
        ),
        (
            lambda d: d["apps"].extend(
                [
                    {"name": "A", "key": "x" * 20, "role": "default"},
                    {"name": "B", "key": "x" * 20, "role": "default"},
                ]
            ),
            "same key",
        ),
        (lambda d: d["apps"].append({"name": "A", "key": "", "role": "default"}), "needs a key"),
        (
            lambda d: d["apps"].append({"name": "A", "key": "x" * 20, "role": "gone"}),
            "does not exist",
        ),
        (lambda d: d["roles"].pop(), "cannot be deleted"),
        (lambda d: d["roles"].append({"id": "Bad Id", "name": "X", "grants": []}), "may only use"),
        (
            lambda d: d["roles"].append({"id": "x", "name": "X", "grants": ["root"]}),
            "unknown permission",
        ),
        (lambda d: d.update(no_key_remote_role="default"), "Confirm that other devices"),
    ],
)
def test_invalid_drafts_are_refused(change, message):
    cfg = fresh()
    draft = draft_of(cfg)
    change(draft)
    new_cfg, _, errors = page.config_from_page(cfg, draft)
    assert new_cfg is cfg
    assert any(message in e for e in errors), errors


def test_roles_need_different_names():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["roles"] += [
        {"id": "custom_1", "name": " Read-only ", "grants": ["read"]},
        {"id": "custom_2", "name": " ", "grants": ["read"]},
    ]
    _, _, errors = page.config_from_page(cfg, draft)
    assert [(str(e), e.page, e.field) for e in errors] == [
        ("Two roles have the same name, 'Read-only'; rename one.", "roles", "role-name-custom_1"),
        ("Every role needs a name.", "roles", "role-name-custom_2"),
    ]


def test_app_errors_name_the_app_and_point_at_its_field():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["apps"] = [
        {"name": "A", "key": "x" * 20, "role": "default"},
        {"name": " ", "key": "y" * 20, "role": "default"},
        {"name": "A", "key": "", "role": "default"},
        {"name": "B", "key": "x" * 20, "role": "default"},
    ]
    _, _, errors = page.config_from_page(cfg, draft)
    assert [(str(e), e.page, e.field) for e in errors] == [
        ("An app needs a name.", "apps", "app-name-1"),
        ("Two apps have the same name, 'A'; rename one.", "apps", "app-name-2"),
        ("'A' needs a key; use Replace.", "apps", "app-key-2"),
        ("'A' and 'B' have the same key; use Replace on one.", "apps", "app-key-3"),
    ]


def test_opening_other_devices_needs_confirmation_once():
    cfg = fresh()
    draft = {**draft_of(cfg), "no_key_remote_role": "read_only", "confirm_remote": True}
    new_cfg, _, errors = page.config_from_page(cfg, draft)
    assert errors == [] and new_cfg["no_key_remote_role"] == "read_only"
    assert page.config_from_page(new_cfg, draft_of(new_cfg))[2] == []


def test_server_fields_still_flag_a_restart():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["values"]["prefer_port"] = 8888
    assert page.config_from_page(cfg, draft)[1] is True


class FakeManager:
    def __init__(self, cfg, ankiconnect=None):
        self.cfg, self.ac = cfg, ankiconnect

    def getConfig(self, name):
        return self.ac if name == "2055492159" else self.cfg

    def allAddons(self):
        return ["2055492159"] if self.ac is not None else []

    def addon_meta(self, _name):
        return SimpleNamespace(enabled=False)


def bridge(cfg=None, ankiconnect=None):
    events = []
    mw = SimpleNamespace(addonManager=FakeManager(cfg or fresh(), ankiconnect))
    b = page.SettingsBridge(
        mw,
        restart=lambda enabled: events.append(("restart", enabled)),
        close=lambda: events.append("close"),
        copy=lambda text: events.append(("copy", text)),
    )
    return b, events


def cmd(b, op, arg=None):
    return b.handle("tsunagi:" + json.dumps({"op": op, "arg": arg}))


def test_bridge_ignores_other_messages_and_reports_errors():
    b, _ = bridge()
    assert b.handle("domDone") is None
    assert "error" in cmd(b, "no_such_op")


def test_bridge_state_new_key_copy_and_close():
    b, events = bridge()
    state = cmd(b, "state")
    assert state["no_key_rows"][0]["role"] == "default"
    assert len(cmd(b, "new_key")) == 32
    cmd(b, "copy", "abc")
    cmd(b, "dirty", True)
    assert b.dirty is True
    cmd(b, "close")
    assert events == [("copy", "abc"), "close"] and b.dirty is False


def test_bridge_reports_whether_the_server_runs(monkeypatch):
    b, _ = bridge()
    monkeypatch.setattr("tsunagi.app.server_url", lambda: "http://127.0.0.1:7777")
    monkeypatch.setattr("tsunagi.adapters.config.network_address", lambda: "192.168.1.20")
    request_log.clear()
    assert cmd(b, "server_status") == {
        "running": True,
        "url": "http://127.0.0.1:7777",
        "problem": None,
        "last": None,
        "network_address": "192.168.1.20",
    }
    monkeypatch.setattr("tsunagi.app.server_url", lambda: None)
    problem = {"message": "Tools can't connect: port 7777 is already in use.", "advice": "…"}
    monkeypatch.setattr("tsunagi.app.start_problem", lambda: problem)
    assert cmd(b, "server_status") == {
        "running": False,
        "url": None,
        "problem": problem,
        "last": None,
        "network_address": "192.168.1.20",
    }


def test_try_again_starts_the_server_and_answers_its_status(monkeypatch):
    b, _ = bridge()
    started = []
    monkeypatch.setattr(
        "tsunagi.app.start_server", lambda mw, announce_failure: started.append(announce_failure)
    )
    monkeypatch.setattr(
        "tsunagi.app.server_url", lambda: "http://127.0.0.1:7777" if started else None
    )
    assert cmd(b, "try_again")["running"] is True
    assert started == [False]


def test_server_status_names_who_connected_last():
    b, _ = bridge()
    request_log.clear()
    try:
        request_log.add({"time": 1.0, "app": "Yomitan", "local": True, "status": 200})
        request_log.add({"time": 2.0, "origin": "https://a.example", "local": True, "status": 403})
        assert cmd(b, "server_status")["last"] == {
            "label": "https://a.example",
            "kind": "website",
            "local": True,
            "time": 2.0,
            "refused": True,
        }
        request_log.add({"time": 3.0, "app": "Yomitan", "local": True, "status": 200})
        last = cmd(b, "server_status")["last"]
        assert (last["label"], last["refused"]) == ("Yomitan", False)
    finally:
        request_log.clear()


def test_bridge_save_applies_and_stays_open(monkeypatch):
    saved = []
    b, events = bridge()

    def save_settings(mw, cfg, disable_ankiconnect=False):
        saved.append((cfg, disable_ankiconnect))
        mw.addonManager.cfg = cfg

    monkeypatch.setattr("tsunagi.adapters.settings_dialog.save_settings", save_settings)
    draft = draft_of(fresh())
    draft["apps"] = [{"name": "Phone", "key": "p" * 32, "role": "read_only"}]
    res = cmd(b, "save", draft)
    assert res["ok"] and res["cfg"]["apps"][0]["name"] == "Phone"
    assert saved[0][0]["apps"][0]["name"] == "Phone" and saved[0][1] is False
    assert events == []


def test_bridge_state_carries_what_the_page_edits_as_cfg():
    b, _ = bridge()
    state = cmd(b, "state")
    assert state["cfg"] == page.page_draft(state) == draft_of(fresh())


def test_bridge_save_failure_is_an_error_kiso_can_show(monkeypatch):
    def fail(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr("tsunagi.adapters.settings_dialog.save_settings", fail)
    b, _ = bridge()
    assert cmd(b, "save", draft_of(fresh()))["errors"] == [
        {"message": "Could not save settings: disk full", "page": None, "field": None}
    ]


def test_bridge_save_restarts_the_server_for_server_keys(monkeypatch):
    monkeypatch.setattr("tsunagi.adapters.settings_dialog.save_settings", lambda *a, **k: None)
    b, events = bridge()
    draft = draft_of(fresh())
    draft["values"]["log_level"] = "debug"
    assert cmd(b, "save", draft)["ok"]
    assert events == [("restart", True)]


def test_bridge_save_errors_keep_the_page_open(monkeypatch):
    monkeypatch.setattr(
        "tsunagi.adapters.settings_dialog.save_settings",
        lambda *a, **k: pytest.fail("must not save"),
    )
    b, events = bridge()
    draft = {**draft_of(fresh()), "no_key_remote_role": "everything"}
    errors = cmd(b, "save", draft)["errors"]
    assert {
        "message": "Confirm that other devices may connect without a key.",
        "page": "apps",
        "field": "confirmRemote",
    } in errors
    assert events == []


@pytest.mark.parametrize(
    "host, role, asks",
    [
        ("0.0.0.0", "read_only", True),
        ("192.168.1.5", "read_only", True),
        ("0.0.0.0", "none", False),
        ("localhost", "read_only", False),
    ],
)
def test_letting_other_devices_in_asks_about_the_role_they_have_without_a_key(host, role, asks):
    cfg = {**fresh(), "no_key_remote_role": role}
    draft = draft_of(cfg)
    draft["values"]["host"] = host
    _, _, errors = page.config_from_page(cfg, draft)
    assert [(e.page, e.field) for e in errors] == ([("server", "confirmRemote")] if asks else [])
    new_cfg, _, errors = page.config_from_page(cfg, {**draft, "confirm_remote": True})
    assert errors == [] and new_cfg["host"] == host
    draft = draft_of(new_cfg)
    draft["values"]["log_level"] = "info"
    assert page.config_from_page(new_cfg, draft)[2] == []


@pytest.mark.parametrize(
    "found, address", [("192.168.1.20", "192.168.1.20"), ("127.0.0.1", None), (OSError(), None)]
)
def test_the_status_has_this_computers_network_address(monkeypatch, found, address):
    class Probe(socket.socket):
        def connect(self, _address):
            if isinstance(found, OSError):
                raise found

        def getsockname(self):
            return (found, 1)

    monkeypatch.setattr(socket, "socket", Probe)
    assert cmd(bridge()[0], "server_status")["network_address"] == address


def test_bridge_previews_the_ankiconnect_takeover():
    ac = {"apiKey": "from-ac", "webBindPort": 8765, "webCorsOriginList": ["http://new"]}
    b, _ = bridge(ankiconnect=ac)
    assert cmd(b, "takeover_preview") == {
        "port_from": 7777,
        "port": 8765,
        "key": "new",
        "new_origins": ["http://new"],
        "enabled": False,
        "network_host": None,
    }
    assert cmd(bridge(ankiconnect={"webBindPort": 8765})[0], "takeover_preview")["key"] == "none"
    assert "error" in cmd(bridge()[0], "takeover_preview")


def test_bridge_takeover_hands_over_the_saved_config(monkeypatch):
    handovers = []
    monkeypatch.setattr(
        "tsunagi.adapters.settings_dialog.save_settings",
        lambda mw, cfg, **kw: handovers.append((cfg, kw)),
    )
    ac = {"apiKey": "from-ac", "webBindPort": 8765, "webCorsOriginList": ["http://new"]}
    b, events = bridge(ankiconnect=ac)
    res = cmd(b, "takeover")
    [(cfg, kw)] = handovers
    assert kw == {"disable_ankiconnect": True} and cfg["port"] == cfg["prefer_port"] == 8765
    assert {"name": "AnkiConnect key", "key": "from-ac", "role": "default"} in cfg["apps"]
    assert res["ok"] and res["state"]["values"] and events == [("restart", True)]


@pytest.mark.parametrize(
    ("address", "own_host", "offered"),
    [
        ("0.0.0.0", "127.0.0.1", "0.0.0.0"),
        ("", "127.0.0.1", "0.0.0.0"),
        ("192.168.1.5", "127.0.0.1", "192.168.1.5"),
        ("127.0.0.1", "127.0.0.1", None),
        ("localhost", "127.0.0.1", None),
        (None, "127.0.0.1", None),
        ("0.0.0.0", "0.0.0.0", None),
    ],
)
def test_takeover_asks_about_other_devices_only_when_they_would_lose_access(
    address, own_host, offered
):
    b, _ = bridge(ankiconnect={"webBindAddress": address}, cfg={**fresh(), "host": own_host})
    assert cmd(b, "takeover_preview")["network_host"] == offered


@pytest.mark.parametrize("ac_key", [None, "from-ac"])
@pytest.mark.parametrize("allow", [False, True])
def test_takeover_applies_the_choice_about_other_devices(monkeypatch, ac_key, allow):
    saved = []
    monkeypatch.setattr(
        "tsunagi.adapters.settings_dialog.save_settings", lambda mw, cfg, **kw: saved.append(cfg)
    )
    b, _ = bridge(ankiconnect={"webBindAddress": "", "apiKey": ac_key})
    new_key = cmd(b, "takeover", allow)["new_key"]
    [cfg] = saved
    assert cfg["host"] == ("0.0.0.0" if allow else "127.0.0.1")
    assert bool(new_key) is (allow and ac_key is None)
    assert cfg["no_key_remote_role"] == "none"

    caller = Settings(cfg).resolve_caller
    assert not caller(None, local=False).grants
    if allow:
        assert "write" in caller(ac_key or new_key, local=False).grants


def test_taking_over_again_replaces_the_key_for_other_devices(monkeypatch):
    saved = []
    monkeypatch.setattr(
        "tsunagi.adapters.settings_dialog.save_settings", lambda mw, cfg, **kw: saved.append(cfg)
    )
    old = {"name": "Other devices key", "key": "old", "role": "default"}
    b, _ = bridge(ankiconnect={"webBindAddress": "0.0.0.0"}, cfg={**fresh(), "apps": [old]})
    new_key = cmd(b, "takeover", True)["new_key"]
    assert saved[0]["apps"] == [{**old, "key": new_key}]


def test_takeover_without_the_needed_choice_changes_nothing(monkeypatch):
    monkeypatch.setattr(
        "tsunagi.adapters.settings_dialog.save_settings", lambda *a, **k: pytest.fail("saved")
    )
    b, events = bridge(ankiconnect={"webBindAddress": "0.0.0.0"})
    assert "Choose who" in cmd(b, "takeover")["error"]
    assert events == []


def test_bridge_takeover_failure_is_reported(monkeypatch):
    def fail(*a, **k):
        raise ValueError("Port 8765 is still in use.")

    monkeypatch.setattr("tsunagi.adapters.settings_dialog.save_settings", fail)
    b, events = bridge(ankiconnect={"webBindPort": 8765})
    assert "Port 8765 is still in use." in cmd(b, "takeover")["error"]
    assert events == []


def test_state_offers_the_takeover_once():
    mw = SimpleNamespace(addonManager=FakeManager(fresh()))
    b = page.SettingsBridge(mw, restart=print, close=print, copy=print, offer_takeover=True)
    assert cmd(b, "state")["offer_takeover"] is True
    assert cmd(b, "state")["offer_takeover"] is False


def test_state_carries_defaults_and_restoring_keeps_import_history():
    cfg = {
        **fresh(),
        "apps": [{"name": "A", "key": "a" * 20, "role": "default"}],
        "ankiconnect_imported_at": "2026-09-01T12:00:00+00:00",
    }
    b, _ = bridge(cfg)
    state = cmd(b, "state")
    assert state["apps"] and state["defaults"]["apps"] == []
    restored, _, errors = page.config_from_page(cfg, draft_of(fresh()))
    assert errors == [] and restored["apps"] == []
    assert restored["ankiconnect_imported_at"] == cfg["ankiconnect_imported_at"]


def test_page_assets_are_inlined():
    html = page._page_html()
    assert "/*STYLE*/" not in html and "/*SCRIPT*/" not in html
    assert "pycmd(" in html and "--t-canvas" in html
    assert DEFAULTS["gates"]


def test_server_field_errors_point_at_their_field():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["values"]["host"] = " "
    draft["values"]["op_timeout_seconds"] = 0
    _, _, errors = page.config_from_page(cfg, draft)
    assert [(e.page, e.field) for e in errors] == [
        ("server", "host"),
        ("server", "op_timeout_seconds"),
    ]


def test_other_host_names_must_be_bare_host_names():
    cfg = fresh()
    draft = draft_of(cfg)
    draft["values"]["allowed_hosts"] = "pc.tailnet.ts.net\nhttps://pc.tailnet.ts.net:443"
    _, _, errors = page.config_from_page(cfg, draft)
    assert [(e.page, e.field) for e in errors] == [("server", "allowed_hosts")]
    draft["values"]["allowed_hosts"] = "pc.tailnet.ts.net\n\n pc.tailnet.ts.net "
    new_cfg, _, errors = page.config_from_page(cfg, draft)
    assert errors == [] and new_cfg["allowed_hosts"] == ["pc.tailnet.ts.net"]


def test_bridge_reads_and_clears_the_request_log():
    from tsunagi.adapters import request_log

    request_log.clear()
    request_log.add({"time": 1, "path": "/v1/decks", "app": "Yomitan", "status": 200})
    request_log.add({"time": 2, "path": "/v1/notes", "app": "Yomitan", "status": 403})
    b, _ = bridge()
    res = cmd(b, "requests", {"client": "app:Yomitan", "failed": True, "text": ""})
    assert [e["path"] for e in res["entries"]] == ["/v1/notes"]
    assert [(c["label"], c["requests"], c["failed"]) for c in res["clients"]] == [("Yomitan", 2, 1)]
    assert len(cmd(b, "requests")["entries"]) == 2
    assert cmd(b, "clear_requests") is True and request_log.clients() == []


def test_saved_approvals_with_an_old_impact_show_disabled_and_do_not_block_save():
    cfg = {
        **fresh(),
        "addon_enabled": {"fsrs_helper/easy_days": "normal", "fsrs_helper/reschedule": "undoable"},
    }
    assert page.page_state(cfg, {})["addon_enabled"] == {"fsrs_helper/reschedule": "undoable"}
    new_cfg, _, errors = page.config_from_page(cfg, draft_of(cfg))
    assert errors == [] and new_cfg["addon_enabled"] == {"fsrs_helper/reschedule": "undoable"}
