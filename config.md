# Tsunagi settings

Open **Tools → 🔗 Tsunagi** (or the add-on's **Config** button). The
settings page runs inside Anki and talks to Tsunagi directly, never through
the API, so no app, website or card template can read or change it.

Each section below is one page of the settings window, with the setting's
key in the add-on's saved configuration for reference.

- **Save** applies your changes and keeps the window open. Changes to the
  server (on/off, port, host, log level) restart it right away. If something
  can't be saved, Save opens the page of the first problem and says what's
  wrong.
- **Cancel** discards unsaved changes on every page.
- Until you save, the footer says how many pages have unsaved changes, and
  the sidebar marks each one with a dot. Each page can also undo its own
  changes or restore its defaults.
- Closing the window (X or Esc) with unsaved changes asks first and names the
  pages: keep editing, discard the changes, or save and close.

## Connection

![The Connection page](docs/images/settings-server.png)

**Connect a tool** shows the address to enter in a tool, whether it needs a
key, and which tool connected last. The settings below it:

| Setting | Key | Default | |
| --- | --- | --- | --- |
| Let tools connect to Anki | `enabled` | on | When off, the server doesn't run and no tool can connect. |
| Port | `port`, `prefer_port` | 7777 | If the port is busy, Tsunagi doesn't start, and this page says why, with **Try again**. It never picks another port. The page sets both keys; a nonzero `port` wins. |
| Who can connect | `host` | `127.0.0.1` | **Only this computer**, or **This computer and other devices** (`0.0.0.0`): the page then shows the address to enter on them, and each needs a key. |
| Other host names | `allowed_hosts` | none | Names this computer is reached by through a proxy on it, such as Tailscale Serve. Bare names: no `http://`, no port. |
| Log level | `log_level` | `warning` | How much Tsunagi writes to its log files. |
| Operation timeout | `op_timeout_seconds` | 15 s | How long a request waits for a busy Anki before answering 503. |
| Max upload size | `media_max_bytes` | 64 MiB | For each media file, however it's sent. |
| Download timeout | `media_fetch_timeout_seconds` | 30 s | For media downloaded from a URL. |
| Skip redrawing Anki while it's out of sight | `defer_unseen_redraws` | on | While Anki is minimized or behind other windows, a change an app makes marks the deck list out of date instead of redrawing it; Anki redraws it when you come back. Anki redraws after every change while it counts itself focused, and an Anki started in the background or minimized right after start still does: a mining session took about 600 ms that way, 300 without. Off: Anki's own behaviour. |

**Other host names** and every setting after it are under **Advanced**. So is
**Host**, for listening only on one of this computer's own addresses.

<details>
<summary>More about these settings</summary>

- **Host names.** A request must be addressed to `localhost`, a loopback
  address, the configured host, a name under **Other host names**, or (with a
  network host) a plain IP address. Anything else gets 403. This stops DNS
  rebinding, where a website's domain points at your computer.
- **Other devices can't connect?** The firewall is the usual cause. On Windows,
  mark your home network as **Private** (Settings → Network & internet → your
  network → Network profile type).
- **Proxies.** A request forwarded by a proxy (it carries
  `Tailscale-User-Login`, `Forwarded`, `X-Forwarded-For`, `X-Forwarded-Host`
  or `X-Real-IP`) never counts as this computer, so without a key it gets the
  role for other devices.
- **Timeouts.** Every 503 says why in `reason`: `busy`, `syncing` or `closed`
  (no profile open, or Anki closed it while the request waited);
  `GET /v1/health` reports the same as `collection.state`.
  A timeout doesn't cancel the work: a write can still finish after the 503.
  Send an `Idempotency-Key` with any write so a retry is safe
  ([Creating notes](https://github.com/mcgrizzz/Tsunagi/blob/main/docs/creating_notes.md)).
  A sync that takes longer answers 202 with a job to poll instead. Every
  status the API uses is listed under Errors in the API reference.
- **Idle connections.** The server closes a connection after 75 seconds
  without a request. A client that keeps connections open should close them
  sooner, or retry a request that fails because the connection was closed.
- **Logs** go to Anki's log folder for this add-on, `logs/addons/` in Anki's
  data folder (for example `%APPDATA%\Anki2\logs\addons\` on Windows). They
  rotate daily and are kept for ten days. Attach them to a bug report.

</details>

### AnkiConnect

When AnkiConnect is installed, the Connection page offers **Take over from
AnkiConnect…** under the address until Tsunagi has taken over. The first time
Tsunagi starts with AnkiConnect installed, the settings window opens with the
same offer. It lists what will change; **Take over** then copies AnkiConnect's
port, key and allowed websites, turns AnkiConnect off and restarts Tsunagi on
that port. Tools on this computer that connect to `127.0.0.1` or `localhost`
keep working unchanged.

- AnkiConnect's key becomes the app **AnkiConnect key**. An empty key doesn't
  replace one you have.
- Websites are added to yours; none are removed.
- **Other devices.** If AnkiConnect let other devices connect
  (`webBindAddress`), you choose whether Tsunagi does too. They need a key:
  AnkiConnect's, or one Tsunagi creates if it had none. If you took over
  before Tsunagi asked this, choose **This computer and other devices** and
  give each device a key in **Apps & keys**.
- **A tool on another device that can't send a key**, such as LinguaCafe, needs
  a role for **On other devices** under [tools without a key](#tools-without-a-key).
  That lets in everyone who can reach the port. LinguaCafe also needs
  `host.docker.internal` under **Other host names**.
- If the port is still taken, nothing changes and AnkiConnect keeps running.
- If Tsunagi can't turn this AnkiConnect version off itself, it says so:
  disable AnkiConnect in **Tools → Add-ons**, restart Anki, then take over.
- The link waits until your other changes, on any page, are saved or
  discarded.

## Apps & keys

![The Apps & keys page](docs/images/settings-apps.png)

Each line is an app: whether it's on, its role and what that role lets it do,
in a few words. **Copy key** copies its key. Click a line to rename the app,
change its role, see what it can and can't do, replace its key or remove it.

- **Add app** creates a random key and copies it. The key works once you save.
- Untick an app to turn it off without losing its key or role.
- Several apps can share a role, and editing the role changes all of them.
  **Give this app its own** copies the role for one app and opens the copy.

A tool sends its key:

- as the `X-Api-Key` header, or `Authorization: Bearer <key>`;
- as `"key"` in AnkiConnect requests;
- as `?api_key=<key>` on `/v1/events` only (browsers can't send headers there).

Saved as `apps`:

```json
"apps": [{"name": "Yomitan", "key": "…", "role": "default"},
         {"name": "Old script", "key": "…", "role": "default", "enabled": false}]
```

- A turned-off app's requests are refused with 403, saying it's turned off.
  That stops its key working, not the program: without the key, it counts as
  any request without a key. To stop a program connecting at all, also set
  **Tools without a key → On this computer** to **No access**.
- A key that matches no app counts as no key, as in AnkiConnect. To check a
  key, send it to `GET /v1/health`: `caller.key` is `valid` or `unknown`.

**Apps that asked.** A website or program can ask for access
(`POST /v1/permissions:request`). Anki shows who is asking, a website by its
address or a program by the name it gives (which Tsunagi can't check), and a
role to give it. **Allow** adds it here with that role and sends it its key,
once. A website's app is marked **Website** and shows its address when you open
it. The site can call Tsunagi only with that key, while the app is on: without
it, the site is refused, so it can't skip the role you chose. If it asks again,
Anki asks you again, and allowing gives it a new key.

### Tools without a key

Most tools, like Yomitan, connect without a key. A request with no key, or a
key no app has, gets the role of where it comes from:

| From | Key | Default role |
| --- | --- | --- |
| On this computer | `no_key_local_role` | Default |
| On other devices | `no_key_remote_role` | No access |

- **This computer** means the connection comes from this computer and is
  addressed to `127.0.0.1`, `localhost` or `[::1]`, with no proxy in between.
- Set this computer to **No access** to make every tool use a key.
- Anything other than **No access** for other devices lets anyone who can
  reach the port in without a key; the page says what they could do and asks
  you to confirm. If the tool only looks things up, choose **Read-only**.
- A request without a key whose role is No access gets 401 (AnkiConnect:
  `"valid api key must be provided"`).

## Websites & Anki pages

![The Websites & Anki pages page](docs/images/settings-web.png)

**Websites that can use Anki** (`cors_allowlist`) decides which web pages may
call Tsunagi from a browser. Tools outside a browser aren't affected.

- The default `http://localhost` works as in AnkiConnect: it also allows
  `127.0.0.1` pages and **every browser extension**, which is why Yomitan
  works with no setup. Remove it to list extensions one by one.
- Add a site as `https://app.asbplayer.dev` (with any port). `app.asbplayer.dev`
  or a page's whole address works too: saving turns it into the site's address,
  with `https://`, or `http://` for `localhost`, an IP address or a `.local` name.
  If the site uses the other one, **Recent requests** says so.
- `*` allows every website you open, without asking you. The page says what
  they could do, and asks you to confirm.
- Clicking **Yes** on an AnkiConnect permission request adds the site here.
  Remove it to take access away.

**Blocked** lists the websites and programs you chose **Don't ask again** for.
**Remove** one to let it ask again. It shows only when there are some.

**Allow card templates and add-on pages** (`gates.anki_page_scripts`, off)
lets JavaScript inside Anki's own pages (your cards in the reviewer, other
add-ons' pages) use the API. It's off because a shared deck's card template
could otherwise read, change or delete your collection while you study. These pages
can't ask for access; this switch is the only way.

## Add-ons

![The Add-ons page](docs/images/settings-addons.png)

Actions other add-ons offer to apps
([Add-on providers](https://github.com/mcgrizzz/Tsunagi/blob/main/docs/addon_providers.md)).
An action runs only if it's enabled here **and** the app is allowed to run
it (see Roles).

- FSRS Helper's actions come with Tsunagi and show only when it's installed.
- Reading an add-on's data doesn't need enabling.
- Enabled actions you can undo join the Default role. Destructive ones (can't
  be undone) join only Everything.
- A destructive action marked **Backs up first** makes an Anki backup before
  each run; the add-on decides which of its actions need one.
- If an add-on update changes whether an action can be undone, it's disabled
  until you enable it again.

Saved as `addon_enabled`:

```json
"addon_enabled": {"my_addon/do_thing": "undoable", "my_addon/clear_history": "destructive"}
```

## Roles

![The Roles page](docs/images/settings-roles.png)

A role is what an app may do. Four are built in; you can edit them (all but
No access) and reset them, or make your own.

| Role | Allows |
| --- | --- |
| Default | What AnkiConnect allows, except websites, extensions and other devices naming files on this computer: reading and changing the collection, Anki's windows, sync, import/export and profiles, change events, enabled add-on actions that can be undone |
| Read-only | Reading, and change events |
| Everything | All of it, including local files, FSRS memory state, review events and destructive add-on actions |
| No access | Nothing |

Why Default leaves out local files, FSRS memory state, review events and
destructive add-on actions:
[What's off by default](https://github.com/mcgrizzz/Tsunagi/blob/main/docs/security.md#whats-off-by-default).

A request its role doesn't allow gets 403 naming the app, the role and what's
missing. Changes apply at once; an app's open event stream closes (reason
`auth`) so it reconnects with its new permissions.

<details>
<summary>Every permission</summary>

A role grants whole areas or single permissions in them. Each route in the
API reference shows the one it needs (`x-permission`).

| Area | Single permissions | Covers |
| --- | --- | --- |
| `read` | `read:notes`, `read:cards`, `read:decks`, `read:deck_presets`, `read:note_types`, `read:tags`, `read:reviews`, `read:media`, `read:collection`, `read:addons` | Reading, FSRS computations, jobs, the event stream |
| `write` | `write:notes`, `write:cards`, `write:decks`, `write:deck_presets`, `write:note_types`, `write:tags`, `write:reviews`, `write:media` | Adding, changing, deleting. Undo needs all of `write` |
| `gui` | | Opening and driving Anki's windows |
| `sync` | | Syncing with AnkiWeb. 400: no sync account; 409: Anki needs a full sync (click Sync in Anki once) or another job is running; 502: AnkiWeb unreachable |
| `manage` | | Import, export, check database, switch profile, close Anki. Websites, browser extensions and other devices also need `local_files` to import, or to choose where an export goes |
| `events` | `events:changes`, `events:reviews` | Change messages, and card-answer messages |
| `local_files` | | Media uploads, imports and exports that name a file on this computer. Lets an app read any file you can and, with `manage`, export over any file you can change. Programs on this computer have it with any role but No access; websites, browser extensions and other devices need it. Without it, a request that names one is refused (403) |
| `memory_state` | | Overwriting cards' FSRS memory state |
| `addon` | `addon:<provider>/<action>` | Running enabled add-on actions |

Saved as `roles`, only for roles you made or edited:

```json
"roles": {"tagger": {"name": "Tagger", "grants": ["read", "write:tags"]}}
```

An app whose role doesn't exist gets nothing.

</details>

## Recent requests

![The Recent requests page](docs/images/settings-requests.png)

Requests since Anki started, including refused ones, so you can see which tool
is calling and why something failed. A refused request says why, with a link to
the setting that decides it.

- Grouped by tool: an app by name, otherwise the website or browser extension,
  otherwise this computer or other devices. Click one to see only its requests.
- Each keeps its last 50 requests and running totals.
- **Result** is OK, Refused or Error. Point at it for the HTTP status and the
  time taken, and at a tool for the exact website or extension address.
- Filter by tool, failures only, or text. **Clear log** empties it.
- Kept in memory only. Never reachable through the API. It records no keys and
  no request contents, but an error can quote a part, such as a mistyped search.

## Settings without a field

Edit these by hand: close Anki, open the add-on's folder (**Tools → Add-ons**,
select Tsunagi, **View Files**) and change the `config` section of `meta.json`.

- `ankiconnect_ignore_origins` (default none): websites whose requests for
  access (AnkiConnect's `requestPermission` or `POST /v1/permissions:request`)
  are refused without asking. Choosing **Don't allow** with **Don't ask again
  for this website** adds one. **Websites & Anki pages** lists them.
- `ignored_programs` (default none): the same for programs, by the name they
  asked with (**Don't ask again for this program**). Listed there too.
- `ankiconnect_import_offered`, `ankiconnect_imported_at`, `config_version`:
  bookkeeping; don't edit. Set `ankiconnect_import_offered` to `false` to be
  asked again, at the next start, whether to take over from AnkiConnect.
