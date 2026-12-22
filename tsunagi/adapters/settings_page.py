from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Collection, Dict, List, Mapping, NamedTuple, Optional, Set, Tuple

from .._kiso.settings import Bridge
from ..shared.permissions import BUILTIN_ROLES, NO_ACCESS, allows, is_grant
from ..shared.version import ADDON_VERSION
from .config import ADDON_PACKAGE, DEFAULTS, _migrate
from .settings import approved_defaults, is_loopback_host
from .settings_dialog import (
    FIELDS,
    config_from_form,
    form_values_from_config,
    gate_rows,
    generate_api_key,
    import_history_text,
    origin_problem,
    validate_values,
)

WEB_DIR = Path(__file__).resolve().parents[1] / "web"
_GEOM_KEY = "tsunagiSettingsPage"
_PREFIX = "tsunagi:"

AREAS: List[Tuple[str, str, str, str]] = [
    ("read", "Read", "Read", "See what is in your collection."),
    (
        "write",
        "Change",
        "Change",
        "Add, edit and delete. An app needs all of these to use Undo.",
    ),
    (
        "gui",
        "Use Anki's windows",
        "Windows",
        (
            "Open Anki's windows and start reviews on this computer. An app with this can also see "
            "the card you are reviewing and the notes you select, and add files to your media folder."
        ),
    ),
    (
        "sync",
        "Sync",
        "Sync",
        (
            "Sync with AnkiWeb, like the Sync button. Changes made by apps then reach your other "
            "devices."
        ),
    ),
    (
        "events",
        "Live updates",
        "Live updates",
        (
            "Tell an app as soon as something changes, so it doesn't have to keep asking. Needs "
            "Read → Collection info and tasks."
        ),
    ),
    (
        "manage",
        "Manage the collection",
        "Manage",
        (
            "Import and export decks, check the database, switch profile and close Anki. Import can "
            "change notes you already have. Websites, extensions and other devices also need “Read "
            "and save files on this computer” to import, or to choose where an export goes."
        ),
    ),
    (
        "local_files",
        "Read and save files on this computer",
        "Local files",
        (
            "Add media, import and export by naming a file on this computer. An app with this can "
            "read any file you can open, not only pictures and sounds. With “Manage the collection” "
            "it can also export over any file you can change. This is for websites, browser "
            "extensions and other devices: programs on this computer can do it with any role that "
            "allows something."
        ),
    ),
    (
        "memory_state",
        "Overwrite FSRS memory",
        "FSRS memory",
        (
            "Replace what FSRS has learned about each card. A faulty tool could quietly damage your "
            "scheduling."
        ),
    ),
    (
        "addon",
        "Run add-on actions",
        "Add-ons",
        (
            "Run the actions you enabled on the Add-ons page. Ones marked Destructive can delete "
            "things."
        ),
    ),
]


class PermissionText(NamedTuple):
    label: str
    noun: str
    description: str


PERMISSION_TEXTS: Dict[str, PermissionText] = {
    "read:notes": PermissionText("Notes", "notes", "The text and tags of your notes."),
    "read:cards": PermissionText(
        "Cards",
        "cards with their text",
        "Your cards and when they are due. Also shows their notes' text.",
    ),
    "read:decks": PermissionText("Decks", "decks", "Deck names and card counts."),
    "read:note_types": PermissionText(
        "Note types", "note types", "Fields, card templates and styling."
    ),
    "read:tags": PermissionText("Tags", "tags", "The list of tags."),
    "read:media": PermissionText(
        "Media", "media", "Pictures, sounds and other files used by your cards."
    ),
    "read:reviews": PermissionText(
        "Review history", "review history", "Every answer you gave, and FSRS statistics."
    ),
    "read:deck_presets": PermissionText(
        "Deck presets", "deck presets", "Study options, such as daily limits."
    ),
    "read:collection": PermissionText(
        "Collection info and tasks",
        "collection info",
        "Profile names, overall statistics and long tasks, which it can also stop. Live updates "
        "needs this.",
    ),
    "read:addons": PermissionText(
        "Installed add-ons",
        "installed add-ons",
        "Which add-ons you have, and the data they share.",
    ),
    "write:notes": PermissionText(
        "Notes",
        "notes",
        "Add, edit and delete notes, with their tags and attached files. Deleting a note deletes "
        "its cards.",
    ),
    "write:cards": PermissionText(
        "Cards",
        "cards",
        "Answer, reschedule, reset, suspend and move cards, set any scheduling value, and delete "
        "empty cards.",
    ),
    "write:decks": PermissionText(
        "Decks",
        "decks",
        "Add, rename and delete decks. Deleting a deck deletes the cards in it.",
    ),
    "write:note_types": PermissionText(
        "Note types",
        "note types",
        "Change fields, card templates and styling. Deleting a note type deletes its notes.",
    ),
    "write:tags": PermissionText("Tags", "tags", "Add, rename and remove tags."),
    "write:media": PermissionText(
        "Media",
        "media",
        "Add and delete pictures, sounds and other files. It can fetch them from web addresses, "
        "including on your home network.",
    ),
    "write:reviews": PermissionText(
        "Review history", "review history", "Add entries to your review history."
    ),
    "write:deck_presets": PermissionText(
        "Deck presets", "deck presets", "Change study options, or delete a preset."
    ),
    "events:changes": PermissionText(
        "Changes to your collection",
        "changes",
        "When notes, cards, decks or anything else changes.",
    ),
    "events:reviews": PermissionText(
        "Each card you answer", "reviews", "Every answer you give, as you review."
    ),
}


def _listed(words: List[str]) -> str:
    return " and ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def role_sentence(grants: Collection[str], enabled: Mapping[str, str]) -> str:
    def nouns(area: str) -> List[str]:
        return [
            text.noun
            for name, text in PERMISSION_TEXTS.items()
            if name.startswith(area + ":") and allows(grants, name)
        ]

    def whole(area: str) -> bool:
        return all(allows(grants, n) for n in PERMISSION_TEXTS if n.startswith(area + ":"))

    grants = frozenset(grants)
    sees, changes = nouns("read"), nouns("write")
    manages, files = "manage" in grants, "local_files" in grants
    actions = [impact for key, impact in enabled.items() if allows(grants, f"addon:{key}")]
    said = []
    if whole("read") and whole("write"):
        said.append("Can see, change and delete everything in your collection.")
    else:
        if sees:
            what = "your whole collection" if whole("read") else _listed(sees)
            said.append(f"Can see {what}.")
        deletes = [noun for noun in changes if noun != "review history"]
        if whole("write"):
            said.append("Can change and delete everything in your collection.")
        elif deletes:
            said.append(f"Can change and delete {_listed(deletes)}.")
        if "review history" in changes and not whole("write"):
            said.append("Can add to your review history.")
    more = ["open Anki's windows"] if "gui" in grants else []
    more += ["sync"] if "sync" in grants else []
    more += ["import and export decks", "switch profile", "close Anki"] if manages else []
    if more:
        said.append(f"Can {_listed(more)}.")
    if files:
        said.append(
            "Can read any file you can open" + (" and save over your files." if manages else ".")
        )
    if "memory_state" in grants:
        said.append("Can overwrite FSRS memory.")
    if actions:
        destructive = ", including destructive ones" if "destructive" in actions else ""
        said.append(f"Can run add-on actions{destructive}.")
    if not said:
        return "Can't do anything."
    if not (changes or actions or grants & {"gui", "manage", "memory_state"}):
        said.append("Can't change or delete anything.")
    return " ".join(said)


NO_KEY_ROWS = [
    (
        "no_key_local_role",
        "On this computer",
        "Programs, extensions, allowed websites",
        "Tools on this computer that send no key, or a key no app has, such as Yomitan or a script.",
    ),
    (
        "no_key_remote_role",
        "On other devices",
        "Phones and other computers",
        (
            "Requests without a key from anywhere else, including through Tailscale or "
            "another proxy. Anyone who can reach the port gets this role."
        ),
    ),
]


def permission_catalog() -> List[Dict[str, Any]]:
    out = []
    for area, label, short, description in AREAS:
        names = [
            {"name": name, **text._asdict()}
            for name, text in PERMISSION_TEXTS.items()
            if name.startswith(area + ":")
        ]
        out.append(
            {
                "area": area,
                "label": label,
                "short": short,
                "description": description,
                "names": names,
            }
        )
    return out


def _role_default(rid: str, approvals: Any) -> Optional[Dict[str, Any]]:
    builtin = BUILTIN_ROLES.get(rid)
    if builtin is None:
        return None
    return {
        "name": builtin["name"],
        "grants": sorted(set(builtin["grants"]) | approved_defaults(rid, approvals)),
    }


def _approvals(value: Any) -> Dict[str, str]:
    ok = ("undoable", "destructive")
    return {k: v for k, v in value.items() if v in ok} if isinstance(value, dict) else {}


def _roles_for_page(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    custom = cfg.get("roles") or {}
    approvals = cfg.get("addon_enabled")
    rows = []
    for rid, spec in {**BUILTIN_ROLES, **custom}.items():
        if not isinstance(spec, dict):
            continue
        default = _role_default(rid, approvals)
        grants = sorted(g for g in spec.get("grants") or [] if is_grant(g))
        rows.append(
            {
                "id": rid,
                "name": str(spec.get("name") or rid),
                "grants": default["grants"] if rid not in custom and default else grants,
                "builtin": default is not None,
                "default": _role_default(rid, {}),
            }
        )
    return rows


BLOCKED_LISTS = {"website": "ankiconnect_ignore_origins", "program": "ignored_programs"}


def _blocked_for_page(cfg: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {"kind": kind, "name": name, "blocked": True}
        for kind, key in BLOCKED_LISTS.items()
        for name in dict.fromkeys(n for n in cfg.get(key) or [] if isinstance(n, str))
    ]


def providers_for_page(installed: Collection[str]) -> List[Dict[str, Any]]:
    from . import addon_actions, providers  # noqa: F401

    return [
        {
            "id": p.id,
            "title": p.title,
            "unsupported": addon_actions.unavailable(p),
            "actions": [
                {
                    "key": f"{p.id}/{i.name}",
                    "title": i.title,
                    "description": i.description,
                    "impact": i.impact,
                    "shows_ui": i.shows_ui,
                    "backup": i.backup,
                }
                for i in p.items
            ],
        }
        for p in sorted(addon_actions.PROVIDERS.values(), key=lambda p: p.title.lower())
        if p.items and (not p.bundled or p.addon_id in installed)
    ]


def page_state(cfg: Dict[str, Any], ankiconnect: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "version": ADDON_VERSION,
        "fields": [f._asdict() for f in FIELDS],
        "values": form_values_from_config(cfg),
        "gates": [
            {"key": k, "label": label, "tooltip": tip, "on": on}
            for k, label, tip, on in gate_rows(cfg)
        ],
        "apps": [
            {
                "name": str(a.get("name") or ""),
                "key": str(a.get("key") or ""),
                "role": str(a.get("role") or NO_ACCESS),
                "enabled": a.get("enabled") is not False,
                "origin": str(a.get("origin") or ""),
            }
            for a in cfg.get("apps") or []
            if isinstance(a, dict)
        ],
        "no_key_rows": [
            {
                "setting": k,
                "label": label,
                "who": who,
                "help": help_text,
                "role": str(cfg.get(k, DEFAULTS[k])),
            }
            for k, label, who, help_text in NO_KEY_ROWS
        ],
        "roles": _roles_for_page(cfg),
        "addon_enabled": _approvals(cfg.get("addon_enabled")),
        "blocked": _blocked_for_page(cfg),
        "catalog": permission_catalog(),
        "ankiconnect": {
            **ankiconnect,
            "history": import_history_text(cfg),
            "imported": bool(cfg.get("ankiconnect_imported_at")),
        },
    }


def _stored_roles(roles: List[Dict[str, Any]], approvals: Any) -> Dict[str, Any]:
    out = {}
    for g in roles:
        spec = {"name": g["name"].strip(), "grants": sorted(set(g["grants"]))}
        if spec == _role_default(g["id"], approvals):
            continue
        out[g["id"]] = spec
    return out


class PageError(str):
    page: str
    field: Optional[str]

    def __new__(cls, message: str, page: str, field: Optional[str] = None) -> "PageError":
        obj = super().__new__(cls, message)
        obj.page, obj.field = page, field
        return obj


def _value_error(message: str) -> PageError:
    field = (
        "host"
        if message.startswith("Host")
        else next((f.key for f in FIELDS if message.startswith(f.label)), None)
    )
    return PageError(message, "server", field)


def validate_access(cfg: Dict[str, Any], draft: Dict[str, Any]) -> List[str]:
    errors: List[str] = []

    def add(message: str, page: str, field: Optional[str] = None) -> None:
        errors.append(PageError(message, page, field))

    roles = draft["roles"]
    ids = [g["id"] for g in roles]
    if len(set(ids)) != len(ids):
        add("Two roles have the same id.", "roles")
    role_names: Set[str] = set()
    for g in roles:
        if not re.fullmatch(r"[a-z0-9_]{1,40}", g["id"]):
            add(f"Role id {g['id']!r} may only use a-z, 0-9 and _.", "roles")
        name = g["name"].strip()
        if not name:
            add("Every role needs a name.", "roles", f"role-name-{g['id']}")
        elif name in role_names:
            add(
                f"Two roles have the same name, {name!r}; rename one.",
                "roles",
                f"role-name-{g['id']}",
            )
        role_names.add(name)
        if not all(is_grant(x) for x in g["grants"]):
            add(f"{g['name']}: unknown permission.", "roles")
        if g["id"] == NO_ACCESS and g["grants"]:
            add("No access cannot grant anything.", "roles")
    for rid in BUILTIN_ROLES:
        if rid not in ids:
            add(f"The built-in role {BUILTIN_ROLES[rid]['name']!r} cannot be deleted.", "roles")
    names = [a["name"].strip() for a in draft["apps"]]
    keys = [a["key"] for a in draft["apps"]]
    for i, name in enumerate(names):
        if not name:
            add("An app needs a name.", "apps", f"app-name-{i}")
        elif name in names[:i]:
            add(f"Two apps have the same name, {name!r}; rename one.", "apps", f"app-name-{i}")
    for i, key in enumerate(keys):
        app = repr(names[i]) if names[i] else "An app"
        if not key:
            add(f"{app} needs a key; use Replace.", "apps", f"app-key-{i}")
        elif key in keys[:i]:
            add(
                f"{names[keys.index(key)]!r} and {app} have the same key; use Replace on one.",
                "apps",
                f"app-key-{i}",
            )
    used = [a["role"] for a in draft["apps"]] + [draft[k] for k, *_ in NO_KEY_ROWS]
    for rid in sorted(set(used) - set(ids)):
        add(f"Role {rid!r} is in use but does not exist.", "apps")
    for key, impact in (draft.get("addon_enabled") or {}).items():
        if not re.fullmatch(r"[a-z0-9_]+/[a-z0-9_]+", key) or impact not in (
            "undoable",
            "destructive",
        ):
            add(f"Add-on setting {key!r} is not valid.", "addons")
    remote = draft["no_key_remote_role"]
    role_changed = remote != cfg.get("no_key_remote_role", DEFAULTS["no_key_remote_role"])
    opened = is_loopback_host(cfg.get("host")) and not is_loopback_host(draft["values"]["host"])
    if remote != NO_ACCESS and (role_changed or opened) and not draft.get("confirm_remote"):
        add(
            "Confirm that other devices may connect without a key.",
            "apps" if role_changed else "server",
            "confirmRemote",
        )
    return errors


def validate_websites(cfg: Dict[str, Any], draft: Dict[str, Any]) -> List[str]:
    text = draft["values"]["cors_allowlist"]
    if text == form_values_from_config(cfg)["cors_allowlist"]:
        return []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    problems = filter(None, map(origin_problem, lines))
    errors: List[str] = [PageError(p, "web", "cors_allowlist") for p in problems]
    if (
        "*" in lines
        and "*" not in (cfg.get("cors_allowlist") or [])
        and not draft.get("confirm_any_site")
    ):
        errors.append(
            PageError("Confirm that every website may use Anki.", "web", "confirmAnySite")
        )
    return errors


def config_from_page(
    cfg: Dict[str, Any], draft: Dict[str, Any]
) -> Tuple[Dict[str, Any], bool, List[str]]:
    values = {**draft["values"], "gates": draft["gates"]}
    errors = [
        *map(_value_error, validate_values(values)),
        *validate_websites(cfg, draft),
        *validate_access(cfg, draft),
    ]
    if errors:
        return cfg, False, errors
    new_cfg, restart = config_from_form(cfg, values)
    new_cfg["apps"] = [
        {
            "name": a["name"].strip(),
            "key": a["key"],
            "role": a["role"],
            **({"origin": a["origin"]} if a.get("origin") else {}),
            **({} if a.get("enabled", True) else {"enabled": False}),
        }
        for a in draft["apps"]
    ]
    for key, *_ in NO_KEY_ROWS:
        new_cfg[key] = draft[key]
    approvals = _approvals(draft.get("addon_enabled", cfg.get("addon_enabled")))
    new_cfg["addon_enabled"] = approvals
    new_cfg["roles"] = _stored_roles(draft["roles"], approvals)
    for kind, key in BLOCKED_LISTS.items():
        removed = [b["name"] for b in draft["blocked"] if b["kind"] == kind and not b["blocked"]]
        if removed:
            new_cfg[key] = [name for name in cfg.get(key) or [] if name not in removed]
    return new_cfg, restart, []


def page_draft(state: Dict[str, Any]) -> Dict[str, Any]:
    draft = {
        "values": dict(state["values"]),
        "gates": {g["key"]: g["on"] for g in state["gates"]},
        "apps": [dict(a) for a in state["apps"]],
        "roles": [{k: g[k] for k in ("id", "name", "grants")} for g in state["roles"]],
        "addon_enabled": dict(state["addon_enabled"]),
        "blocked": [dict(b) for b in state["blocked"]],
        "confirm_remote": False,
        "confirm_any_site": False,
    }
    for row in state["no_key_rows"]:
        draft[row["setting"]] = row["role"]
    return draft


def _page_html() -> str:
    from .._kiso.settings import page_html

    def read(name: str) -> str:
        return (WEB_DIR / name).read_text(encoding="utf-8")

    return page_html(css=[read("settings.css")], js=[read("settings.js")])


class SettingsBridge(Bridge):
    prefix = _PREFIX

    def __init__(
        self,
        mw: Any,
        *,
        restart: Callable[[bool], None],
        close: Optional[Callable[[], None]] = None,
        copy: Callable[[str], None],
        offer_takeover: bool = False,
    ) -> None:
        super().__init__(close=close)
        self.mw = mw
        self.offer_takeover = offer_takeover
        self.restart = restart
        self.copy = copy

    def saved(self) -> Dict[str, Any]:
        return _migrate(dict(self.mw.addonManager.getConfig(ADDON_PACKAGE) or {}))[0]

    def _status(self) -> Dict[str, Any]:
        from .dialogs import ankiconnect_status

        return ankiconnect_status(self.mw.addonManager)

    def op_state(self, _arg: Any) -> Dict[str, Any]:
        status = self._status()
        offer, self.offer_takeover = self.offer_takeover, False
        state = page_state(self.saved(), status)
        return {
            **state,
            "cfg": page_draft(state),
            "providers": providers_for_page(self.mw.addonManager.allAddons()),
            "defaults": page_state(_migrate({})[0], status),
            "offer_takeover": offer,
        }

    def op_new_key(self, _arg: Any) -> str:
        return generate_api_key()

    def op_copy(self, text: str) -> bool:
        self.copy(str(text))
        return True

    def _takeover_config(self) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
        from .dialogs import ANKICONNECT_ID, ankiconnect_import_changes

        ac = self.mw.addonManager.getConfig(ANKICONNECT_ID)
        if ac is None:
            raise ValueError("No AnkiConnect settings are available to import.")
        base = self.saved()
        return base, {**base, **ankiconnect_import_changes(base, ac, include_port=True)}, ac

    def op_takeover_preview(self, _arg: Any) -> Dict[str, Any]:
        from .config import default_app_key
        from .dialogs import ankiconnect_network_host

        base, new, ac = self._takeover_config()
        return {
            "port_from": base.get("port") or base.get("prefer_port"),
            "port": new.get("port") or new.get("prefer_port"),
            "key": "none"
            if not ac.get("apiKey")
            else "same"
            if default_app_key(new) == default_app_key(base)
            else "new",
            "new_origins": [
                o for o in new["cors_allowlist"] if o not in base.get("cors_allowlist", [])
            ],
            "enabled": self._status()["enabled"],
            "network_host": ankiconnect_network_host(base, ac),
        }

    def op_takeover(self, other_devices: Optional[bool]) -> Dict[str, Any]:
        from .dialogs import ankiconnect_network_host, let_other_devices_connect
        from .settings_dialog import save_settings

        new_key = ""
        try:
            base, new, ac = self._takeover_config()
            host = ankiconnect_network_host(base, ac)
            if host and not isinstance(other_devices, bool):
                raise ValueError("Choose who should be able to connect.")
            if host and other_devices:
                new_key = "" if ac.get("apiKey") else generate_api_key()
                new.update(let_other_devices_connect(new, host, new_key))
            save_settings(self.mw, new, disable_ankiconnect=True)
        except Exception as exc:
            return {"error": f"Could not take over from AnkiConnect: {exc}"}
        self.restart(True)
        return {"ok": True, "state": self.op_state(None), "new_key": new_key}

    def op_save(self, draft: Dict[str, Any]) -> Dict[str, Any]:
        from .settings_dialog import save_settings

        new_cfg, restart, errors = config_from_page(self.saved(), draft)
        if errors:
            return {
                "errors": [
                    {
                        "message": str(e),
                        "page": getattr(e, "page", None),
                        "field": getattr(e, "field", None),
                    }
                    for e in errors
                ]
            }
        try:
            save_settings(self.mw, new_cfg)
        except Exception as exc:
            return {
                "errors": [
                    {"message": f"Could not save settings: {exc}", "page": None, "field": None}
                ]
            }
        if restart:
            self.restart(bool(new_cfg.get("enabled", True)))
        self.dirty = False
        return {"ok": True, "cfg": self.op_state(None)["cfg"]}

    def op_requests(self, arg: Any) -> Dict[str, Any]:
        from . import request_log

        f = arg if isinstance(arg, dict) else {}
        return {
            "clients": request_log.clients(),
            "entries": request_log.recent(
                f.get("client") or None, bool(f.get("failed")), str(f.get("text") or "")
            ),
            "per_client": request_log.PER_CLIENT,
            "max_shown": request_log.MAX_SHOWN,
        }

    def op_clear_requests(self, _arg: Any) -> bool:
        from . import request_log

        request_log.clear()
        return True

    def op_server_status(self, _arg: Any) -> Dict[str, Any]:
        from ..app import server_url, start_problem
        from . import request_log
        from .config import network_address

        url = server_url()
        return {
            "running": url is not None,
            "url": url,
            "problem": start_problem(),
            "last": request_log.last(),
            "network_address": network_address(),
        }

    def op_try_again(self, _arg: Any) -> Dict[str, Any]:
        from ..app import start_server

        start_server(self.mw, announce_failure=False)
        return self.op_server_status(None)


def open_settings(mw: Any, *, offer_takeover: bool = False) -> None:
    make_dialog(mw, offer_takeover=offer_takeover).exec()


def make_dialog(mw: Any, *, offer_takeover: bool = False) -> Any:
    from aqt.qt import QApplication, QTimer

    from .._kiso.settings import make_dialog as kiso_dialog
    from .settings_dialog import _restart_server

    def restart(enabled: bool) -> None:
        QTimer.singleShot(0, lambda: _restart_server(mw, enabled=enabled))

    return kiso_dialog(
        mw,
        title="Tsunagi Settings",
        html=_page_html(),
        geom_key=_GEOM_KEY,
        size=(980, 680),
        bridge=lambda dlg, web: SettingsBridge(
            mw,
            restart=restart,
            copy=lambda text: QApplication.clipboard().setText(text),
            offer_takeover=offer_takeover,
        ),
    )
