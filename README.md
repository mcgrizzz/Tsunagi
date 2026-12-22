<h1 align="center">Tsunagi</h1>
<p align="center"><strong>Connect apps to Anki.</strong></p>
<p align="center">
  <a href="#install">Install</a> ·
  <a href="#replace-ankiconnect">Switch from AnkiConnect</a> ·
  <a href="docs/getting_started.md">Build an integration</a> ·
  <a href="https://mcgrizzz.github.io/Tsunagi/reference/">API reference</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="https://mcgrizzz.github.io/Tsunagi/">Project site</a>
</p>

Tsunagi (繋ぎ, “connection”) is an Anki Desktop add-on that gives external apps
a local HTTP API for your collection. It also speaks the AnkiConnect protocol,
so existing tools such as Yomitan and asbplayer can keep working.

> [!NOTE]
> Supports **Anki 26.08+**

### Already use AnkiConnect?

Install Tsunagi and choose **Take over** to import AnkiConnect’s port, key,
and allowed websites. Your existing tools can generally keep their current
connection settings.

**[Switch from AnkiConnect →](#replace-ankiconnect)**

### Building an Anki integration?

Use Tsunagi’s local HTTP API from any language to work with Anki Desktop.
A few examples:

- [Create notes](docs/creating_notes.md) with fields, tags, and media.
- [Watch for changes](docs/events.md) when someone edits a note in Anki.
- [Set per-app permissions](config.md#roles) to give a dashboard read-only access.

The optional [TypeScript client](#typescript-client) includes typed queries
and helpers like `watch()`, which keeps matching results up to date as your
collection changes.

**[Build your first integration →](docs/getting_started.md)** ·
[API reference](https://mcgrizzz.github.io/Tsunagi/reference/)

### Building an Anki add-on?

Register your add-on’s actions with Tsunagi so external apps can call them
over HTTP. You can also publish events for apps to subscribe to. Tsunagi
handles the endpoints and per-app permissions.

**[Expose your add-on’s actions and events →](docs/addon_providers.md)**

## Install

1. In Anki desktop, open **Tools → Add-ons → Get Add-ons**.
2. Paste the code **`666370974`** and click **OK**
   ([AnkiWeb listing](https://ankiweb.net/shared/info/666370974)).
3. Restart Anki.

Or download the `.ankiaddon` file from
[GitHub Releases](https://github.com/mcgrizzz/Tsunagi/releases) and use
**Tools → Add-ons → Install from file**, then restart Anki.

## Quick start

### Replace AnkiConnect

1. Install Tsunagi and restart Anki.
2. Review the AnkiConnect settings it offers to take over, and click **Take over**.
3. Use your tools as before. Tools that were already open may need to reconnect.
   If you use AnkiConnect from other devices, such as a phone, choose whether they
   can connect. They need a key.

Missed the offer? Open **Tools → 🔗 Tsunagi → Connection → Take over from
AnkiConnect…**

**Tested tools:** Yomitan, asbplayer, Obsidian_to_Anki and
[33 more](https://mcgrizzz.github.io/Tsunagi/tools.html) are checked against Tsunagi request by
request on every change.

### Go back to AnkiConnect

Taking over copies AnkiConnect's settings and doesn't change them.

1. In **Tools → Add-ons**, turn **AnkiConnect** on and **Tsunagi** off, each
   with **Toggle Enabled**.
2. Restart Anki.

Tools that kept AnkiConnect's address work again as they are. To run both
instead, set another **Port**, such as 7777, on Tsunagi's Connection page.

### Connect a tool without AnkiConnect

1. Open **Tools → 🔗 Tsunagi → Connection** and copy the **Address**, normally
   **`http://127.0.0.1:7777`**.
2. Set it as the tool's AnkiConnect address.
3. Use the tool; **Last connection** shows whether it got through.

Keep Anki open with a profile loaded. Programs on this computer need no key
by default ([app keys](config.md#apps--keys)).

### Build an integration

```sh
curl http://127.0.0.1:7777/v1/health
```

Browse the [API reference](https://mcgrizzz.github.io/Tsunagi/reference/), or open
<http://127.0.0.1:7777/> while Anki runs to send real requests.

**[Build your first integration →](docs/getting_started.md)**

## What you gain with existing tools

- **Compatibility you can check.** All 122 AnkiConnect actions, with the known
  differences listed in the [compatibility notes](https://mcgrizzz.github.io/Tsunagi/parity.html).
- **A key and a role for each tool.** Limit a tool to reading, adding notes,
  opening Anki's windows or more ([roles](config.md#roles)).
- **A log of every request.** See which tool asked for what, and why a request
  was refused.
- **Undo.** **Edit → Undo** reverts most changes your tools make.

![Recent requests in Tsunagi's settings: Yomitan and asbplayer's AnkiConnect requests, and two refused requests with the reason](docs/images/settings-requests.png)

## What the Tsunagi API adds

**Take a note-type picker.** With AnkiConnect, fetch `modelNames`, then call
`modelFieldNames` for each type you need. With Tsunagi, ask for both together:

```sh
curl --get 'http://127.0.0.1:7777/v1/note-types' \
  --data-urlencode 'select=id,name,fields[].name'
```

Each note type comes back with its ID, name and field names. Notes, cards,
reviews and decks are queried the same way.

Fewer requests add up. In one measured Yomitan workflow, mining ten words took
6,127 ms with AnkiConnect. Tsunagi answers the same requests in 929 ms, 6.6×
faster for free, and an app that uses the Tsunagi API needs half as many
requests and 302 ms, 20× faster
([benchmarks](https://mcgrizzz.github.io/Tsunagi/benchmarks.html)).

| | |
| --- | --- |
| **Undoable writes** | **Edit → Undo** reverts most API changes. |
| **Safe retries** | A write retried with the same `Idempotency-Key` happens once. |
| **Live changes** | An [event stream](docs/events.md) of what changed in the collection. |
| **A key per app** | Separate credentials and permissions for each integration. |
| **FSRS** | Compute and evaluate parameters, and simulate study workload. |
| **OpenAPI** | Browse every operation in the [API reference](https://mcgrizzz.github.io/Tsunagi/reference/). |

**[Build your first integration →](docs/getting_started.md)** ·
[Yomitan case study](docs/api_recipes.md): a real AnkiConnect integration,
request by request, on the Tsunagi API.

### TypeScript client

Field names and values checked as you type, and queries that stay current as
Anki changes. Install it with `npm install tsunagi-client`
([npm](https://www.npmjs.com/package/tsunagi-client)).

```ts
const anki = new Tsunagi({ baseUrl: "http://127.0.0.1:7777" });

// Anki's states by name, checked as you type: is("suspended"), is("due")...
const suspended = await anki.cards.search("deck:Mining").is("suspended").count();
console.log(suspended);

// Keep a list of the deck's notes current as Anki changes, whoever changes it.
await anki.notes
  .search("deck:Mining")
  .select("id", "firstField")
  .watch({
    added: (notes) => show(notes),
    updated: (notes) => show(notes),
    removed: (ids) => hide(ids),
  });
```

**[Client guide →](packages/typescript/README.md)**

## Built to be checked

- **Compatibility:** every AnkiConnect action listed and checked in CI
  ([compatibility notes](https://mcgrizzz.github.io/Tsunagi/parity.html)).
- **Benchmarks:** real clients' requests on Anki desktop, slower cases included
  ([benchmarks](https://mcgrizzz.github.io/Tsunagi/benchmarks.html)).
- **Security:** only your computer by default, websites refused unless allowed,
  a role per app ([security model](docs/security.md)).
- **Tests:** supported Anki versions on every push, plus checks in a real
  (offscreen) Anki.
- **Releases:** notes for each one
  ([GitHub Releases](https://github.com/mcgrizzz/Tsunagi/releases)).

## Help

Everything is in **Tools → 🔗 Tsunagi**; the
[settings reference](config.md) describes each page. If a tool can't connect,
check that Anki is open and the tool uses the same port and key: **Recent
requests** shows whether its requests arrive and why any were refused.

For other problems, [open an issue](https://github.com/mcgrizzz/Tsunagi/issues)
with your Anki version, operating system, the tool or request involved, and
Tsunagi's log file from Anki's `logs/addons/` folder. Remove API keys and
private note content first.

## Learn more

| Using AnkiConnect tools | Building an integration |
| --- | --- |
| [Compatibility notes](https://mcgrizzz.github.io/Tsunagi/parity.html) | [Build your first integration](docs/getting_started.md) |
| [Settings reference](config.md) | [API reference](https://mcgrizzz.github.io/Tsunagi/reference/) ([in Anki](docs/playground.md)) |
| [Security model](docs/security.md) | [Creating notes](docs/creating_notes.md) · [Events](docs/events.md) |
| [Benchmarks](https://mcgrizzz.github.io/Tsunagi/benchmarks.html) | [Yomitan case study](docs/api_recipes.md) · [TypeScript client](packages/typescript/README.md) |

[All documentation](docs/README.md) · [Working on Tsunagi](docs/development.md) · [Local verification](docs/development.md#tests)

## Licence

MIT ([LICENSE](LICENSE)). The AnkiConnect Shim reproduces
[AnkiConnect](https://git.sr.ht/~foosoft/anki-connect)'s API, by Alex Yatskov
(GPL-3.0): its actions, parameters and error messages, so tools built for it
keep working. The libraries Tsunagi bundles keep their own licences, shipped
beside them in `lib/shared/`. [Kiso](https://github.com/mcgrizzz/Kiso),
bundled in `tsunagi/_kiso/`, is by the same author and also MIT.
