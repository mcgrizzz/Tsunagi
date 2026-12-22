// Tsunagi settings page, on Kiso's settings shell (_kiso/web/shell.js): it owns
// the sidebar, Save and Cancel, the unsaved dots, each page's Revert and
// Restore, the close prompt and the globals used here (S, saved, draft, page,
// call, h, icon, ICONS, clone, same, changed, render, pageChanged,
// pageActions). Talks to Python only through Anki's pycmd bridge
// (adapters/settings_page.py, SettingsBridge). No build step.

const PAGES = [
  ["server", "Connection"],
  ["apps", "Apps & keys"],
  ["web", "Websites & Anki pages"],
  ["addons", "Add-ons"],
  ["roles", "Roles"],
  ["requests", "Recent requests"],
];

// Sidebar icons: 24-unit stroke paths drawn in the text colour. They support
// the labels, never replace them (aria-hidden).
Object.assign(ICONS, {
  server: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
  apps: "M14.5 9.5a4 4 0 1 1-1.2-2.8M13.3 10.7 20 17.4V20h-2.6v-2h-2v-2h-2l-.7-.7",
  web: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z",
  addons: "M5 8h3.5a2 2 0 1 1 3.5-1.5V8H19v4.5a2 2 0 1 0 0 4V20H5z",
  roles: "M4 5h16v14H4zM9 11a2 2 0 1 0 0-.01M6 16c.6-1.7 1.7-2.5 3-2.5s2.4.8 3 2.5M14 10h3M14 13h3",
  requests: "M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z",
  chevron: "M9 6l6 6-6 6",
  done: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12.5l2.7 2.7L16 9.8",
});

let editing = null;    // role id open in the role editor, or null for the list
let takeover = null;   // the AnkiConnect takeover dialog: {startup, preview, busy, done, otherDevices, newKey}
const openRows = new Set();   // open rows on Apps & keys: an app's index, or a no_key_*_role setting
const openAreas = new Set();

const link = (label, onclick, attrs) => h("button", { type: "button", class: "link", onclick, ...attrs }, label);
// Links inside the pages; the sidebar sets `page` itself (see the nav listener).
const go = (p, role) => {
  page = p; editing = role || null; changed(true); document.getElementById("main").scrollTop = 0;
};
const anyUnsaved = () => Kiso.pages.some((p) => pageChanged(p.id));
const showError = (message) => { document.getElementById("errors").textContent = message; };

// A short footer message, e.g. after a key is copied; the unsaved status comes back after it.
let noticeTimer = 0;
function notify(text) {
  changed(true);
  const status = document.getElementById("status");
  status.textContent = text;
  status.classList.remove("dirty");
  clearTimeout(noticeTimer);
  noticeTimer = setTimeout(() => changed(false), 2500);
}
function copyKey(key, button) {
  call("copy", key);
  if (button) {
    const label = button.textContent;
    if (label === "Copied") return;
    button.textContent = "Copied";
    button.classList.add("done");
    setTimeout(() => { if (button.isConnected) { button.textContent = label; button.classList.remove("done"); } }, 1500);
  }
}

// The page's state from Python, with what it edits as `cfg` (a Save answers the new `cfg` only).
function load(state) {
  S = state;
  saved = clone(state.cfg);
  draft = clone(state.cfg);
}

const serverKeys = () => S.fields.filter((f) => f.key !== "cors_allowlist").map((f) => f.key);

function sliceOf(p, d) {
  if (p === "server") return serverKeys().map((k) => d.values[k]);
  if (p === "apps") return [d.apps, S.no_key_rows.map((r) => d[r.setting])];
  if (p === "web") return [d.values.cors_allowlist, d.gates, d.blocked];
  if (p === "roles") return d.roles;
  if (p === "addons") return d.addon_enabled;
  return null;  // requests: nothing to save
}

const REVERT = {
  server: (d) => { for (const k of serverKeys()) d.values[k] = saved.values[k]; },
  apps: (d) => {
    d.apps = clone(saved.apps);
    openRows.clear();
    for (const r of S.no_key_rows) d[r.setting] = saved[r.setting];
    d.confirm_remote = false;
  },
  web: (d) => {
    d.values.cors_allowlist = saved.values.cors_allowlist;
    d.gates = clone(saved.gates);
    d.blocked = clone(saved.blocked);
  },
  roles: (d) => {
    // Keep new roles something still uses, so reverting here cannot break another page.
    const used = new Set([...d.apps.map((a) => a.role), ...S.no_key_rows.map((r) => d[r.setting])]);
    const keep = d.roles.filter((r) => used.has(r.id) && !saved.roles.some((x) => x.id === r.id));
    d.roles = clone(saved.roles).concat(keep);
  },
  addons: (d) => {
    // Approving changed roles too (see setApproval); undo that for the
    // actions whose approval goes back, and leave other role edits alone.
    const before = d.addon_enabled;
    d.addon_enabled = clone(saved.addon_enabled);
    for (const key of new Set([...Object.keys(before), ...Object.keys(saved.addon_enabled)])) {
      if (before[key] === saved.addon_enabled[key]) continue;
      const name = addonName(key);
      for (const r of d.roles) {
        const had = (saved.roles.find((x) => x.id === r.id)?.grants || []).includes(name);
        r.grants = r.grants.filter((g) => g !== name).concat(had ? [name] : []).sort();
      }
    }
  },
};

const RESTORE = {
  server: (d) => { for (const k of serverKeys()) d.values[k] = S.defaults.values[k]; },
  web: (d) => { d.values.cors_allowlist = S.defaults.values.cors_allowlist;
                for (const g of S.defaults.gates) d.gates[g.key] = g.on; },
  addons: (d) => {
    d.addon_enabled = {};
    for (const r of d.roles) r.grants = r.grants.filter((g) => !g.startsWith("addon:"));
  },
  roles: (d) => { for (const r of d.roles) { const def = defaultOf(r, d);
                                             if (def) { r.name = def.name; r.grants = def.grants; } } },
};

// The role editor's own Revert and Restore, in the look of Kiso's page actions
// (which every other page gets from pageActions). Each shows only when it would
// change something; both wait for Save. Not .head-actions: Kiso redraws that one.
function roleActions(revert, restore) {
  return h("div", { class: "role-actions" },
    revert && h("button", { type: "button", class: "quiet", id: "revertRole", onclick: () => { revert(); changed(true); },
                            title: "Undo unsaved changes on this role only. Other pages keep theirs." }, "Revert this role"),
    restore && h("button", { type: "button", class: "quiet", id: "resetRole", onclick: () => { restore(); changed(true); },
                             title: "Back to the defaults for this role only. Nothing changes until Save." }, "Restore this role's defaults"));
}

function header(title, lead, button) {
  return h("header", { class: "page-head" + (button ? " has-button" : "") },
    h("div", {}, h("h1", {}, title), lead && h("p", { class: "lead" }, lead)),
    pageActions(), button);
}

const field = (key) => S.fields.find((f) => f.key === key);
const setNum = (obj, key) => (e) => { const n = Number(e.target.value); obj[key] = Number.isInteger(n) ? n : e.target.value; };

// data-field: where a Save error naming this setting puts the focus (Kiso's save()).
function input(f) {
  const v = draft.values[f.key];
  const set = (x) => { draft.values[f.key] = x; };
  const at = { id: f.key, "data-field": f.key };
  if (f.kind === "bool") return h("input", { type: "checkbox", ...at, checked: v, onchange: (e) => set(e.target.checked) });
  if (f.kind === "int" || f.kind === "mib") {
    return h("span", { class: "unit" }, h("input", { type: "number", ...at, min: f.minimum, max: f.maximum,
      value: v, oninput: setNum(draft.values, f.key) }), f.kind === "mib" ? "MiB" : "");
  }
  if (f.kind === "choice") {
    return h("select", { ...at, onchange: (e) => set(e.target.value) },
             f.choices.map((c) => h("option", { value: c, selected: c === v }, c)));
  }
  if (f.kind === "cors_list") return h("textarea", { ...at, spellcheck: "false", value: v, oninput: (e) => set(e.target.value) });
  return h("input", { type: "text", ...at, spellcheck: "false", value: v, oninput: (e) => set(e.target.value) });
}

function row(label, control, help, forId) {
  return h("div", { class: "row" }, h("label", { for: forId }, label),
           h("div", {}, control, help && h("div", { class: "help" }, help)));
}

const roleById = (id) => draft.roles.find((r) => r.id === id);
const roleName = (id) => (roleById(id) || { name: id + " (missing)" }).name;
function reach({ grants }, enabled = draft.addon_enabled) {
  const has = (name) => grants.includes(name) || grants.includes(name.split(":")[0]);
  const namesIn = (area) => S.catalog.find((a) => a.area === area).names;
  const nouns = (area) => namesIn(area).filter((n) => has(n.name)).map((n) => n.noun);
  const whole = (area) => namesIn(area).every((n) => has(n.name));
  const changes = nouns("write");
  const actions = Object.entries(enabled).filter(([key]) => has("addon:" + key)).map(([, impact]) => impact);
  return {
    has, changes, actions, sees: nouns("read"), seesAll: whole("read"), changesAll: whole("write"),
    // Review history can only be added to.
    deletes: changes.filter((noun) => noun !== "review history"),
    looksOnly: !changes.length && !actions.length && !["gui", "manage", "memory_state"].some(has),
  };
}
const listed = (words) => words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words.at(-1)}` : words[0];

// The same sentence as role_sentence in adapters/settings_page.py, for a role not saved yet.
function roleSentence(role, enabled) {
  const { has, sees, seesAll, changes, changesAll, deletes, actions, looksOnly } = reach(role, enabled);
  const more = [["gui", "open Anki's windows"], ["sync", "sync"], ["manage", "import and export decks"],
                ["manage", "switch profile"], ["manage", "close Anki"]].filter(([g]) => has(g)).map(([, what]) => what);
  const said = seesAll && changesAll ? ["Can see, change and delete everything in your collection."] : [
    sees.length && `Can see ${seesAll ? "your whole collection" : listed(sees)}.`,
    changesAll ? "Can change and delete everything in your collection."
      : deletes.length && `Can change and delete ${listed(deletes)}.`,
    !changesAll && changes.length > deletes.length && "Can add to your review history.",
  ].filter(Boolean);
  if (more.length) said.push(`Can ${listed(more)}.`);
  if (has("local_files")) said.push("Can read any file you can open" + (has("manage") ? " and save over your files." : "."));
  if (has("memory_state")) said.push("Can overwrite FSRS memory.");
  if (actions.length) said.push(`Can run add-on actions${actions.includes("destructive") ? ", including destructive ones" : ""}.`);
  if (!said.length) return "Can't do anything.";
  if (looksOnly) said.push("Can't change or delete anything.");
  return said.join(" ");
}

// A role in a few words, for a closed row. Roles that fit none of them get the full sentence, cut to two lines.
function roleShort(role) {
  if (!role) return "This role no longer exists";
  if (!role.grants.length) return "Can't connect";
  const { has, sees, seesAll, changesAll, deletes, looksOnly } = reach(role);
  if (S.catalog.every((a) => role.grants.includes(a.area))) return "Can do everything, including with your files";
  const files = has("local_files") ? ", and use your files" : "";
  if (seesAll && changesAll) return "Can see, change and delete everything" + files;
  if (looksOnly && sees.length) return "Can only look" + files;
  const few = (words) => words.length > 2 ? "some things" : listed(words);
  if (sees.length && deletes.length)
    return `Can see ${seesAll ? "everything" : few(sees)}, change ${changesAll ? "everything" : few(deletes)}${files}`;
  return roleSentence(role);
}

// [allowed, text] pairs. `fromHere`: requests with this role can come from this computer.
function roleAbilities(role, fromHere = true) {
  const { has, sees, seesAll, changes, changesAll, deletes, actions } = reach(role);
  const windows = [has("gui") && "open Anki's windows", has("sync") && "sync"].filter(Boolean);
  const capital = (text) => text[0].toUpperCase() + text.slice(1);
  return [
    [sees.length, seesAll ? "See everything in your collection" : sees.length ? "See " + listed(sees) : "See your collection"],
    [changes.length, changesAll ? "Change and delete everything" : deletes.length ? "Change and delete " + listed(deletes)
      : changes.length ? "Add to your review history" : "Change or delete anything"],
    [has("manage"), "Import and export decks, close Anki"],
    [windows.length, capital(listed(windows.length ? windows : ["open Anki's windows", "sync"]))],
    // Any role that allows something gives a program on this computer its files too.
    [has("local_files"), has("local_files") || !role.grants.length || !fromHere ? "Use your files"
      : "Use your files, unless it's a program on this computer"],
    [has("memory_state"), "Overwrite FSRS memory"],
    Object.keys(draft.addon_enabled).length > 0 &&
      [actions.length, "Run add-on actions" + (actions.includes("destructive") ? ", including destructive ones" : "")],
  ].filter(Boolean);
}
const areaNames = (area) => namesOf(area).map((n) => n.name);
const sameGrants = (a, b) => [...a].sort().join() === [...b].sort().join();
const sameRole = (a, b) => a.name === b.name && sameGrants(a.grants, b.grants);

const addonName = (key) => "addon:" + key;
const allActions = () => S.providers.flatMap((p) => p.actions.map((a) => ({ ...a, provider: p.title })));
const approved = (a, d = draft) => d.addon_enabled[a.key] === a.impact;

// A built-in role's defaults. Default also has every action approved as
// undoable, like the server's Settings.role, so approving keeps it unedited.
function defaultOf(r, d = draft) {
  const def = S.roles.find((x) => x.id === r.id)?.default;
  if (!def) return null;
  const extra = r.id !== "default" ? [] : Object.entries(d.addon_enabled)
    .filter(([, impact]) => impact === "undoable").map(([key]) => addonName(key));
  return { name: def.name, grants: [...new Set(def.grants.concat(extra))].sort() };
}

// Approving an undoable action also allows it for Default; destructive ones are
// only in Everything until a role adds them. Withdrawing removes it everywhere.
function setApproval(a, on) {
  const name = addonName(a.key);
  if (on) {
    draft.addon_enabled[a.key] = a.impact;
    const dflt = roleById("default");
    if (a.impact === "undoable" && dflt && !dflt.grants.includes(name)) dflt.grants = [...dflt.grants, name].sort();
  } else {
    delete draft.addon_enabled[a.key];
    for (const r of draft.roles) r.grants = r.grants.filter((g) => g !== name);
  }
}

// The role editor's parts of an area. For add-ons: the approved actions.
function namesOf(area) {
  if (area.area !== "addon") return area.names;
  return allActions().filter((a) => a.impact !== "read" && approved(a))
    .map((a) => ({ name: addonName(a.key), label: a.title, group: a.provider, destructive: a.impact === "destructive" }));
}

const allows = (r, name) => r.grants.includes(name) || r.grants.includes(name.split(":")[0]);
const rowId = (a) => "act_" + a.key.replace("/", "__");
const permId = (a) => "perm_" + addonName(a.key);

// Role names as links to that role's add-on permissions, the action highlighted.
// Add-on text can be any length: long descriptions start folded to two lines,
// with a visible control for the rest. Nothing is cut without one.
const LONG_DESCRIPTION = 200;
const openDescriptions = new Set();
function description(a) {
  if (!a.description) return null;
  const long = a.description.length > LONG_DESCRIPTION;
  const open = openDescriptions.has(a.key);
  return h("div", { class: "desc action-desc" },
    h("div", { class: long && !open ? "folded" : null }, a.description),
    long && link(open ? "Show less" : "Show full description",
                 () => { open ? openDescriptions.delete(a.key) : openDescriptions.add(a.key); changed(true); },
                 { "aria-expanded": String(open), class: "link fold" }));
}

// One action, two table rows: the switch and the name keep their places on
// every row; the add-on's description wraps on the line below. Which roles may
// run it is shown in Roles, not here.
function actionRows(a, shared) {
  const read = a.impact === "read";
  const on = read || approved(a);
  const relabelled = !read && !approved(a) && a.key in draft.addon_enabled;
  const id = "approve_" + a.key.replace("/", "__");
  return [
    h("tr", { class: "action " + a.impact, id: rowId(a), "data-action": a.key },
      h("td", { class: "approve" },
        h("input", { type: "checkbox", id, checked: on, disabled: read, "aria-label": "Enable " + a.title,
                     title: read ? "Reading is always enabled; the app's role decides" : null,
                     onchange: (e) => { setApproval(a, e.target.checked); changed(true); } })),
      h("td", { class: "name" }, h("label", { for: id }, a.title),
        a.impact === "destructive" && h("span", { class: "tag danger" }, "Destructive"),
        a.backup && h("span", { class: "tag" }, "Backs up first"),
        !shared.ui && a.shows_ui && h("span", { class: "tag" }, "Shows windows here"))),
    h("tr", { class: "action-more " + a.impact }, h("td", {}), h("td", {},
      description(a),
      relabelled && h("div", { class: "desc warn-text" }, "The add-on changed this action since you enabled it. Enable it again."))),
  ];
}

function providerCard(p) {
  const acts = p.actions.filter((a) => a.impact !== "read");
  const reads = p.actions.filter((a) => a.impact === "read");
  const ready = acts.filter((a) => a.impact === "undoable" && !approved(a));
  // Said once under the heading when every action shares it, not on each row.
  const shared = { ui: acts.length > 0 && acts.every((a) => a.shows_ui),
                   undoable: acts.length > 0 && acts.every((a) => a.impact === "undoable") };
  const notes = [shared.undoable && `All ${acts.length} change your collection.`,
                 shared.ui && "They show a progress window or message on this computer while running."].filter(Boolean);
  const section = (label) => h("tr", { class: "section" }, h("td", { colspan: 2 }, label));
  return h("section", { class: "card flush addon", "data-provider": p.id },
    h("div", { class: "addon-head" },
      h("h2", {}, p.title),
      acts.length > 0 && h("span", { class: "muted small count" }, `${acts.filter((a) => approved(a)).length} of ${acts.length} enabled`),
      ready.length > 0 && h("button", { type: "button", class: "quiet", "data-approve-all": p.id,
        title: "Enable every action here except destructive ones, which you enable one by one.",
        onclick: () => { ready.forEach((a) => setApproval(a, true)); changed(true); } }, "Enable all")),
    h("div", { class: "addon-status desc" },
      p.unsupported ? h("span", { class: "warn-text" }, "Unavailable: " + p.unsupported + ". Its actions cannot run.")
                    : acts.some((a) => approved(a)) || !acts.length ? "Installed."
                    : "Installed. Its actions can't run until you enable them.",
      notes.length ? " " + notes.join(" ") : ""),
    h("table", { class: "table actions" },
      h("colgroup", {}, h("col", { class: "c-approve" }), h("col", {})),
      h("thead", {}, h("tr", {}, h("th", {}, "Enabled"), h("th", {}, "Action"))),
      h("tbody", {},
        acts.map((a) => actionRows(a, shared)),
        reads.length > 0 && [section("Reading data: always enabled"), reads.map((a) => actionRows(a, shared))])));
}

function areaState(role, area) {
  if (role.grants.includes(area.area)) return { level: "all", count: namesOf(area).length, some: [], whole: true };
  const some = areaNames(area).filter((n) => role.grants.includes(n));
  // Add-ons: allowing every action enabled now is "all". It is not the whole
  // area, which would also cover actions enabled later (Everything has that).
  const all = area.area === "addon" && some.length > 0 && some.length === areaNames(area).length;
  return { level: all ? "all" : some.length ? "some" : "none", count: some.length, some };
}

// One cell per area: filled = all of it, half = some, empty = none.
function strip(role) {
  return h("span", { class: "strip", "aria-hidden": "true" }, S.catalog.map((area) => {
    const st = areaState(role, area);
    const what = st.level === "all" ? "all" : st.level === "some" ? `${st.count} of ${namesOf(area).length}` : "none";
    return h("i", { class: st.level, title: `${area.label}: ${what}` });
  }));
}

function summary(role) {
  const states = S.catalog.map((area) => [area, areaState(role, area)]);
  if (states.every(([, st]) => st.level === "all")) return "Everything";
  const parts = states.filter(([, st]) => st.level !== "none").map(([area, st]) =>
    st.level === "all" ? area.short : `${area.short} (${st.count}/${namesOf(area).length})`);
  return parts.length ? parts.join(", ") : "Nothing";
}

// Opens a row on Apps & keys, by app index or no_key_*_role setting, and goes to it.
function showRow(at) {
  openRows.add(at);
  go("apps");
  document.getElementById("row_" + at)?.scrollIntoView({ block: "nearest" });
}

function usersOf(id) {
  return draft.apps.map((a, i) => ({ label: a.name || "(unnamed app)", at: i, role: a.role }))
    .concat(S.no_key_rows.map((r) => ({ label: "Without a key, " + r.label.toLowerCase(), at: r.setting, role: draft[r.setting] })))
    .filter((u) => u.role === id);
}

// A redraw replaces every control, so the one in use needs its focus back.
function redraw(id) {
  changed(true);
  document.getElementById(id)?.focus();
}

function accessRow({ at, name, sub, roleId, on = true, first, last, panel }) {
  const open = openRows.has(at);
  const role = roleById(roleId);
  const id = "open_" + at;
  const toggle = () => { open ? openRows.delete(at) : openRows.add(at); redraw(id); };
  const short = on ? roleShort(role) : "Turned off";
  return h("div", { class: "access-row" + (on ? "" : " off"), id: "row_" + at },
    h("div", { class: "access-line", onclick: (e) => { if (!e.target.closest("button, input")) toggle(); } },
      first,
      h("div", { class: "who" }, h("b", { title: name }, name), sub && h("div", { class: "sub" }, sub)),
      h("div", { class: "what" }, h("div", { title: roleName(roleId) }, roleName(roleId)),
        h("div", { class: "sub" + (on && role?.grants.includes("local_files") ? " warn-text" : ""), title: short }, short)),
      h("div", { class: "end" }, !open && last),
      h("button", { type: "button", class: "disclosure", id, onclick: toggle, "aria-expanded": String(open),
                    "aria-label": (open ? "Close " : "Open ") + name }, icon("chevron"))),
    open && h("div", { class: "access-panel" }, panel()));
}

function roleRows(at, roleId, setRole, own) {
  const role = roleById(roleId);
  const id = "role_" + at;
  const isApp = typeof at === "number";
  const others = usersOf(roleId).filter((u) => u.at !== at);
  const apps = others.filter((u) => typeof u.at === "number").length;
  const sharers = [apps && `${apps} ${isApp ? "other " : ""}app${apps > 1 ? "s" : ""}`,
                   apps < others.length && (isApp ? "tools without a key" : "other tools without a key")].filter(Boolean);
  const verb = apps === 1 && sharers.length === 1 ? "uses" : "use";
  const shared = role?.grants.length > 0 && sharers.length > 0;
  return [
    row("Role", h("span", { class: "role-pick" }, h("select", { id, onchange: (e) => { setRole(e.target.value); redraw(id); } },
        draft.roles.map((r) => h("option", { value: r.id, selected: r.id === roleId }, r.name)),
        role ? null : h("option", { value: roleId, selected: true }, roleId + " (missing)")),
      role && link(roleId === "none" ? "View role" : "Edit role", () => go("roles", roleId))),
      shared && [`${listed(sharers).replace(/^./, (c) => c.toUpperCase())} ${verb} this role. `,
        link(own.label, () => addRole(own.name, role.grants, setRole))], id),
    role && row("It can", h("ul", { class: "can" }, roleAbilities(role, at !== "no_key_remote_role").map(([can, text]) =>
      h("li", { class: can ? null : "no" }, h("span", { class: "sr-only" }, can ? "Yes: " : "No: "), text)))),
  ];
}

function keyNote(app) {
  if (!saved.apps.some((a) => a.key === app.key)) return "This key works once you save.";
  return app.origin ? "The website already has this key. If you replace it, the website has to ask for access again."
    : "Paste it into the tool's \"API key\" setting.";
}

function appRow(app, i) {
  const name = app.name || "(unnamed app)";
  const note = h("div", { class: "help" }, keyNote(app));
  const nameId = "appName_" + i, keyId = "appKey_" + i, onId = "appOn_" + i;
  return accessRow({
    at: i, name, sub: app.origin && "Website", roleId: app.role, on: app.enabled,
    first: h("input", { type: "checkbox", id: onId, class: "app-on", checked: app.enabled, "aria-label": name + " is on",
      title: app.enabled ? "On. Untick to turn this app off: requests with its key are refused until you turn it back on"
        : "Off: requests with this key are refused. Tick to turn it back on",
      onchange: (e) => { app.enabled = e.target.checked; redraw(onId); } }),
    last: app.key && link("Copy key", (e) => copyKey(app.key, e.currentTarget), { "aria-label": "Copy the key of " + name }),
    panel: () => [
      row("Name", h("input", { type: "text", id: nameId, class: "app-name", value: app.name, "data-field": "app-name-" + i,
        oninput: (e) => {
          app.name = e.target.value;
          document.querySelector(`#row_${i} .who b`).textContent = app.name || "(unnamed app)";
        } }), null, nameId),
      app.origin && row("Website", app.origin, "It asked for access and you allowed it. It can connect only with this key, while this app is on."),
      roleRows(i, app.role, (v) => { app.role = v; }, { label: "Give this app its own", name }),
      row("Key", h("span", { class: "key-line" },
        h("input", { type: "text", id: keyId, class: "key", spellcheck: "false", "data-field": "app-key-" + i, value: app.key,
                     oninput: (e) => { app.key = e.target.value; note.textContent = keyNote(app); } }),
        link("Copy", (e) => copyKey(app.key, e.currentTarget), { "aria-label": "Copy the key" }),
        link("Replace", async () => {
          app.key = await call("new_key");
          copyKey(app.key);
          notify("New key copied. It works once you save; until then the old key stays active.");
          document.getElementById("replaceKey_" + i)?.focus();
        }, { id: "replaceKey_" + i, title: "Replace with a new random key and copy it. The old key stops working after Save." })), note, keyId),
      h("div", { class: "row" }, h("span"), h("button", { type: "button", class: "quiet danger", onclick: () => {
        draft.apps.splice(i, 1);
        openRows.clear();
        redraw("addApp");
      } }, "Remove app")),
    ],
  });
}

function noKeyRow(r) {
  return accessRow({
    at: r.setting, name: r.label, sub: r.who, roleId: draft[r.setting],
    panel: () => [
      h("p", { class: "help" }, r.help),
      roleRows(r.setting, draft[r.setting], (v) => { draft[r.setting] = v; draft.confirm_remote = false; },
               { label: "Give these tools their own", name: "Without a key" }),
    ],
  });
}

async function addApp() {
  const key = await call("new_key");
  let n = draft.apps.length + 1;
  while (draft.apps.some((a) => a.name === "New app " + n)) n++;
  const i = draft.apps.push({ name: "New app " + n, key, role: "default", enabled: true }) - 1;
  openRows.add(i);
  copyKey(key);
  notify("New app added and its key copied. The key works once you save.");
  document.getElementById("appName_" + i).select();
}

// The two questions people open a role for, answered from what it allows now.
function roleAnswers(role) {
  const { has, changesAll, deletes, actions } = reach(role);
  const removes = deletes.map((noun) => noun === "notes" ? "notes and their cards" : noun);
  if (actions.includes("destructive")) removes.push("whatever destructive add-on actions remove");
  const saves = has("manage") ? ", and save over them with Export" : "";
  return [
    ["Can it delete things?", changesAll ? "Yes: notes, cards, decks and everything else"
      : removes.length ? "Yes: " + removes.join(", ") : "No"],
    ["Can it use your files?", has("local_files") ? `Yes, read any file you can open${saves}`
      : role.grants.length ? "Programs on this computer: yes. Websites, extensions and other devices: no." : "No"],
  ];
}

function freeRoleName(name) {
  let n = 1, free = name;
  while (draft.roles.some((r) => r.name.trim() === free)) free = `${name} ${++n}`;
  return free;
}

// `give` hands the new role to an app before its page opens.
function addRole(name, grants, give) {
  let n = 1;
  while (roleById("custom_" + n)) n++;
  const id = "custom_" + n;
  draft.roles.push({ id, name: freeRoleName(name), grants: [...grants] });
  if (give) give(id);
  go("roles", id);
  document.getElementById("roleName").select();
}

const ANY_HOST = ["0.0.0.0", "::"];
const isLoopback = (host) => /^(127\.|localhost$|::1$)/.test(host.trim());
const opensToDevices = () => isLoopback(saved.values.host) && !isLoopback(draft.values.host);
const devicesNeedKey = () => !roleById(draft.no_key_remote_role)?.grants.length;

function whoCanConnect() {
  const reaches = (host) => isLoopback(host) ? "here" : ANY_HOST.includes(host.trim()) ? "all" : "one";
  const [now, before] = [draft.values.host, saved.values.host];
  const picked = now.trim() ? reaches(now) : null;
  const single = [now, before].find((host) => host.trim() && reaches(host) === "one");
  const option = (reach, host, title, help) => {
    const id = "who_" + reach;
    return h("label", {},
      h("input", { type: "radio", name: "whoCan", id, checked: picked === reach, onchange: () => {
        draft.values.host = reaches(before) === reach ? before : host;
        draft.confirm_remote = false;
        changed(true);
        document.getElementById(id).focus();
      } }),
      h("div", {}, title, help && h("div", { class: "help" }, help)));
  };
  return h("div", { id: "whoCan", class: "choice", role: "radiogroup", "aria-label": "Who can connect", "data-picked": picked },
    option("here", "127.0.0.1", "Only this computer"),
    option("all", "0.0.0.0", "This computer and other devices",
      (devicesNeedKey() ? "Each device needs a key. " : "") + "The connection isn't encrypted, so use this only on a network you trust."),
    single && option("one", single, `Only through ${single.trim()}`, "The Host set under Advanced."));
}

function remoteWarning() {
  const role = roleById(draft.no_key_remote_role) || { grants: [] };
  return h("div", { class: "warn" },
    h("div", { class: "check" },
      h("input", { type: "checkbox", id: "confirmRemote", "data-field": "confirmRemote", checked: draft.confirm_remote,
                   onchange: (e) => { draft.confirm_remote = e.target.checked; } }),
      h("label", { for: "confirmRemote" }, "I understand that this goes for every device that can reach this computer's port, without a key: ",
        h("b", {}, roleSentence(role)))),
    role.grants.includes("write") &&
      h("div", { class: "help" }, `If the tool only looks things up, choose ${roleName("read_only")} instead.`));
}
// Other devices may already have a role without a key, which starts to matter once they can connect.
const openedWarning = () => h("div", { id: "openedWarning" }, opensToDevices() && !devicesNeedKey() && remoteWarning());

const listsAnySite = (d) => d.values.cors_allowlist.split("\n").some((line) => line.trim() === "*");
function anySiteWarning() {
  if (!listsAnySite(draft)) return h("div", { id: "anySite", hidden: true });
  const role = roleById(draft.no_key_local_role);
  const can = h("b", {}, role?.grants.length ? roleSentence(role)
    : "Nothing for now, because tools without a key on this computer have No access.");
  return h("div", { id: "anySite", class: "warn" }, listsAnySite(saved)
    ? ["* lets every website you open use Anki without asking you: ", can]
    : h("div", { class: "check" },
        h("input", { type: "checkbox", id: "confirmAnySite", "data-field": "confirmAnySite", checked: draft.confirm_any_site,
                     onchange: (e) => { draft.confirm_any_site = e.target.checked; } }),
        h("label", { for: "confirmAnySite" }, "I understand that * lets every website I open use Anki without asking me: ", can)));
}

function blockedCard() {
  const blocked = draft.blocked.filter((b) => b.blocked);
  return blocked.length > 0 && h("section", { class: "card flush", id: "blocked" },
    h("div", { class: "card-head" }, h("h2", {}, "Blocked"),
      h("div", { class: "help" }, "You chose \"Don't ask again\" for these, so they're refused when they ask to use Anki. " +
        "Remove one to let it ask.")),
    h("table", { class: "table" }, h("tbody", {}, blocked.map((b) =>
      h("tr", {}, h("td", {}, b.name, b.kind === "program" && h("span", { class: "tag" }, "Program")),
        h("td", { class: "end" }, link("Remove", () => { b.blocked = false; changed(true); }, { "aria-label": "Remove " + b.name })))))));
}

const userLinks = (users) => users.map((u, i) => [i ? ", " : "", link(u.label, () => showRow(u.at))]);

const PAGE = {
  server() {
    // One port: a set `port` wins over `prefer_port`, and neither falls back to
    // another port, so the page edits both together.
    const setPort = (e) => {
      for (const key of ["port", "prefer_port"]) setNum(draft.values, key)(e);
      if (portOf(draft) === portOf(saved)) Object.assign(draft.values, { port: saved.values.port, prefer_port: saved.values.prefer_port });
    };
    const ac = S.ankiconnect;
    return [
      header("Connection", "How your tools reach Anki."),
      startProblemBox(),
      connectCard(),
      h("section", { class: "card" },
        h("div", { class: "check" }, input(field("enabled")),
          h("label", { for: "enabled" }, h("b", {}, "Let tools connect to Anki"),
            h("span", { class: "help inline" }, " When off, no tool can connect."))),
        row("Who can connect", whoCanConnect()),
        openedWarning(),
        row("Port", h("input", { type: "number", id: "port", "data-field": "port", min: 1, max: 65535, value: portOf(draft), oninput: setPort }),
          "The last part of the address. If you change it, change it in your tools too.", "port"),
        ac.installed && !canTakeOver() &&
          row("AnkiConnect", h("span", { id: "ankiconnectStatus" }, `Turned off. Tsunagi took over on ${ac.history}.`))),
      h("section", { class: "card" },
        disclosure("advanced", "Advanced: host, other host names, redrawing, limits and logging", [
          row("Host", input(field("host")), "The address Tsunagi listens on. Who can connect sets it: 127.0.0.1 for this computer only, " +
            "0.0.0.0 for other devices too. With one of this computer's own addresses, tools can connect only through that one.", "host"),
          row("Other host names", input(field("allowed_hosts")),
            "Names this computer is reached by through a proxy on it, such as Tailscale Serve (pc.tailnet.ts.net). " +
            "One per line, without http:// or a port. Requests through a proxy count as other devices.", "allowed_hosts"),
          h("div", { class: "check" }, input(field("defer_unseen_redraws")),
            h("label", { for: "defer_unseen_redraws" }, h("b", {}, "Skip redrawing Anki while it's out of sight"),
              h("div", { class: "help" }, "While Anki is minimized or behind other windows, a change an app makes " +
                "marks the deck list out of date instead of redrawing it, and Anki redraws it when you come back. " +
                "Off: Anki redraws after every change, as it does without Tsunagi."))),
          S.fields.filter((f) => f.section === "Advanced").map((f) => row(f.label, input(f), f.tooltip, f.key)),
        ])),
    ];
  },

  apps() {
    const restoreNoKey = S.defaults.no_key_rows.some((r) => draft[r.setting] !== r.role);
    return [
      header("Apps & keys", "Which tools can use Anki, and what each may do.",
        h("button", { type: "button", id: "addApp", onclick: addApp }, "Add app")),
      h("section", { class: "card flush access" }, draft.apps.length ? draft.apps.map(appRow)
        : h("p", { class: "empty" }, "No apps yet. Tools on this computer work without a key; add an app to give " +
            "one its own role, or to connect from another device.")),
      h("div", { class: "section-head" },
        h("div", {}, h("h2", {}, "Tools without a key"),
          h("p", { class: "lead" }, "Most tools, like Yomitan, connect without one. An app you turn off can still get in this way.")),
        restoreNoKey && h("button", { type: "button", class: "quiet", id: "restoreNoKey",
          title: "Back to the default roles for tools without a key. Nothing changes until Save.",
          onclick: () => {
            for (const r of S.defaults.no_key_rows) draft[r.setting] = r.role;
            draft.confirm_remote = false;
            changed(true);
          } }, "Restore defaults")),
      h("section", { class: "card flush access" }, S.no_key_rows.map(noKeyRow)),
      draft.no_key_remote_role !== "none" && (draft.no_key_remote_role !== saved.no_key_remote_role || opensToDevices()) &&
        remoteWarning(),
    ];
  },

  web() {
    return [
      header("Websites & Anki pages", "Which web pages can use Anki. Tools outside a browser aren't affected."),
      h("section", { class: "card" },
        h("h2", {}, h("label", { for: "cors_allowlist" }, field("cors_allowlist").label)),
        input(field("cors_allowlist")),
        h("div", { class: "help" }, "One address per line, such as https://app.asbplayer.dev. " +
          "Keep http://localhost: browser extensions such as Yomitan need it."),
        anySiteWarning()),
      blockedCard(),
      h("section", { class: "card" },
        h("h2", {}, "Anki's own pages"),
        S.gates.map((g) => h("div", { class: "check" },
          h("input", { type: "checkbox", id: "gate_" + g.key, checked: draft.gates[g.key],
                       onchange: (e) => { draft.gates[g.key] = e.target.checked; } }),
          h("label", { for: "gate_" + g.key }, h("b", {}, g.label), h("div", { class: "help" }, g.tooltip))))),
    ];
  },

  addons() {
    const known = new Set(allActions().map((a) => a.key));
    const orphans = Object.keys(draft.addon_enabled).filter((k) => !known.has(k));
    return [
      header("Add-ons", "Actions your add-ons offer to apps."),
      h("p", { class: "rule" }, "An app can run an action only if it is enabled here and the app's role allows it. " +
        "Enabling an action also allows it for the Default role, unless it is marked Destructive."),
      S.providers.length ? S.providers.map(providerCard)
        : h("section", { class: "card" }, h("p", { class: "empty" }, "No add-on offers actions.")),
      orphans.length > 0 && h("p", { class: "help", id: "orphanApprovals" },
        `${orphans.length} enabled action${orphans.length === 1 ? " is" : "s are"} kept for add-ons that offer no actions right now ` +
        "(not installed, or Tsunagi's server is off). Restore defaults clears them."),
    ];
  },

  roles() {
    if (editing && roleById(editing)) return roleEditor(roleById(editing));
    return [
      header("Roles", "A role is a set of permissions. Each app has one, and so do tools without a key."),
      h("section", { class: "card flush" },
        h("table", { class: "table roles" },
          h("thead", {}, h("tr", {}, h("th", {}, "Role"), h("th", {}, "Allows"), h("th", {}, "Used by"), h("th", {}))),
          h("tbody", {}, draft.roles.map((r) => {
            const def = defaultOf(r);
            const edited = def && !sameRole(def, r);
            const users = usersOf(r.id);
            return h("tr", { "data-role": r.id },
              h("td", {}, h("b", {}, r.name), def ? h("span", { class: "tag" }, edited ? "Built-in, edited" : "Built-in") : null),
              h("td", { class: "summary" }, strip(r), h("div", {}, summary(r))),
              h("td", { class: "users" }, users.length ? users.map((u) => link(u.label, () => showRow(u.at)))
                                                        : h("span", { class: "muted" }, "Not used")),
              h("td", { class: "end" }, link(r.id === "none" ? "View" : "Edit", () => go("roles", r.id), { "data-edit": r.id })));
          }))),
        h("div", { class: "card-foot" },
          h("button", { type: "button", id: "newRole", onclick: () => addRole("New role", ["read"]) }, "New role"))),
    ];
  },

  requests() {
    return [
      header("Recent requests", "What your tools asked for since Anki started, and why any of it was refused. " +
             "Kept in memory only, without keys."),
      h("div", { id: "requestsBody" }, requestsBody()),
    ];
  },
};

let requests = null;  // {clients, entries, per_client, max_shown} from the log, while that page is open
const requestFilter = { client: "", failed: false, text: "" };

const clockTime = (t) => new Date(t * 1000).toLocaleTimeString();
const RESULTS = { ok: "OK", refused: "Refused", error: "Error" };
function clientLabel(c) {
  const alike = c.kind === "extension" && requests.clients.filter((x) => x.kind === c.kind).length > 1;
  return alike ? `${c.label} (${c.id.split("://")[1].slice(0, 6)}…)` : c.label;
}

// A link to the setting that refused a request, if one did.
function fixFor(e) {
  switch (e.refused === "site_key" && e.app_off ? "off" : e.refused) {
    case "role":
      if (e.role !== "none") return roleById(e.role) && link("Open role", () => go("roles", e.role));
      // falls through: No access can't be edited, so the app needs another role
    case "off": {
      const at = draft.apps.findIndex((a) => a.name === e.app);
      return at >= 0 && link("Open app", () => showRow(at));
    }
    case "key": case "site_key": return link("Open Apps & keys", () => go("apps"));
    case "asked": if (!draft.blocked.some((b) => b.blocked && b.name === e.origin)) return null;
      // falls through: the page lists it
    case "site": case "site_scheme": case "anki_page": return link("Open Websites & Anki pages", () => go("web"));
    case "host": return link("Open Connection", () => {
      sections.set("advanced", true);
      go("server");
      document.getElementById("allowed_hosts").focus();
    });
  }
  return null;
}

function clientsCard() {
  const pick = (id) => { requestFilter.client = requestFilter.client === id ? "" : id; refreshRequests(); };
  return h("section", { class: "card flush" },
    h("table", { class: "table clients" },
      h("thead", {}, h("tr", {}, h("th", {}, "Tool"), h("th", { class: "num" }, "Requests"),
                        h("th", { class: "num" }, "Failed"), h("th", { class: "num" }, "Last seen"))),
      h("tbody", {}, requests.clients.map((c) =>
        h("tr", { class: "client" + (c.id === requestFilter.client ? " picked" : ""), "data-client": c.id },
          h("td", {}, link(clientLabel(c), () => pick(c.id), { title: c.id === requestFilter.client ? "Show every tool" : "Show only this tool" }),
            (c.kind === "website" || c.kind === "extension") && h("span", { class: "tag" }, "no key")),
          h("td", { class: "num" }, String(c.requests)),
          h("td", { class: "num" + (c.failed ? " warn-text" : "") }, String(c.failed)),
          h("td", { class: "num muted" }, clockTime(c.last)))))));
}

function requestFilters() {
  return h("div", { class: "filters" },
    h("select", { id: "requestClient", "aria-label": "Tool",
                  onchange: (e) => { requestFilter.client = e.target.value; refreshRequests(); } },
      h("option", { value: "" }, "All tools"),
      requests.clients.map((c) => h("option", { value: c.id, selected: c.id === requestFilter.client }, clientLabel(c)))),
    h("label", { class: "check" }, h("input", { type: "checkbox", id: "requestFailed", checked: requestFilter.failed,
      onchange: (e) => { requestFilter.failed = e.target.checked; refreshRequests(); } }), " Failed only"),
    h("input", { type: "search", id: "requestText", placeholder: "Search", "aria-label": "Search requests",
                 value: requestFilter.text, oninput: (e) => { requestFilter.text = e.target.value; refreshRequests(); } }),
    h("button", { type: "button", id: "clearRequests", class: "push-end", title: "Forget every request and total, for all tools", disabled: !requests.clients.length,
                  onclick: async () => { await call("clear_requests"); requestFilter.client = ""; await refreshRequests(); } }, "Clear log"));
}

function requestRows() {
  const byId = new Map(requests.clients.map((c) => [c.id, c]));
  return requests.entries.map((e) => {
    const client = byId.get(e.client);
    if (!client) return [];  // arrived after the clients were listed; the next refresh has it
    const from = client.kind === "app" && /^https?:/.test(e.origin) && new URL(e.origin).host;
    return [
      h("tr", { class: "request" + (e.result === "ok" ? "" : " failed") },
        h("td", { class: "muted nowrap" }, clockTime(e.time)),
        h("td", { class: "tool", title: e.origin }, clientLabel(client),
          from && from !== client.label && h("span", { class: "muted" }, ` from ${from}`)),
        h("td", { class: "what" }, e.action || e.method + " " + e.path),
        h("td", { class: "status", title: `HTTP ${e.status}, ${e.ms === null ? "still open" : e.ms + " ms"}` }, RESULTS[e.result])),
      e.reason && h("tr", { class: "request-more" }, h("td", {}), h("td", { colspan: 3 }, e.reason, " ", fixFor(e))),
    ];
  });
}

function requestsBody() {
  if (!requests) return [h("section", { class: "card" }, h("p", { class: "empty" }, "Loading…"))];
  if (!requests.clients.length) return [h("section", { class: "card flush" }, h("p", { class: "empty" },
    `Nothing has connected since Anki started. Check that the tool uses ${addressOf(saved)}.`))];
  const filtered = requestFilter.client || requestFilter.failed || requestFilter.text.trim();
  return [
    clientsCard(),
    h("section", { class: "card flush" },
      h("div", { class: "card-head" }, requestFilters()),
      requests.entries.length
        ? h("table", { class: "table requests" },
            h("thead", {}, h("tr", {}, h("th", {}, "Time"), h("th", {}, "Tool"), h("th", {}, "Asked for"), h("th", {}, "Result"))),
            h("tbody", {}, requestRows()))
        : h("p", { class: "empty" }, filtered ? "No requests match these filters." : "No requests."),
      h("p", { class: "help foot-note" }, `Each tool keeps its last ${requests.per_client} requests; ` +
        `up to ${requests.max_shown} are listed, newest first.`)),
  ];
}

// The request log changes on its own, so its page refreshes while shown. The part below
// the heading is replaced only when it would look different: replacing it loses a click
// under way. The filter box keeps its focus.
async function refreshRequests() {
  requests = await call("requests", requestFilter);
  if (page !== "requests") return;
  const body = document.getElementById("requestsBody");
  if (!body) return render();
  const focused = document.activeElement && document.activeElement.id;
  const caret = focused === "requestText" ? document.activeElement.selectionStart : null;
  const next = requestsBody();
  if (next.length === body.children.length && next.every((el, i) => el.isEqualNode(body.children[i]))) return;
  body.replaceChildren(...next);
  const again = focused && document.getElementById(focused);
  if (again) { again.focus(); if (caret !== null) again.setSelectionRange(caret, caret); }
}

function roleEditor(r) {
  const locked = r.id === "none";
  const def = defaultOf(r);
  const isDefault = def && sameRole(def, r);
  const savedRole = saved.roles.find((x) => x.id === r.id);
  const users = usersOf(r.id);
  const setGrants = (grants) => { r.grants = [...new Set(grants)].sort(); changed(true); };
  const rows = S.catalog.map((area) => {
    const names = areaNames(area);
    const st = areaState(r, area);
    const addons = area.area === "addon";
    const box = h("input", { type: "checkbox", id: "area_" + area.area, checked: st.level === "all", disabled: locked,
      onchange: (e) => setGrants(r.grants.filter((x) => x !== area.area && !names.includes(x))
        .concat(!e.target.checked ? [] : area.area === "addon" ? names : [area.area])) });
    box.indeterminate = st.level === "some";
    const open = openAreas.has(area.area);
    const out = [area.area === "manage" && h("tr", { class: "section" },
      h("td", { colspan: 3 }, "Give these only to apps you trust fully")),
    h("tr", { class: "area" },
      h("td", { class: "area-box" }, box),
      h("td", {}, h("label", { for: "area_" + area.area }, h("b", {}, area.label)), h("div", { class: "help" }, area.description)),
      h("td", { class: "end" }, names.length
        ? [h("span", { class: "muted small" }, st.level !== "all" ? `${st.count} of ${names.length}`
             : addons && st.whole ? "all, including ones enabled later" : "all"), " ",
           link(open ? "Done" : "Choose", () => { open ? openAreas.delete(area.area) : openAreas.add(area.area); changed(true); },
                { "data-area": area.area, disabled: locked })]
        : addons ? [h("span", { class: "muted small" }, "none enabled"), " ", link("Add-ons", () => go("addons"))]
        : null))];
    if (open && addons) {
      out.push(h("tr", { class: "parts" }, h("td", {}), h("td", { colspan: 2 }, addonParts(r, area, st, locked, setGrants))));
    } else if (open && names.length) {
      out.push(h("tr", { class: "parts" }, h("td", {}), h("td", { colspan: 2 }, h("div", { class: "names" }, namesOf(area).map((n) =>
        h("label", { class: "check" },
          h("input", { type: "checkbox", id: "perm_" + n.name, checked: st.level === "all" || st.some.includes(n.name), disabled: locked,
            onchange: (e) => {
              let chosen = st.level === "all" ? names : st.some;
              chosen = e.target.checked ? chosen.concat([n.name]) : chosen.filter((x) => x !== n.name);
              const rest = r.grants.filter((x) => x !== area.area && !names.includes(x));
              setGrants(chosen.length === names.length ? rest.concat([area.area]) : rest.concat(chosen));
            } }),
          h("span", {}, n.label, h("div", { class: "help" }, n.description))))))));
    }
    return out;
  });
  return [
    h("header", { class: "page-head" },
      h("div", {},
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, link("Roles", () => go("roles"), { id: "backToRoles" }), h("span", {}, "/")),
        h("h1", { id: "roleTitle" }, r.name || "(unnamed role)"),
        h("p", { class: "lead" }, users.length ? ["Used by ", userLinks(users), users.length > 1 && ". A change here affects all of them."]
                                               : "Not used by any app or source yet.")),
      roleActions(savedRole && !sameRole(savedRole, r) && (() => { r.name = savedRole.name; r.grants = [...savedRole.grants]; }),
                  def && !locked && !isDefault && (() => { r.name = def.name; r.grants = [...def.grants]; }))),
    h("section", { class: "card", id: "roleAnswers" }, roleAnswers(r).map(([question, answer]) =>
      h("div", { class: "answer" }, h("b", {}, question), h("span", {}, answer)))),
    h("section", { class: "card flush" },
      h("div", { class: "role-name" }, h("label", { for: "roleName" }, "Name"),
        h("input", { type: "text", id: "roleName", "data-field": "role-name-" + r.id, value: r.name, disabled: locked,
          oninput: (e) => { r.name = e.target.value; document.getElementById("roleTitle").textContent = r.name || "(unnamed role)"; } })),
      locked ? h("p", { class: "empty" }, "No access allows nothing and cannot be changed.")
             : h("table", { class: "table areas" }, h("tbody", {}, rows))),
    !locked && h("div", { class: "object-actions" },
      h("button", { type: "button", id: "copyRole", onclick: () => addRole(r.name + " (copy)", [...r.grants]) }, "Duplicate role"),
      !def && h("button", { type: "button", class: "danger", id: "deleteRole", disabled: users.length > 0,
        onclick: () => { draft.roles = draft.roles.filter((x) => x !== r); go("roles"); } }, "Delete role"),
      !def && users.length > 0 && h("span", { class: "help inline" }, "To delete it, give its apps and sources another role first.")),
  ];
}

// Every action by add-on, with the two steps apart: the checkbox is this
// role's permission; the status says whether the action is approved, since
// an action runs only when both are true.
function addonParts(r, area, st, locked, setGrants) {
  const names = areaNames(area);
  const choose = (name, on) => {
    let chosen = st.level === "all" ? names : st.some;
    chosen = on ? chosen.concat([name]) : chosen.filter((x) => x !== name);
    // By name, never collapsed into the whole area: that would also allow
    // actions enabled later.
    setGrants(r.grants.filter((x) => x !== area.area && !names.includes(x)).concat(chosen));
  };
  const intro = h("div", { class: "desc permits-intro" }, "Checked: this role allows the action. It runs only if " +
    "the action is also enabled on the Add-ons page.");
  return [intro, S.providers.map((p) => {
    const acts = allActions().filter((a) => a.provider === p.title && a.impact !== "read");
    return acts.length > 0 && h("div", { class: "addon-parts" },
      h("div", { class: "group" }, p.title),
      h("table", { class: "permits" }, h("tbody", {}, acts.map((a) => {
        const name = addonName(a.key);
        const ok = approved(a);
        const permits = allows(r, name);
        const status = ok ? ["Enabled", permits ? "Runs for this role" : "Not for this role"]
                          : ["Disabled", permits ? "Allowed here; runs once enabled" : "Won't run"];
        return h("tr", { id: "row_" + permId(a), class: ok ? "" : "unapproved" },
          h("td", { class: "area-box" },
            h("input", { type: "checkbox", id: permId(a), checked: permits, disabled: locked || !ok || r.grants.includes(area.area),
                         title: !ok ? "Enable it on the Add-ons page first" : r.grants.includes(area.area) ? "This role allows every enabled action" : null,
                         onchange: (e) => choose(name, e.target.checked) })),
          h("td", {}, h("label", { for: permId(a), class: a.impact === "destructive" ? "destructive" : null }, a.title),
            a.impact === "destructive" && h("span", { class: "tag danger" }, "Destructive")),
          h("td", { class: "status" }, h("span", { class: "tag " + (ok ? "ok" : "off") }, status[0]), " ", status[1],
            !ok && [" ", link("Enable…", () => { go("addons"); const row = document.getElementById(rowId(a));
                                                             if (row) { row.scrollIntoView({ block: "center" }); row.classList.add("flash"); } },
                              { title: "Open this action on the Add-ons page" })]));
      }))));
  })];
}

const portOf = (d) => d.values.port || d.values.prefer_port;
function addressOf(d) {
  const host = d.values.host.trim();
  const shown = ANY_HOST.includes(host) ? "127.0.0.1" : host.includes(":") ? `[${host}]` : host;
  return `http://${shown}:${portOf(d)}`;
}

const canTakeOver = () => S.ankiconnect.installed && (S.ankiconnect.enabled || !S.ankiconnect.imported);

function addressHelp() {
  if (canTakeOver()) {
    // The takeover saves at once, so it waits until nothing else is unsaved.
    const why = !S.ankiconnect.config_available ? "AnkiConnect has no settings to import."
      : anyUnsaved() ? "Save or discard your changes first." : null;
    return ["Tools set up for AnkiConnect use port 8765. To keep them working without changes: ",
      link("Take over from AnkiConnect…", () => openTakeover(false), { id: "takeoverOpen", disabled: !!why }), why && ` ${why}`];
  }
  return portOf(draft) === 8765 ? "The address AnkiConnect uses, so tools set up for AnkiConnect need no change."
    : "If a tool shows an address ending in 8765, replace it with this one. If it can't be changed, set Port below to 8765.";
}

function keyNeeds() {
  const host = draft.values.host.trim();
  const loopback = isLoopback(host);
  const opens = (setting) => !!roleById(draft[setting])?.grants.length;
  // A request to this computer's network address counts as another device, even from this computer.
  const here = opens(loopback || ANY_HOST.includes(host) ? "no_key_local_role" : "no_key_remote_role");
  const elsewhere = loopback || opens("no_key_remote_role");
  if (here && elsewhere) return loopback ? "Not needed for tools on this computer." : "Not needed.";
  return [here ? "Not needed for tools on this computer. Other devices need one. " : "Every tool needs one. ",
    link("Apps & keys", () => go("apps"))];
}

let networkAddress = null;   // this computer's address on its network, from the status poll
function networkRow() {
  if (!networkAddress) return row("From other devices", h("span", { id: "networkAddress", class: "muted" }, "This computer doesn't seem to be on a network."));
  const address = `http://${networkAddress}:${portOf(draft)}`;
  const works = saved.values.enabled && ANY_HOST.includes(saved.values.host.trim()) && portOf(draft) === portOf(saved);
  return row("From other devices", h("div", { class: "address" }, h("code", { id: "networkAddress" }, address),
    link("Copy", (e) => copyKey(address, e.currentTarget), { "aria-label": "Copy the address for other devices" }),
    draft.values.enabled && !works && h("span", { class: "muted" }, "Works once you save.")),
    "For devices on the same network. If one can't connect, check this computer's firewall.");
}

function connectCard() {
  const address = addressOf(draft);
  const note = !draft.values.enabled ? "Off: no tool can connect."
    : address !== addressOf(saved) || !saved.values.enabled ? "Works once you save." : null;
  return h("section", { class: "card", id: "connect" },
    h("h2", {}, "Connect a tool"),
    row("Address", h("div", { class: "address" }, h("code", { id: "address" }, address),
      link("Copy", (e) => copyKey(address, e.currentTarget), { "aria-label": "Copy the address" }),
      note && h("span", { class: "muted" }, note)), addressHelp()),
    ANY_HOST.includes(draft.values.host.trim()) && networkRow(),
    row("Key", h("span", { id: "keyNeeds" }, keyNeeds())),
    row("Last connection", lastConnectionText()));
}

let startProblem = null;   // why the server couldn't start: {message, advice}
function startProblemBox() {
  if (!startProblem) return h("div", { id: "startProblem", hidden: true });
  const edited = ["enabled", "host", "port", "prefer_port"].some((k) => draft.values[k] !== saved.values[k]);
  return h("div", { id: "startProblem", class: "warn problem", role: "alert" },
    h("div", {}, h("b", {}, startProblem.message),
      h("div", { class: "help" }, edited ? "Save to try again with your changes." : startProblem.advice)),
    !edited && h("button", { type: "button", id: "tryAgain", onclick: tryAgain }, "Try again"));
}

async function tryAgain() {
  showServer(await call("try_again"));
  notify(startProblem ? "Still can't connect" : "Tools can connect now");
  document.getElementById("tryAgain")?.focus();
}

let lastConnection;   // undefined until the first poll, then the newest request's client or null
function lastConnectionText() {
  const c = lastConnection;
  if (!c) return h("span", { id: "lastConnection" }, c === null ? "None since Anki started." : "");
  const who = c.kind === "no_key" ? (c.local ? "A tool on this computer" : "A tool on another device")
    : c.kind === "extension" ? "A browser extension" : c.label;
  return h("span", { id: "lastConnection" }, `${who}, ${timeAgo(c.time)}${c.refused ? ", refused" : ""}. `,
    link("Recent requests", () => go("requests")));
}

function timeAgo(time) {
  const minutes = Math.floor((Date.now() / 1000 - time) / 60);
  if (minutes < 1) return "just now";
  const [n, unit] = minutes < 60 ? [minutes, "minute"] : minutes < 1440 ? [Math.floor(minutes / 60), "hour"]
    : [Math.floor(minutes / 1440), "day"];
  return `${n} ${unit}${n === 1 ? "" : "s"} ago`;
}

// Replaces an element only when it would look different: replacing one under the pointer loses the click.
function refresh(id, build) {
  const old = document.getElementById(id);
  if (!old) return;
  const next = build();
  if (!old.isEqualNode(next)) old.replaceWith(next);
}

async function openTakeover(startup) {
  if (!startup && anyUnsaved()) return showError("Save or discard your changes first.");
  const preview = await call("takeover_preview");
  if (preview.error) return showError(preview.error);
  takeover = { startup, preview, busy: false, done: false, otherDevices: null, newKey: "" };
  changed(true);
  document.getElementById(preview.network_host ? "takeoverLocal" : "takeoverYes")?.focus();
}

// Not now / Done: at first start the window only opened for this, so it closes.
function endTakeover() {
  const startup = takeover.startup;
  takeover = null;
  if (startup) call("close"); else changed(true);
}

async function applyTakeover() {
  takeover.busy = true;
  changed(true);
  const res = await call("takeover", takeover.otherDevices);
  if (res.error) { takeover = null; changed(true); return showError(res.error); }
  takeover.done = true;
  takeover.newKey = res.new_key;
  load(res.state);
  changed(true);
  document.getElementById("takeoverDone")?.focus();
}

// Label/value rows, like the settings page's own rows: what the takeover changes, or changed.
const facts = (rows) => h("dl", { class: "facts" }, rows.map(([label, value, muted]) =>
  [h("dt", {}, label), h("dd", { class: muted ? "muted" : null }, value)]));

// Asked only when AnkiConnect let other devices connect. Neither answer is preselected.
function otherDevicesChoice(p) {
  const oneAddress = p.network_host !== "0.0.0.0";
  const option = (value, id, title, ...help) => h("label", {},
    h("input", { type: "radio", name: "otherDevices", id, checked: takeover.otherDevices === value, disabled: takeover.busy,
                 onchange: () => { takeover.otherDevices = value; renderTakeover(); document.getElementById(id).focus(); } }),
    h("div", {}, h("strong", {}, title), help.filter(Boolean).map((text) => h("div", { class: "muted" }, text))));
  return h("fieldset", { class: "choice" },
    h("legend", {}, "Who should be able to connect to Tsunagi?"),
    h("p", { class: "muted" }, `AnkiConnect accepts other devices, such as phones (${p.network_host}).`),
    option(false, "takeoverLocal", "Only this computer", "Phones and other computers will stop connecting.",
      oneAddress && `Programs on this computer must connect to 127.0.0.1 instead of ${p.network_host}.`),
    option(true, "takeoverNetwork", "This computer and other devices",
      "Each device needs a key. The connection isn't encrypted, so use this only on a network you trust.",
      p.key === "none" && "AnkiConnect has no key, so Tsunagi will create one to enter on each device.",
      oneAddress && `Programs on this computer that connect to ${p.network_host} need the key too.`));
}

function takeoverResult(p) {
  if (!p.network_host) return h("p", { class: "lead" }, "Apps that used AnkiConnect keep working without changes.");
  if (!takeover.otherDevices) {
    return h("p", { class: "lead" }, "Only this computer can connect. To let other devices in later, change Who can connect on the Connection page and give each a key.");
  }
  return [
    takeover.newKey
      ? h("p", { class: "lead" }, "Enter this key on each device. You can find it later in Apps & keys.")
      : h("p", { class: "lead" }, "Devices that send AnkiConnect's key can keep using it. Any others need a key from Apps & keys."),
    takeover.newKey && h("p", { class: "next" }, h("code", { id: "takeoverKey" }, takeover.newKey), " ",
      link("Copy", (e) => copyKey(takeover.newKey, e.currentTarget), { title: "Copy the key" })),
    h("p", { class: "lead" }, "If a device connects to this computer by name instead of IP address, add the name under Connection → Advanced → Other host names."),
    h("p", { class: "next" }, "Using a tool that can't send a key? See ",
      link("Tools without a key", () => { takeover = null; showRow("no_key_remote_role"); }, { id: "takeoverNoKey" })),
  ];
}

function takeoverDialog() {
  const p = takeover.preview;
  const dialog = (...kids) => h("div", { class: "overlay", role: "dialog", "aria-modal": "true", "aria-labelledby": "takeoverTitle" },
    h("div", { class: "dialog takeover" }, ...kids));
  if (takeover.done) {
    return dialog(
      h("div", { class: "title" }, icon("done"), h("h2", { id: "takeoverTitle" }, "Tsunagi is now running in place of AnkiConnect")),
      takeoverResult(p),
      facts([["Port", String(p.port)], ["AnkiConnect", "Turned off"]]),
      h("p", { class: "next muted" }, "To go back, turn Tsunagi off and AnkiConnect on in Tools → Add-ons, then restart Anki."),
      h("p", { class: "next" }, link("Recent requests", () => { takeover = null; go("requests"); }, { id: "takeoverRequests" }),
        " shows which apps connect, and anything refused."),
      h("div", { class: "dialog-actions" },
        takeover.startup && h("button", { type: "button", id: "takeoverSettings", onclick: () => { takeover = null; changed(true); } }, "Open settings"),
        h("span", { class: "spacer" }),
        h("button", { type: "button", class: "primary", id: "takeoverDone", onclick: endTakeover }, "Done")));
  }
  const MAX_SITES = 4;
  const sites = p.new_origins.length;
  const unanswered = !!p.network_host && takeover.otherDevices === null;
  const siteList = p.new_origins.slice(0, MAX_SITES).map((o) => h("div", {}, o))
    .concat(sites > MAX_SITES ? [h("div", { class: "muted" }, `and ${sites - MAX_SITES} more`)] : []);
  return dialog(
    h("h2", { id: "takeoverTitle" }, "Use Tsunagi instead of AnkiConnect?"),
    h("p", { class: "lead" }, (takeover.startup ? "AnkiConnect is installed. " : "") +
      (p.network_host ? "Tsunagi can run in its place, on its port."
        : "Tsunagi can run in its place, so apps that use AnkiConnect keep working without changes.")),
    facts([
      ["Port", p.port_from !== p.port ? [String(p.port_from), h("span", { class: "muted" }, " → "), String(p.port)] : String(p.port)],
      p.key === "new" ? ["API key", "Added as the app “AnkiConnect key”"]
        : p.key === "same" ? ["API key", "Already imported", true] : ["API key", "None: AnkiConnect has no key", true],
      sites ? ["Websites", [h("div", {}, `${sites} added`), ...siteList]] : ["Websites", "Nothing new to add", true],
      ["AnkiConnect", p.enabled ? "Turned off and its server stopped" : "Already turned off", !p.enabled],
    ]),
    p.network_host && otherDevicesChoice(p),
    h("div", { class: "dialog-actions" },
      h("span", { class: "spacer muted small", id: "takeoverHint" }, unanswered ? "Choose who can connect first."
        : takeover.startup && "You can do this later in Tsunagi's settings."),
      h("button", { type: "button", id: "takeoverNo", disabled: takeover.busy, onclick: endTakeover }, "Not now"),
      h("button", { type: "button", class: "primary", id: "takeoverYes", disabled: takeover.busy || unanswered, onclick: applyTakeover },
        takeover.busy ? "Taking over…" : "Take over")));
}

// The takeover dialog draws from its own state on every redraw, in a layer of
// its own under Kiso's #modal, where the close prompt opens over it.
const takeoverLayer = h("div", { id: "takeoverLayer" });
function renderTakeover() {
  takeoverLayer.replaceChildren(...(takeover ? [takeoverDialog()] : []));
}

// Fields update the draft in their own handlers; these run after them.
for (const type of ["input", "change"]) {
  document.getElementById("main").addEventListener(type, () => { if (S) changed(false); });
}
// The sidebar leaves the role editor (Kiso's buttons then set `page` and redraw).
document.getElementById("nav").addEventListener("click", () => { editing = null; }, true);

// A wave from x=-len to past the indicator's right edge: shifting it by one
// wavelength loops seamlessly. amp 0 draws the same commands flat, so the
// browser can ease between the two shapes.
function wave(y, amp, len) {
  let d = `M${-len} ${y} q${len / 4} ${-amp} ${len / 2} 0`;
  for (let x = -len / 2; x < 36; x += len / 2) d += ` t${len / 2} 0`;
  return d;
}

// The server indicator: a small river seen in depth, the near (bottom) line
// fastest. Built once, so stopping the server calms its waves to flat lines.
function streamIndicator() {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 22 12");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "indicator");
  for (const [cls, y, amp, len] of [["far", 2.8, 1.2, 8], ["mid", 5.9, 1.8, 10], ["near", 9.2, 2.4, 12]]) {
    const path = document.createElementNS(ns, "path");
    path.setAttribute("class", cls);
    path.setAttribute("d", wave(y, amp, len));
    path.style.setProperty("--wave", `path("${wave(y, amp, len)}")`);
    path.style.setProperty("--flat", `path("${wave(y, 0, len)}")`);
    svg.append(path);
  }
  return svg;
}

// Ease the flow's speed to `to` (1 = full, 0 = paused) over `ms`, alongside
// the waves' CSS transition: the river slows as it calms and picks up as it
// rises. At 0 the animations pause, so a stopped server keeps nothing ticking.
function easeFlow(svg, to, ms, ease) {
  // Only the flow (CSS animations): the waves' shape and colour transitions
  // must run their full course, or the river stops part-way to flat and grey.
  const flows = svg.getAnimations({ subtree: true }).filter((a) => a.animationName);
  if (!flows.length) return;   // reduced motion: there is no flow
  cancelAnimationFrame(svg.flowFrame);
  const from = flows[0].playState === "paused" ? 0 : flows[0].playbackRate;
  if (!ms) {
    flows.forEach((a) => { a.playbackRate = to || 1; if (to) a.play(); else a.pause(); });
    return;
  }
  flows.forEach((a) => { a.playbackRate = from; a.play(); });
  const start = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - start) / ms);
    flows.forEach((a) => { a.playbackRate = from + (to - from) * ease(t); });
    if (t < 1) svg.flowFrame = requestAnimationFrame(step);
    else if (!to) flows.forEach((a) => a.pause());
  };
  svg.flowFrame = requestAnimationFrame(step);
}
const easeOut = (t) => 1 - (1 - t) ** 3;
const easeInOut = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);

// Whether the server is up, polled: saving can restart it, Anki can stop it.
let serverUrl;   // undefined until the first poll, then the URL or null
async function pollServer() {
  showServer(await call("server_status"));
}
function serverReach(url) {
  const { hostname, host } = new URL(url);
  return ANY_HOST.includes(hostname) ? " for this computer and other devices" : " on " + host;
}
function showServer(st) {
  const url = st && st.running ? st.url : null;
  lastConnection = st && st.last;
  refresh("lastConnection", lastConnectionText);
  startProblem = (st && st.problem) || null;
  refresh("startProblem", startProblemBox);
  const network = (st && st.network_address) || null;
  if (network !== networkAddress) { networkAddress = network; refresh("connect", connectCard); }
  if (url === serverUrl) return;
  const el = document.getElementById("server");
  const first = serverUrl === undefined;
  serverUrl = url;
  if (first) el.replaceChildren(streamIndicator(), h("span"));
  // The first state shows at once; later changes ease the waves and their
  // flow up or down together (the durations match settings.css).
  el.classList.toggle("instant", first);
  el.classList.toggle("on", url !== null);
  el.classList.toggle("off", url === null);
  if (first) easeFlow(el.firstChild, url ? 1 : 0, 0);
  else if (url) easeFlow(el.firstChild, 1, 2200, easeInOut);
  else easeFlow(el.firstChild, 0, 2400, easeOut);
  el.lastChild.replaceChildren(...(url ? ["Server running", h("span", { class: "muted" }, serverReach(url))]
                                       : ["Server off"]));
  if (first) requestAnimationFrame(() => requestAnimationFrame(() => el.classList.remove("instant")));
}

let shownPage = null;
Kiso.setup({
  prefix: "tsunagi",
  pages: PAGES.map(([id, title]) => ({
    id, title, icon: id, render: () => PAGE[id](), slice: (d) => sliceOf(id, d),
    revert: REVERT[id], restore: RESTORE[id], restoreLabel: "Restore this page's defaults",
    restoreTitle: "Back to the defaults for this page only. Nothing changes until Save.",
  })),
  footer: () => [h("span", { id: "version", class: "muted" }), h("span", { id: "server", class: "server", role: "status" })],
  onLoad: (state) => {
    document.getElementById("version").textContent = "Tsunagi " + state.version;
    document.getElementById("modal").before(takeoverLayer);
    pollServer();
    setInterval(() => { pollServer(); if (page === "requests") refreshRequests(); }, 2000);
    if (state.offer_takeover) openTakeover(true);
  },
  beforeRender: () => {
    if (page !== shownPage && page === "requests") refreshRequests();
    shownPage = page;
  },
  afterRender: renderTakeover,
  onChange: () => { refresh("connect", connectCard); refresh("startProblem", startProblemBox); refresh("anySite", anySiteWarning);
                    refresh("whoCan", whoCanConnect); refresh("openedWarning", openedWarning); },
  // An error opens what its field is folded in, so Save can focus the field.
  onSaveError: (err) => {
    const row = /^app-(?:key|name)-(\d+)$/.exec(err.field || "");
    if (row) openRows.add(Number(row[1]));
    if (err.page === "server" && !["enabled", "port", "prefer_port", "confirmRemote"].includes(err.field)) sections.set("advanced", true);
    if ((err.field || "").startsWith("role-name-")) editing = err.field.slice("role-name-".length);
  },
  // Cancel drops unsaved edits on every page; what was open for them goes too.
  onCancel: () => {
    openRows.clear();
    if (editing && !saved.roles.some((r) => r.id === editing)) editing = null;
  },
});
