"""Drive the real settings page (AnkiWebView + pycmd bridge) in a disposable Anki profile.

Covers load, apps and no-key roles, the other-devices confirmation (Save going
to the field that needs it), a page's own revert and restore, role edit and
reset, add-on enabling and role grants, Save and Cancel keeping the window open,
the unsaved-changes prompt on X/Esc, and taking over from AnkiConnect (the
Connection page's link, and the first-start window). --screenshots DIR also saves images
(check_settings_dialog-<name>.png), in light and dark themes.
"""

import socket
import sys
import time
import traceback
from types import SimpleNamespace
from unittest.mock import patch

from qt_smoke import aqt, run, tsunagi, until

HELPERS = """
window.$ = (s) => document.querySelector(s);
// Events bubble, as real typing and selecting do.
window.setv = (s, v, ev) => { const e = $(s); e.value = v; e.dispatchEvent(new Event(ev || 'input', { bubbles: true })); };
window.go = (id) => $('[data-page=' + id + ']').click();
"""


class ProbeServer:
    """A disposable listener with the shutdown interface used by AnkiConnect."""

    def __init__(self):
        self.port = 0
        self.sock = None
        self.listen()

    def listen(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", self.port))
        self.port = self.sock.getsockname()[1]
        self.sock.listen()

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None


def js(app, dlg, code):
    out = []
    dlg.kiso_web.page().runJavaScript(HELPERS + code, out.append)
    until(app, lambda: out)
    return out[0]


def open_page(app, **kw):
    dlg = tsunagi("adapters.settings_page").make_dialog(aqt.mw, **kw)
    dlg.show()
    until(app, lambda: js(app, dlg, "window.kisoReady === true"))
    return dlg


def shoot(app, dlg, path, name):
    deadline = time.monotonic() + 0.4
    while time.monotonic() < deadline:
        app.processEvents()
    dlg.grab().save(str(path.with_name(f"{path.stem}-{name}.png")))


def close(app, dlg):
    if js(app, dlg, "!$('#cancel').disabled"):
        js(app, dlg, "$('#cancel').click()")
        assert dlg.isVisible() and js(app, dlg, "$('#cancel').disabled && $('#save').disabled")
    dlg.reject()
    until(app, lambda: not dlg.isVisible())


def save(app, dlg):
    js(app, dlg, "$('#save').click()")
    until(app, lambda: js(app, dlg, "$('#status').textContent === 'Saved'"))
    assert dlg.isVisible() and js(app, dlg, "$('#save').disabled && $('#cancel').disabled")
    close(app, dlg)


def check(app, screenshot):
    addon_actions = tsunagi("adapters.addon_actions")
    request_log = tsunagi("adapters.request_log")
    settings_dialog = tsunagi("adapters.settings_dialog")
    ADDON_PACKAGE, _migrate = (
        tsunagi("adapters.config").ADDON_PACKAGE,
        tsunagi("adapters.config")._migrate,
    )
    ANKICONNECT_ID = tsunagi("adapters.dialogs").ANKICONNECT_ID
    apply_config = tsunagi("adapters.settings").apply_config
    store = {"cfg": _migrate({})[0]}
    manager = aqt.mw.addonManager
    real_get = manager.getConfig
    restarts = []
    with (
        patch.object(
            manager,
            "getConfig",
            lambda name: store["cfg"] if name == ADDON_PACKAGE else real_get(name),
        ),
        patch.object(
            manager,
            "writeConfig",
            lambda name, cfg: store.update(cfg=dict(cfg)) if name == ADDON_PACKAGE else None,
        ),
        patch.object(
            settings_dialog, "_restart_server", lambda mw, enabled: restarts.append(enabled)
        ),
    ):
        dlg = open_page(app)
        assert js(app, dlg, "$('#version').textContent").startswith("Tsunagi ")
        assert js(app, dlg, "$('#restoreAll') === null")
        assert js(app, dlg, "$('#save').disabled && $('#cancel').disabled")
        until(
            app,
            lambda: js(app, dlg, "$('#server').textContent") == "Server running on 127.0.0.1:7777",
        )
        request_log.clear()
        now = time.time()
        request_log.add(
            {
                "time": now - 5,
                "method": "GET",
                "path": "/v1/decks",
                "origin": None,
                "local": True,
                "app": "Yomitan",
                "action": None,
                "error": None,
                "status": 200,
                "ms": 12.3,
            }
        )
        request_log.add(
            {
                "time": now,
                "method": "POST",
                "path": "/",
                "origin": "https://spam.example",
                "local": True,
                "app": "No key, this computer",
                "action": "requestPermission",
                "error": None,
                "status": 403,
                "ms": 0.4,
            }
        )
        for page in ("server", "apps", "web", "addons", "roles", "requests"):
            js(app, dlg, f"go('{page}')")
            assert js(app, dlg, "$('main h1') !== null")
            if page == "requests":
                until(
                    app,
                    lambda: js(app, dlg, "document.querySelectorAll('tr.request').length === 2"),
                )
            if screenshot:
                shoot(app, dlg, screenshot, page)
        print("PASS: page loads and renders every page", flush=True)

        assert js(app, dlg, "document.querySelectorAll('tr.client').length === 2")
        assert "requestPermission" in js(app, dlg, "$('tr.request .what').textContent")
        assert js(app, dlg, "$('tr.request').classList.contains('failed')")
        assert js(app, dlg, "$('#save').disabled && $('[data-page=requests] .dot') === null")
        js(app, dlg, "$('tr.client[data-client=\"app:Yomitan\"] button.link').click()")
        until(app, lambda: js(app, dlg, "document.querySelectorAll('tr.request').length === 1"))
        assert js(app, dlg, "$('#requestClient').value") == "app:Yomitan"
        js(
            app,
            dlg,
            "$('#requestClient').value = ''; $('#requestClient').dispatchEvent(new Event('change'))",
        )
        js(app, dlg, "$('#requestFailed').click()")
        until(
            app,
            lambda: js(
                app,
                dlg,
                "document.querySelectorAll('tr.request').length === 1 "
                "&& $('tr.request .what').textContent.includes('requestPermission')",
            ),
        )
        js(
            app,
            dlg,
            "$('#requestFailed').click(); $('#requestText').focus(); setv('#requestText', 'decks')",
        )
        until(
            app,
            lambda: js(
                app,
                dlg,
                "document.querySelectorAll('tr.request').length === 1 "
                "&& $('tr.request .what').textContent === 'GET /v1/decks'",
            ),
        )
        js(app, dlg, "refreshRequests()")
        until(app, lambda: js(app, dlg, "document.activeElement.id") == "requestText")
        js(app, dlg, "setv('#requestText', 'nothing like this')")
        until(app, lambda: "match these filters" in js(app, dlg, "$('#requestsBody').textContent"))
        js(app, dlg, "setv('#requestText', '')")
        if screenshot:
            shoot(app, dlg, screenshot, "requests-filtered")
        js(app, dlg, "$('#clearRequests').click()")
        until(
            app,
            lambda: (
                "Nothing has connected since Anki started. Check that the tool uses "
                "http://127.0.0.1:7777." in js(app, dlg, "$('#requestsBody').textContent")
            ),
        )
        assert request_log.clients() == []
        print("PASS: recent requests per client, filters and clear", flush=True)

        yomitan = {"app": "Yomitan", "role": "default", "role_name": "Default"}
        extension = "chrome-extension://likgccmbimhjbgkjambclfkhldnlhbnn"
        refusals = [
            ({}, {"refused": "host", "host": "pc.example"}, "Open Connection", "allowed_hosts"),
            ({"origin": "https://a.example"}, {"refused": "site"}, "Open Websites", "web"),
            (
                {"origin": "http://b.example"},
                {"refused": "site_scheme", "uses": "http", "listed": "https://b.example"},
                "Open Websites",
                "web",
            ),
            ({"origin": extension}, {"refused": "key"}, "Open Apps & keys", "apps"),
            (yomitan, {"refused": "off", "app_off": True}, "Open app", "apps"),
            (yomitan, {"refused": "role", "permission": "write:notes"}, "Open role", "roles"),
        ]
        for i, (who, why, _, _) in enumerate(refusals):
            request_log.add(
                {
                    "time": now + i,
                    "method": "POST",
                    "path": "/v1/notes",
                    "local": True,
                    "status": 403,
                    "ms": 0.4,
                    **who,
                    **why,
                }
            )
        js(
            app,
            dlg,
            "for (const cfg of [saved, draft]) "
            "cfg.apps = [{ name: 'Yomitan', key: 'k', role: 'default', enabled: true }]; "
            "refreshRequests()",
        )
        until(app, lambda: js(app, dlg, "document.querySelectorAll('.request-more').length === 6"))
        text = js(app, dlg, "$('#requestsBody').textContent")
        assert "Yomitan has the role Default, which can't change notes." in text, text
        assert "Browser extension" in text and "Refused" in text and extension not in text, text
        js(app, dlg, "window.kept = $('.request-more button'); refreshRequests()")
        time.sleep(0.2)
        app.processEvents()
        assert js(app, dlg, "window.kept.isConnected"), (
            "a refresh replaced a link that was the same"
        )
        if screenshot:
            shoot(app, dlg, screenshot, "requests-refused")
        for i, (_, _, label, lands) in enumerate(reversed(refusals)):
            button = f"document.querySelectorAll('.request-more button')[{i}]"
            assert js(app, dlg, button + ".textContent").startswith(label), label
            js(app, dlg, button + ".click()")
            if lands == "allowed_hosts":
                assert js(app, dlg, "document.activeElement.id") == lands
            else:
                assert js(app, dlg, "page") == lands
            js(app, dlg, "go('requests')")
            until(
                app, lambda: js(app, dlg, "document.querySelectorAll('.request-more').length === 6")
            )
        assert js(app, dlg, "$('#save').disabled")
        js(app, dlg, "saved.apps = []; draft.apps = []; openRows.clear()")
        request_log.clear()
        print("PASS: a refused request says why and links to its setting", flush=True)

        js(app, dlg, "go('server'); $('.disclosure').open = true; $('#host').focus()")
        js(app, dlg, "setv('#host', '127.0.0.2')")
        assert js(
            app,
            dlg,
            "!$('#save').disabled && !$('#cancel').disabled && $('[data-page=server] .dot') !== null",
        )
        assert js(app, dlg, "document.activeElement.id") == "host"
        js(app, dlg, "setv('#host', '127.0.0.1')")
        assert js(app, dlg, "$('#save').disabled && $('[data-page=server] .dot') === null")
        js(app, dlg, "$('#enabled').click()")
        assert js(app, dlg, "!$('#save').disabled")
        js(app, dlg, "$('#enabled').click()")
        assert js(app, dlg, "$('#save').disabled")
        print("PASS: typing or ticking enables Save at once", flush=True)

        assert js(app, dlg, "$('#address').textContent") == "http://127.0.0.1:7777"
        js(app, dlg, "$('#port').focus(); setv('#port', '8765')")
        text = js(app, dlg, "$('#connect').textContent")
        assert "http://127.0.0.1:8765" in text and "Works once you save." in text, text
        assert "need no change" in text and js(app, dlg, "document.activeElement.id") == "port"
        js(app, dlg, "setv('#port', '7777'); setv('#host', '0.0.0.0')")
        text = js(app, dlg, "$('#connect').textContent")
        assert "http://127.0.0.1:7777" in text and "Other devices need one." in text, text
        assert js(app, dlg, "$('#who_all').checked && $('#who_one') === null")
        js(app, dlg, "setv('#host', '192.168.1.5')")
        assert js(app, dlg, "$('#who_one').checked && $('#networkAddress') === null")
        text = js(app, dlg, "$('#connect').textContent")
        assert "http://192.168.1.5:7777" in text and "Every tool needs one." in text, text
        js(app, dlg, "$('.disclosure').open = false; $('#who_all').click()")
        assert js(app, dlg, "draft.values.host + ' ' + document.activeElement.id") == (
            "0.0.0.0 who_all"
        )
        js(app, dlg, "showServer({running: true, url: serverUrl, network_address: '192.168.1.20'})")
        text = js(app, dlg, "$('#connect').textContent")
        assert "http://192.168.1.20:7777CopyWorks once you save." in text, text
        if screenshot:
            shoot(app, dlg, screenshot, "server-network")
        closed = store["cfg"]
        store["cfg"] = {**closed, "no_key_remote_role": "read_only"}
        js(app, dlg, "draft.no_key_remote_role = saved.no_key_remote_role = 'read_only'")
        js(app, dlg, "changed(true); $('#save').click()")
        until(app, lambda: js(app, dlg, "document.activeElement.id") == "confirmRemote")
        assert js(app, dlg, "page") == "server"
        warning = js(app, dlg, "$('#openedWarning').textContent")
        assert "every device" in warning and "Can see your whole collection" in warning, warning
        assert "Each device needs a key" not in js(app, dlg, "$('#whoCan').textContent")
        if screenshot:
            shoot(app, dlg, screenshot, "server-network-open")
        store["cfg"] = closed
        js(app, dlg, "draft.no_key_remote_role = saved.no_key_remote_role = 'none'")
        js(app, dlg, "$('#who_here').click()")
        assert js(app, dlg, "$('#save').disabled && $('#openedWarning').textContent === ''")
        until(
            app,
            lambda: js(app, dlg, "$('#lastConnection').textContent") == "None since Anki started.",
        )
        request_log.add({"time": time.time() - 130, "app": "Yomitan", "local": True, "status": 200})
        until(
            app,
            lambda: js(app, dlg, "$('#lastConnection').textContent").startswith(
                "Yomitan, 2 minutes ago."
            ),
        )
        if screenshot:
            shoot(app, dlg, screenshot, "server-connected")
        js(app, dlg, "setv('#op_timeout_seconds', '0'); $('#save').click()")
        until(app, lambda: js(app, dlg, "document.activeElement.id") == "op_timeout_seconds")
        assert js(app, dlg, "$('.disclosure').open")
        if screenshot:
            shoot(app, dlg, screenshot, "server-advanced")
        js(app, dlg, "$('#cancel').click()")
        assert js(app, dlg, "$('#save').disabled")
        print(
            "PASS: the address follows the port and host, and the last connection shows", flush=True
        )

        server_app = tsunagi("app")
        until(app, server_app.begin_stop())
        other = socket.create_server(("127.0.0.1", 7777))
        server_app.start_server(aqt.mw, announce_failure=False)
        until(app, lambda: js(app, dlg, "$('#tryAgain') !== null"))
        text = js(app, dlg, "$('#startProblem').textContent")
        assert "Tools can't connect: port 7777 is already in use." in text, text
        if screenshot:
            js(app, dlg, "$('#main').scrollTop = 0")
            shoot(app, dlg, screenshot, "server-problem")
        js(app, dlg, "$('#port').focus(); setv('#port', '7778')")
        assert js(app, dlg, "$('#tryAgain') === null && document.activeElement.id === 'port'")
        assert "Save to try again" in js(app, dlg, "$('#startProblem').textContent")
        js(app, dlg, "$('#cancel').click(); $('#tryAgain').click()")
        until(app, lambda: js(app, dlg, "$('#status').textContent") == "Still can't connect")
        assert js(app, dlg, "document.activeElement.id") == "tryAgain"
        other.close()
        js(app, dlg, "$('#tryAgain').click()")
        until(app, lambda: js(app, dlg, "$('#startProblem').hidden"))
        assert server_app.server_url() == "http://127.0.0.1:7777"
        assert "Server running" in js(app, dlg, "$('#server').textContent")
        print("PASS: a start error shows on the page, and Try again starts the server", flush=True)

        js(app, dlg, "go('apps'); $('#addApp').click()")
        until(app, lambda: js(app, dlg, "$('#row_0') !== null"))
        assert js(app, dlg, "document.activeElement.id") == "appName_0"
        assert js(app, dlg, "!$('#save').disabled")
        assert "works once you save" in js(app, dlg, "$('#status').textContent")
        assert "works once you save" in js(app, dlg, "$('#row_0 .access-panel').textContent")
        assert js(app, dlg, "$('#row_0 .end').textContent") == ""
        js(app, dlg, "$('#open_0').click()")
        assert js(app, dlg, "$('#row_0 .access-panel') === null")
        assert js(app, dlg, "$('#open_0').getAttribute('aria-expanded')") == "false"
        assert js(app, dlg, "document.activeElement.id") == "open_0"
        js(app, dlg, "$('#row_0 .end button').click()")
        assert js(app, dlg, "$('#row_0 .end button').textContent") == "Copied"
        assert js(app, dlg, "$('#row_0 .access-panel') === null")
        js(app, dlg, "$('#row_0 .who').click()")
        assert js(app, dlg, "$('#row_0 .access-panel') !== null")
        js(app, dlg, "setv('#appName_0', 'Phone', 'input'); setv('#role_0', 'read_only', 'change')")
        assert js(app, dlg, "document.activeElement.id") == "role_0"
        assert js(app, dlg, "$('#row_0 .who').textContent") == "Phone"
        assert js(app, dlg, "$('#row_0 .what').textContent") == "Read-onlyCan only look"
        js(app, dlg, "$('#appOn_0').click()")
        assert js(app, dlg, "$('#row_0').classList.contains('off') && !$('#appOn_0').checked")
        assert js(app, dlg, "$('#row_0 .what .sub').textContent") == "Turned off"
        if screenshot:
            shoot(app, dlg, screenshot, "apps-edited")
        js(
            app,
            dlg,
            "showRow('no_key_local_role'); setv('#role_no_key_local_role', 'none', 'change')",
        )
        save(app, dlg)
        app_row = store["cfg"]["apps"][0]
        assert (app_row["name"], app_row["role"], len(app_row["key"])) == ("Phone", "read_only", 32)
        assert app_row["enabled"] is False
        assert store["cfg"]["no_key_local_role"] == "none"
        assert restarts == []
        print("PASS: apps (turned off) and no-key roles save", flush=True)

        dlg = open_page(app)
        js(app, dlg, "go('apps'); $('#addApp').click()")
        until(app, lambda: js(app, dlg, "$('#row_1') !== null"))
        js(app, dlg, f"setv('#appKey_1', {app_row['key']!r}, 'input'); $('#open_1').click()")
        assert js(app, dlg, "$('.access-panel') === null")
        js(app, dlg, "go('server'); $('#save').click()")
        until(app, lambda: js(app, dlg, "$('#errors').textContent !== ''"))
        assert "'Phone' and 'New app 2' have the same key" in js(
            app, dlg, "$('#errors').textContent"
        )
        assert js(app, dlg, "$('[data-page=apps]').getAttribute('aria-current') === 'true'")
        assert js(app, dlg, "document.activeElement.dataset.field") == "app-key-1"
        js(
            app,
            dlg,
            "setv('#appKey_1', 'its-own-key', 'input'); setv('#appName_1', 'Phone', 'input')",
        )
        js(app, dlg, "$('#open_1').click(); go('server'); $('#save').click()")
        until(app, lambda: "same name" in js(app, dlg, "$('#errors').textContent"))
        assert js(app, dlg, "document.activeElement.dataset.field") == "app-name-1"
        close(app, dlg)
        assert len(store["cfg"]["apps"]) == 1
        print("PASS: an app error opens the app at its field", flush=True)

        dlg = open_page(app)
        js(app, dlg, "go('apps'); $('#addApp').click()")
        until(app, lambda: js(app, dlg, "$('#row_1') !== null"))
        js(
            app,
            dlg,
            "setv('#appName_1', 'Reader', 'input'); setv('#role_1', 'read_only', 'change')",
        )
        panel = js(app, dlg, "$('#row_1 .access-panel').textContent")
        assert "1 other app uses this role." in panel, panel
        assert "Yes: See everything in your collection" in panel, panel
        assert "No: Change or delete anything" in panel, panel
        assert "No: Use your files, unless it's a program on this computer" in panel, panel
        if screenshot:
            shoot(app, dlg, screenshot, "apps-open")
        js(app, dlg, "$('#row_1 .help button.link').click()")
        assert js(app, dlg, "[$('#roleName').value, document.activeElement.id].join()") == (
            "Reader,roleName"
        )
        assert "Used by Reader" in js(app, dlg, "$('.page-head').textContent")
        js(app, dlg, "$('.page-head .lead button.link').click()")
        assert js(app, dlg, "$('#row_1 .access-panel') !== null")
        assert js(app, dlg, "draft.apps.map((a) => a.role).join()") == "read_only,custom_1"
        assert js(app, dlg, "$('#row_1 .what').textContent") == "ReaderCan only look"
        js(
            app,
            dlg,
            "showRow('no_key_local_role'); setv('#role_no_key_local_role', 'read_only', 'change')",
        )
        shared = js(app, dlg, "$('#row_no_key_local_role .row .help').textContent")
        assert shared.startswith("1 app uses this role."), shared
        js(app, dlg, "setv('#role_1', 'read_only', 'change')")
        shared = js(app, dlg, "$('#role_1').closest('.row').querySelector('.help').textContent")
        assert shared.startswith("1 other app and tools without a key use this role."), shared
        key = js(app, dlg, "draft.apps[1].key")
        js(app, dlg, "$('#replaceKey_1').click()")
        until(app, lambda: js(app, dlg, "draft.apps[1].key") != key)
        until(app, lambda: js(app, dlg, "document.activeElement.id") == "replaceKey_1")
        js(app, dlg, "$('#row_1 button.danger').click()")
        assert js(app, dlg, "$('#row_1') === null && document.activeElement.id === 'addApp'")
        close(app, dlg)
        print("PASS: an app's role, its own role, a new key and removal", flush=True)

        shorts = {
            "": "Can't connect",
            "read": "Can only look",
            "read write": "Can see, change and delete everything",
            "read local_files": "Can only look, and use your files",
            "read write local_files": "Can see, change and delete everything, and use your files",
            "read write:notes write:media": "Can see everything, change notes and media",
            "read:notes read:decks read:tags write": "Can see some things, change everything",
            "read manage": "Can see your whole collection. Can import and export decks, switch profile and close Anki.",
        }
        dlg = open_page(app)
        for grants, text in shorts.items():
            shown = js(app, dlg, f"roleShort({{grants: {grants.split()}}})")
            assert shown == text, (grants, shown)
        everything = js(app, dlg, "roleShort(roleById('everything'))")
        assert everything == "Can do everything, including with your files"
        close(app, dlg)
        print("PASS: roles in a few words", flush=True)

        before = store["cfg"]
        store["cfg"] = {**before, "no_key_local_role": "default"}
        dlg = open_page(app)
        js(app, dlg, "go('web')")
        assert js(app, dlg, "$('#anySite').hidden && $('#blocked') === null")
        js(app, dlg, "setv('#cors_allowlist', 'https://*.asbplayer.dev'); $('#save').click()")
        until(app, lambda: "is not a website address" in js(app, dlg, "$('#errors').textContent"))
        assert js(app, dlg, "document.activeElement.id") == "cors_allowlist"
        if screenshot:
            shoot(app, dlg, screenshot, "web-format")
        js(app, dlg, "setv('#cors_allowlist', 'App.asbplayer.dev/\\n*')")
        warning = js(app, dlg, "$('#anySite').textContent")
        assert "every website I open" in warning and "change and delete" in warning, warning
        if screenshot:
            shoot(app, dlg, screenshot, "web-any-site")
        js(app, dlg, "$('#save').click()")
        until(app, lambda: js(app, dlg, "document.activeElement.id") == "confirmAnySite")
        js(app, dlg, "$('#confirmAnySite').click(); $('#save').click()")
        until(app, lambda: js(app, dlg, "$('#status').textContent === 'Saved'"))
        assert store["cfg"]["cors_allowlist"] == ["https://app.asbplayer.dev", "*"]
        assert js(app, dlg, "$('#anySite').hidden === false && $('#confirmAnySite') === null")
        close(app, dlg)
        store["cfg"] = {
            **store["cfg"],
            "cors_allowlist": ["http://localhost"],
            "ankiconnect_ignore_origins": ["https://ads.example", "https://b.example"],
            "ignored_programs": ["Old script"],
        }
        dlg = open_page(app)
        js(app, dlg, "go('web')")
        assert js(app, dlg, "document.querySelectorAll('#blocked tr').length") == 3
        if screenshot:
            shoot(app, dlg, screenshot, "web-blocked")
        js(app, dlg, "$('#blocked button').click()")
        assert js(app, dlg, "document.querySelectorAll('#blocked tr').length") == 2
        js(app, dlg, "$('#revertPage').click()")
        assert js(app, dlg, "document.querySelectorAll('#blocked tr').length") == 3
        js(app, dlg, "$('#blocked button').click(); $('#save').click()")
        until(app, lambda: js(app, dlg, "$('#status').textContent === 'Saved'"))
        assert store["cfg"]["ankiconnect_ignore_origins"] == ["https://b.example"]
        assert store["cfg"]["ignored_programs"] == ["Old script"]
        close(app, dlg)
        store["cfg"] = before
        print("PASS: websites are checked, * needs confirming, blocked ones can go", flush=True)

        dlg = open_page(app)
        for role, risk, tip in (
            ("default", "Can see, change and delete everything in your collection.", True),
            ("everything", "Can read any file you can open and save over your files.", True),
            ("read_only", "Can see your whole collection. Can't change or delete", False),
        ):
            js(
                app,
                dlg,
                f"showRow('no_key_remote_role'); setv('#role_no_key_remote_role', '{role}', 'change')",
            )
            warning = js(app, dlg, "$('.warn').textContent")
            assert risk in warning and ("choose Read-only" in warning) == tip, warning
            if screenshot:
                shoot(app, dlg, screenshot, "nokey-confirm-" + role)
        page = tsunagi("adapters.settings_page")
        enabled = {"cards/tidy": "undoable", "cards/wipe": "destructive"}
        names = [n["name"] for area in page.permission_catalog() for n in area["names"]]
        areas = [area["area"] for area in page.permission_catalog()]
        for grants in (
            [],
            areas,
            *([g] for g in areas + names),
            *(areas[:i] for i in range(1, len(areas))),
            *(names[i : i + 3] for i in range(len(names) - 2)),
            ["addon:cards/tidy"],
            ["addon:cards/wipe", "read"],
        ):
            shown = js(app, dlg, f"roleSentence({{grants: {grants}}}, {enabled})")
            assert shown == page.role_sentence(grants, enabled), (grants, shown)
        js(app, dlg, "go('server'); $('#save').click()")
        until(app, lambda: js(app, dlg, "$('#errors').textContent !== ''"))
        assert "Confirm that other devices" in js(app, dlg, "$('#errors').textContent")
        assert dlg.isVisible() and store["cfg"]["no_key_remote_role"] == "none"
        assert js(app, dlg, "$('[data-page=apps]').getAttribute('aria-current') === 'true'")
        assert js(app, dlg, "document.activeElement.id") == "confirmRemote"
        assert js(app, dlg, "$('[data-page=apps] .dot') !== null && $('#revertPage') !== null")
        js(
            app,
            dlg,
            "go('server'); setv('#host', '0.0.0.0'); go('apps'); $('#revertPage').click()",
        )
        assert (
            js(app, dlg, "[draft.no_key_local_role, draft.no_key_remote_role].join()")
            == "none,none"
        )
        assert js(app, dlg, "$('#revertPage') === null && $('[data-page=server] .dot') !== null")
        js(app, dlg, "$('#restoreNoKey').click()")
        assert (
            js(app, dlg, "[draft.no_key_local_role, draft.no_key_remote_role].join()")
            == "default,none"
        )
        js(app, dlg, "go('server'); $('#revertPage').click(); go('apps')")
        assert js(app, dlg, "$('#restorePage') === null && $('#restoreNoKey') === null")
        js(
            app,
            dlg,
            "showRow('no_key_local_role'); showRow('no_key_remote_role');"
            "setv('#role_no_key_local_role', 'none', 'change');"
            "setv('#role_no_key_remote_role', 'read_only', 'change');"
            "$('#confirmRemote').click()",
        )
        save(app, dlg)
        assert store["cfg"]["no_key_remote_role"] == "read_only"
        assert store["cfg"]["host"] == "127.0.0.1"
        print("PASS: other devices need confirmation; page revert and restore", flush=True)

        dlg = open_page(app)
        js(app, dlg, "go('roles')")
        assert "Phone" in js(app, dlg, "$('[data-role=read_only]').textContent")
        js(
            app,
            dlg,
            "$('[data-edit=default]').click(); $('#area_manage').click(); $('[data-area=read]').click()",
        )
        if screenshot:
            shoot(app, dlg, screenshot, "role-editor")
        save(app, dlg)
        assert "manage" not in store["cfg"]["roles"]["default"]["grants"]
        dlg = open_page(app)
        js(app, dlg, "go('roles'); $('[data-edit=default]').click()")
        assert js(app, dlg, "$('#resetRole').disabled") is False
        js(app, dlg, "$('#resetRole').click()")
        save(app, dlg)
        assert store["cfg"]["roles"] == {}
        print("PASS: role edit and reset", flush=True)

        dlg = open_page(app)
        answers = "[...document.querySelectorAll('#roleAnswers span')].map((e) => e.textContent)"
        js(app, dlg, "go('roles', 'default')")
        assert js(app, dlg, answers) == [
            "Yes: notes, cards, decks and everything else",
            "Programs on this computer: yes. Websites, extensions and other devices: no.",
        ]
        js(app, dlg, "$('#copyRole').click(); go('roles', 'default'); $('#copyRole').click()")
        assert js(app, dlg, "[$('#roleName').value, document.activeElement.id].join()") == (
            "Default (copy) 2,roleName"
        )
        js(app, dlg, "go('roles'); $('#newRole').click()")
        assert js(app, dlg, answers)[0] == "No"
        js(app, dlg, "$('[data-area=write]').click(); $('[id=\"perm_write:notes\"]').click()")
        js(app, dlg, "$('[id=\"perm_write:reviews\"]').click()")
        assert js(app, dlg, answers)[0] == "Yes: notes and their cards"
        if screenshot:
            shoot(app, dlg, screenshot, "role-custom")
        js(app, dlg, "setv('#roleName', 'Read-only', 'input')")
        assert js(app, dlg, "$('#roleTitle').textContent") == "Read-only"
        js(app, dlg, "go('server'); $('#save').click()")
        until(app, lambda: js(app, dlg, "$('#errors').textContent !== ''"))
        assert "Two roles have the same name" in js(app, dlg, "$('#errors').textContent")
        assert js(app, dlg, "document.activeElement.id") == "roleName"
        js(app, dlg, "setv('#roleName', 'Notes', 'input')")
        save(app, dlg)
        names = [r["name"] for r in store["cfg"]["roles"].values()]
        assert names == ["Default (copy)", "Default (copy) 2", "Notes"], names
        store["cfg"]["roles"] = {}
        print("PASS: a role's answers, new and copied roles, and names used twice", flush=True)

        addon_actions.Registry().provide(
            "check_addon",
            "Check Add-on",
            actions=[
                {
                    "name": "apply",
                    "title": "Apply it",
                    "impact": "undoable",
                    "run": print,
                    "shows_ui": True,
                },
                {"name": "later", "title": "Later", "impact": "undoable", "run": print},
                {
                    "name": "wipe",
                    "title": "Wipe history",
                    "impact": "destructive",
                    "run": print,
                    "backup": True,
                },
                {"name": "peek", "title": "Peek", "impact": "read", "run": print},
            ],
        )
        long_text = (
            "Rebuilds every filtered deck in the collection, one after another, then re-sorts the "
            "cards in each by the options that deck was created with. "
        ) * 6
        addon_actions.Registry().provide(
            "long_addon",
            "An Add-on With A Rather Long Name For Testing Layout",
            actions=[
                {
                    "name": "rebuild",
                    "impact": "undoable",
                    "run": print,
                    "description": long_text,
                    "title": "Rebuild all filtered decks and re-sort them by their original search order options",
                },
                {
                    "name": "purge",
                    "title": "Purge",
                    "impact": "destructive",
                    "run": print,
                    "shows_ui": True,
                    "description": "Deletes review history older than a year.",
                },
                {
                    "name": "stats",
                    "title": "Statistics for every deck including subdecks and filtered decks",
                    "impact": "read",
                    "run": print,
                    "description": long_text,
                },
            ],
        )
        addon_actions.Registry().provide(
            "other_addon",
            "Other Add-on",
            actions=[{"name": "tidy", "title": "Tidy", "impact": "undoable", "run": print}],
        )
        byid = "document.getElementById"
        try:
            dlg = open_page(app)
            js(app, dlg, "go('addons')")
            assert js(app, dlg, "$('[data-provider=fsrs_helper]') === null")
            card = js(app, dlg, "$('[data-provider=check_addon]').textContent")
            assert "0 of 3 enabled" in card and "can't run until you enable them" in card, card
            if screenshot:
                shoot(app, dlg, screenshot, "addons-disabled")
            js(app, dlg, "$('[data-approve-all=check_addon]').click()")
            assert js(app, dlg, f"{byid}('approve_check_addon__wipe').checked") is False
            js(app, dlg, f"{byid}('approve_check_addon__wipe').click()")
            text = js(app, dlg, "$('[data-provider=check_addon]').textContent")
            assert "3 of 3 enabled" in text
            assert js(
                app,
                dlg,
                f"{byid}('approve_check_addon__peek').checked && {byid}('approve_check_addon__peek').disabled",
            )
            long_row = "document.querySelector('[data-provider=long_addon] .action-desc')"
            assert js(app, dlg, f"{long_row}.querySelector('.folded') !== null")
            if screenshot:
                js(app, dlg, "$('[data-provider=long_addon]').scrollIntoView()")
                shoot(app, dlg, screenshot, "addons-long")
            js(app, dlg, f"{long_row}.querySelector('button.fold').click()")
            assert js(app, dlg, f"{long_row}.querySelector('.folded') === null")
            if screenshot:
                js(app, dlg, "$('[data-provider=long_addon]').scrollIntoView()")
                shoot(app, dlg, screenshot, "addons-long-open")
            js(app, dlg, "$('main').scrollTop = 0")
            if screenshot:
                shoot(app, dlg, screenshot, "addons")
            js(
                app,
                dlg,
                "go('roles'); $('[data-edit=default]').click(); $('[data-area=addon]').click()",
            )
            assert js(app, dlg, f"{byid}('perm_addon:check_addon/apply').checked") is True
            assert js(app, dlg, f"{byid}('perm_addon:check_addon/wipe').checked") is False
            js(app, dlg, f"{byid}('perm_addon:check_addon/wipe').click()")
            assert js(app, dlg, "$('#area_addon').checked && !$('#area_addon').indeterminate")
            assert (
                js(app, dlg, "draft.roles.find((r) => r.id === 'default').grants.includes('addon')")
                is False
            )
            js(app, dlg, f"{byid}('perm_addon:check_addon/wipe').click()")
            assert js(app, dlg, "$('#area_addon').indeterminate")
            assert js(app, dlg, "$('#resetRole') === null")
            if screenshot:
                js(app, dlg, "$('[data-area=addon]').scrollIntoView()")
                shoot(app, dlg, screenshot, "role-addons")
            save(app, dlg)
            assert store["cfg"]["addon_enabled"] == {
                "check_addon/apply": "undoable",
                "check_addon/later": "undoable",
                "check_addon/wipe": "destructive",
            }
            assert store["cfg"]["roles"] == {}
            dlg = open_page(app)
            js(app, dlg, f"go('addons'); {byid}('approve_check_addon__later').click()")
            js(
                app,
                dlg,
                "go('roles'); $('[data-edit=default]').click(); $('[data-area=addon]').click()",
            )
            assert js(app, dlg, f"{byid}('perm_addon:check_addon/later').disabled") is True
            assert "Disabled" in js(
                app, dlg, f"{byid}('row_perm_addon:check_addon/later').textContent"
            )
            js(app, dlg, "go('addons'); $('#revertPage').click()")
            assert js(app, dlg, f"{byid}('approve_check_addon__later').checked") is True
            js(app, dlg, "go('roles')")
            assert "Built-in, edited" not in js(app, dlg, "$('[data-role=default]').textContent")
            close(app, dlg)
        finally:
            for pid in ("check_addon", "long_addon", "other_addon"):
                addon_actions.PROVIDERS.pop(pid, None)
        print("PASS: add-on approvals, Default's grants and revert", flush=True)

        before = dict(store["cfg"])
        dlg = open_page(app)
        dlg.reject()
        until(app, lambda: not dlg.isVisible())
        dlg = open_page(app)
        js(
            app,
            dlg,
            "showRow('no_key_local_role'); setv('#role_no_key_local_role', 'default', 'change')",
        )
        until(app, lambda: dlg.kiso_bridge.dirty)
        dlg.reject()
        until(app, lambda: js(app, dlg, "$('.dialog') !== null"))
        assert dlg.isVisible() and "Apps & keys" in js(app, dlg, "$('.dialog').textContent")
        if screenshot:
            shoot(app, dlg, screenshot, "close-prompt")
        js(app, dlg, "$('#keepEditing').click()")
        assert js(app, dlg, "$('.dialog') === null") and dlg.isVisible()
        dlg.reject()
        until(app, lambda: js(app, dlg, "$('.dialog') !== null"))
        js(app, dlg, "$('#discardClose').click()")
        until(app, lambda: not dlg.isVisible())
        assert store["cfg"] == before
        dlg = open_page(app)
        js(
            app,
            dlg,
            "showRow('no_key_local_role'); setv('#role_no_key_local_role', 'default', 'change')",
        )
        until(app, lambda: dlg.kiso_bridge.dirty)
        dlg.reject()
        until(app, lambda: js(app, dlg, "$('.dialog') !== null"))
        js(app, dlg, "$('#saveClose').click()")
        until(app, lambda: not dlg.isVisible())
        assert store["cfg"]["no_key_local_role"] == "default"
        print(
            "PASS: X/Esc closes when clean, asks Save / Discard / Keep editing when not", flush=True
        )

        ac_cfg = {"apiKey": "from-ankiconnect", "webCorsOriginList": ["http://imported"]}

        def take_over(startup, other_devices=False):
            apply_config(aqt.mw, _migrate({})[0], write=True)
            restarts.clear()
            server, timer = ProbeServer(), aqt.qt.QTimer()
            timer.start(60_000)
            sys.modules[ANKICONNECT_ID] = SimpleNamespace(
                ac=SimpleNamespace(server=server, timer=timer)
            )
            ac_cfg["webBindPort"] = server.port
            toggled = []
            name = "takeover-startup" if startup else "takeover"
            ac_cfg.pop("webBindAddress", None)
            ac_cfg["apiKey"] = "from-ankiconnect"
            if other_devices:
                ac_cfg.update(webBindAddress="0.0.0.0", apiKey=None)
                name += "-network"
            try:
                with (
                    patch.object(manager, "allAddons", lambda: [ANKICONNECT_ID]),
                    patch.object(manager, "addon_meta", lambda name: SimpleNamespace(enabled=True)),
                    patch.object(
                        manager, "toggleEnabled", lambda name, enable: toggled.append(enable)
                    ),
                    patch.object(
                        manager,
                        "getConfig",
                        lambda name: store["cfg"] if name == ADDON_PACKAGE else ac_cfg,
                    ),
                ):
                    dlg = open_page(app, offer_takeover=startup)
                    if not startup:
                        assert js(app, dlg, "$('#ankiconnectStatus') === null")
                        if screenshot and not other_devices:
                            shoot(app, dlg, screenshot, "server-ankiconnect")
                        js(app, dlg, "$('#takeoverOpen').click()")
                    until(app, lambda: js(app, dlg, "$('#takeoverYes') !== null"))
                    text = js(app, dlg, "$('.dialog').textContent")
                    assert (
                        f"Port7777 → {server.port}" in text
                        and "Websites1 addedhttp://imported" in text
                    ), text
                    assert js(app, dlg, "$('.dialog .choice') !== null") == other_devices
                    assert js(app, dlg, "$('#takeoverYes').disabled") == other_devices
                    if other_devices:
                        assert not js(app, dlg, "$('.dialog .choice input:checked') !== null")
                        assert "Choose who" in js(app, dlg, "$('#takeoverHint').textContent")
                        if screenshot:
                            shoot(app, dlg, screenshot, name + "-unanswered")
                        js(app, dlg, "$('#takeoverNetwork').click()")
                        assert not js(app, dlg, "$('#takeoverYes').disabled")
                        assert js(app, dlg, "document.activeElement.id") == "takeoverNetwork"
                    if screenshot:
                        shoot(app, dlg, screenshot, name)
                    js(app, dlg, "$('#takeoverYes').click()")
                    until(app, lambda: js(app, dlg, "$('#takeoverDone') !== null"))
                    until(app, lambda: restarts)
                    assert (
                        js(app, dlg, "$('#takeoverTitle').textContent")
                        == "Tsunagi is now running in place of AnkiConnect"
                    )
                    assert js(app, dlg, "$('#takeoverSettings') !== null") == startup
                    if other_devices:
                        key = js(app, dlg, "$('#takeoverKey').textContent")
                        assert store["cfg"]["host"] == "0.0.0.0"
                        assert [a["key"] for a in store["cfg"]["apps"]] == [key]
                    if screenshot:
                        shoot(app, dlg, screenshot, name + "-done")
                    if other_devices:
                        js(app, dlg, "$('#takeoverNoKey').click()")
                        assert js(app, dlg, "$('#role_no_key_remote_role') !== null")
                        js(app, dlg, "go('server')")
                    else:
                        js(app, dlg, "$('#takeoverDone').click()")
                    if startup:
                        until(app, lambda: not dlg.isVisible())
                    else:
                        until(app, lambda: js(app, dlg, "$('.dialog') === null"))
                        assert js(app, dlg, "$('#takeoverOpen') !== null")
                        close(app, dlg)
            finally:
                sys.modules.pop(ANKICONNECT_ID, None)
                timer.stop()
            cfg = store["cfg"]
            assert (
                cfg["port"] == cfg["prefer_port"] == server.port and cfg["ankiconnect_imported_at"]
            )
            if not other_devices:
                assert cfg["host"] == "127.0.0.1"
                assert {
                    "name": "AnkiConnect key",
                    "key": "from-ankiconnect",
                    "role": "default",
                } in cfg["apps"]
            assert "http://imported" in cfg["cors_allowlist"]
            assert toggled == [False] and server.sock is None and restarts == [True]
            server.close()

        take_over(startup=False)
        take_over(startup=True)
        take_over(startup=False, other_devices=True)
        print(
            "PASS: taking over from AnkiConnect, from the Connection page and on first start",
            flush=True,
        )

        if screenshot:
            from aqt.theme import Theme

            aqt.mw.set_theme(Theme.DARK)
            dlg = open_page(app)
            until(
                app,
                lambda: (
                    js(app, dlg, "$('#server').textContent") == "Server running on 127.0.0.1:7777"
                ),
            )
            shoot(app, dlg, screenshot, "dark-running")
            dlg.resize(620, 680)
            shoot(app, dlg, screenshot, "dark-narrow")
            close(app, dlg)
            dlg = open_page(app)
            for page in ("apps", "addons", "roles"):
                js(app, dlg, f"go('{page}')")
                shoot(app, dlg, screenshot, "dark-" + page)
            close(app, dlg)


if __name__ == "__main__":
    try:
        run(check, __doc__)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
