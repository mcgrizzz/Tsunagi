# Listen for changes in Anki

[← Documentation](README.md)

`GET /v1/events` tells your app when something in the collection changes, so
it can update without polling.

```sh
curl -N 'http://127.0.0.1:7777/v1/events?resources=notes'
```

Add a note in Anki or through the API, and this arrives:

```text
event: ready
data: {"type":"ready","session_id":"5f0c…","profile":"User 1","after_seq":0,"ts":1790000000000,"resources":["notes"],"heartbeat_ms":15000}

event: notes.created
id: 5f0c…:1
data: {"type":"notes.created","ids":[1790000000123],"by":"ui",…}
```

`ready` means you're connected: load the data you show now. After that, each
message names what changed and gives the IDs. Fetch what you need through the
normal API, or [get the rows with the message](#get-the-rows-with-the-message).

If your app has a key, add `-H 'X-Api-Key: <key>'`. Use your port if it isn't
`7777`.

## Keep a list up to date

One listener per message keeps a note list current. `loadAll`, `loadNotes` and
`removeNotes` are your app's own functions: they call `/v1/notes` and update
what you show.

```js
const events = new EventSource("http://127.0.0.1:7777/v1/events?resources=notes");
const ids = (message) => JSON.parse(message.data).ids;

events.addEventListener("ready", () => loadAll());          // connected: load your list
events.addEventListener("notes.created", (m) => loadNotes(ids(m)));
events.addEventListener("notes.updated", (m) => loadNotes(ids(m)));
events.addEventListener("notes.deleted", (m) => removeNotes(ids(m)));
events.addEventListener("notes.stale", () => loadAll());    // changed, but not which
events.addEventListener("gap", () => loadAll());            // messages were missed
```

`loadNotes` asks for just those notes:
`GET /v1/notes?where=id in [123,456]&select=id,fields,tags`. A browser
`EventSource` can't send headers, so if your app has a key, add
`&api_key=<key>` to the events URL. `EventSource` also reconnects by itself,
and `ready` then reloads the list.

Two things to watch:

- **Overlapping loads.** A message can arrive while a load is still running.
  Let only the newest load update your list, so an older response doesn't
  undo a newer one.
- **Searches.** If your list is a search, a note can leave or join it without
  a `notes.*` message you'd act on: an updated note may no longer have your
  `tag:verb`, a renamed deck changes `deck:Japanese` results, and answering
  cards changes `is:due`. Listen to each kind of thing your search names (for
  example `resources=notes,decks`), and when in doubt run `loadAll()` instead
  of `loadNotes(ids)`. When Anki's day changes, `is:due` matches other cards
  though no card changed: `day.changed` comes then, so run `loadAll()` on it.

### With the TypeScript client

The [TypeScript client](../packages/typescript/README.md)'s `watch` does all of
this for you:

```ts
await anki.notes.select("id", "firstField").watch({
  added: (notes, change) => (change.initial ? showAll(notes) : showNotes(notes)),
  updated: (notes) => showNotes(notes),
  removed: (ids) => removeNotes(ids),
});
```

- It loads the list, then reads only the notes each message names. When you
  select plain fields, as here, the notes come with the message instead
  ([below](#get-the-rows-with-the-message)), and with a search it only asks
  which of them still match.
- It reads everything again after `.stale`, `gap`, a reconnect, or Anki's
  day changing.
- With a search, it also listens to what the search depends on (decks for
  `deck:`, cards for card states), and moves notes in and out of your list.
- `updated` comes only when a field you selected changed.

## Get the rows with the message

If your app does something with each new or changed note, have the notes come
with the message instead of fetching them. Add `select=notes:` and the columns
you want, as you'd write them for `GET /v1/notes?select=`:

```sh
curl -N 'http://127.0.0.1:7777/v1/events?resources=notes&select=notes:fields,tags'
```

```text
event: notes.created
id: 5f0c…:1
data: {"type":"notes.created","ids":[1790000000123],"notes":[{"id":1790000000123,"fields":[{"name":"Front","value":"犬","index":0},{"name":"Back","value":"dog","index":1}],"tags":["mined"]}],"by":"ui",…}
```

- `notes.created` and `notes.updated` then carry `notes`: the rows
  `GET /v1/notes?where=id in [...]&select=id,fields,tags` would return. `id` is
  always included.
- Every save sends the whole row, and Anki's editor saves as you type. Name
  only the fields you use, as on GET:
  `select=notes:fields[name in ["Front"]].value,tags` sends
  `{"id":…,"fields":["犬"],"tags":["mined"]}`.
- Cards and reviews work the same way, each with its own columns:
  `select=notes:fields&select=cards:queue,due&select=reviews:rating`. Cards
  come on `cards.created` and `cards.updated`, reviews on `reviews.created`.
- The rows are read when the message is sent, so they're current. A note
  deleted by then isn't listed, and its `notes.deleted` follows.
- Your app needs to be allowed to read that kind of thing (**read:notes**,
  **read:cards**, **read:reviews**). Columns the rows don't have are refused
  when you connect, as `GET /v1/notes` refuses them.
- If Tsunagi couldn't read the rows, the message comes without them: fetch the
  `ids` as usual. Messages without IDs (`.stale`, `gap`) never carry rows.

## Choose what to receive

| You want | Ask for |
| --- | --- |
| Every change to notes | `?resources=notes` |
| Notes and cards | `?resources=notes,cards` |
| New and changed notes, with their fields and tags | `?resources=notes&select=notes:fields,tags` |
| Only note deletions | `?types=notes.deleted` |
| Card answers | `?types=cards.answered` |
| Sync start and finish | `?types=sync` |
| Due counts for a deck list | `?types=decks.counts` |
| Only to know when your access changes | `?types=access.changed` |
| One add-on's event | `?types=addons.hitoiki.set_done` |
| Every add-on's events | `?resources=addons` |

To keep a list up to date, ask for the whole resource (`resources=notes`). An
exact type such as `types=notes.deleted` leaves out `notes.stale`, so it can
miss a deletion Tsunagi couldn't give IDs for.

Your app must be allowed to read the collection, except to receive only
`access.changed`. Card answers (`cards.answered`, `reviews.created`) go only to
apps whose role allows **Each card you answer**; of the built-in roles, only
Everything does. Add-on events need **read:addons**. `GET /v1/capabilities`
lists what the stream would send your app ([discovery](capabilities.md)).

## Add-on events

Other add-ons can send their own events through Tsunagi
([for add-on authors](addon_providers.md#events)). Each is named
`addons.<provider>.<event>` and carries the add-on's data in `payload`:

```text
event: addons.hitoiki.set_done
data: {"payload":{"deck":"Japanese","count":20,"goal":20,"ms":512000},"type":"addons.hitoiki.set_done",…}
```

The add-on's own documentation says what its events mean. Asking for an
event that no installed add-on declares answers 422. Add-on events come on a
stream without filters, and with `resources=addons`; `types=change` and the
other resources leave them out.

## Know when your access changes

`access.changed` means what your app may do might have changed: fetch
`GET /v1/capabilities` again. Every stream gets it, whatever you asked for:

- When your app's key, role or the role's permissions change, it comes just
  before `close` with reason `auth`. Reconnect, then fetch the report.
- When add-on actions are enabled or disabled, or FSRS is turned on or off in
  Anki, it comes on the open stream, which keeps going.

It carries no details, only `type` and `ts`. An app that wants no other
messages can open `?types=access.changed`; that needs no permission, like the
capabilities report.

## The messages

| Message | Means |
| --- | --- |
| `notes.created` | These notes were added. |
| `notes.updated` | These notes changed. |
| `notes.deleted` | These notes are gone. |
| `notes.stale` | Some notes changed, but Tsunagi can't say which (after an undo or a sync, for example): reload the notes you show. |
| `cards.created`, `cards.updated`, `cards.deleted`, `cards.stale` | The same, for cards. |
| `cards.answered` | A card was answered, in Anki or through the API: which card, the button, and the card's new interval, due date and memory state. |
| `reviews.created` | Rows were added to the review history. Includes their IDs. |
| `sync` | A sync started or finished. |
| `decks.counts` | A deck's new, learning or review counts changed. |
| `day.changed` | Anki's day changed: a new day started, or changing **Next day starts at** moved it. Searches relative to today (`is:due`, `is:buried`, `rated:1`, `prop:due=0`) can now match other cards, though no card changed: run them again. Every stream that receives changes gets it, whatever its `resources`. |
| `decks.stale`, `note_types.stale`, `tags.stale`, … | That kind of thing changed. |
| `addons.<provider>.<event>` | An add-on sent one of its events ([above](#add-on-events)). |

One change can produce several messages. Deleting a note sends
`notes.deleted` with its ID and `cards.deleted` with its cards' IDs, because
its cards went with it. A note list only needs the `notes.*` messages, and a
card list only the `cards.*` ones. Answering a card, in Anki or through either API, sends `cards.answered` for the
card and `reviews.created` for the row it added to the review history. Setting
a due date or forgetting a card also adds a row, so it sends `reviews.created`
but not `cards.answered`.

<details>
<summary>What every message contains</summary>

```text
event: notes.updated
id: 5f0c…:42
data: {"by":"api","app":"Yomitan","anki":{"changes":["note","mtime","browser_table","note_text"],"label":"Update Note"},"type":"notes.updated","ids":[123],"seq":42,"session_id":"5f0c…","ts":1790000000000}
```

| Field | Meaning |
| --- | --- |
| `type` | The message name, also sent as `event:`. |
| `ids` | The IDs that changed. Not on `.stale`. |
| `notes`, `cards`, `reviews` | With `select`: the rows `ids` names ([above](#get-the-rows-with-the-message)). |
| `by` | `api` for changes made through either API, `ui` for changes made in Anki. |
| `app` | For changes made through the API: the app that made them. A dashboard can tell its own writes from another tool's. |
| `seq`, `session_id`, `ts` | Order, server session and time (milliseconds). The `id:` line is `session_id:seq`. |
| `anki` | Anki's own description of the change. For debugging; don't rely on it. |

Other messages:

```text
event: cards.answered
data: {"by":"ui","card_id":1700000000001,"rating":3,"interval":12,"due":20512,"queue":2,"memory_state":{"stability":14.2,"difficulty":5.1},"type":"cards.answered",…}

event: sync
data: {"phase":"started","type":"sync",…}

event: decks.counts
data: {"decks":[{"deck_id":1,"new_count":20,"learn_count":3,"review_count":41,"total_in_deck":1280}],"type":"decks.counts",…}
```

`rating` is 1 Again, 2 Hard, 3 Good, 4 Easy. `memory_state` is `null` for cards
FSRS hasn't scheduled. `sync` comes with `phase` `started`, then `finished`.
`decks.counts` lists only the decks whose counts changed.

</details>

<details>
<summary>When messages arrive, and which changes give IDs</summary>

Changes made through the API are announced immediately. Changes made in Anki
(the Browser, the editor, the Add dialog, the reviewer) are announced about
half a second after they stop; while you type, once typing pauses for two
seconds.

| Change | Message |
| --- | --- |
| Create notes through either API | `notes.created`, and `cards.created` for their cards |
| `POST /v1/notes:upsert` | `notes.created` and `notes.updated`; new cards as `cards.stale` |
| Update notes, or add or remove their tags, through either API | `notes.updated`, and `cards.created` for any cards a field edit makes |
| Delete notes through either API | `notes.deleted`, and `cards.deleted` for their cards |
| Delete a deck through either API | `cards.deleted` for its cards and its subdecks' cards (a filtered deck's go home: `cards.updated`), `notes.deleted` for notes left without cards, `notes.updated` for notes that kept some |
| Remove a card template through either API | `cards.deleted` for its cards, `cards.updated` for later templates' cards (renumbered), `notes.updated` for their notes |
| Add a card template, or change a template's front (also by find and replace), through either API | `cards.created` for the cards it makes, `notes.updated` for their notes |
| Reorder card templates through either API | `cards.updated` for the renumbered cards |
| Change notes' note type through the API | `notes.updated`, and `cards.created`, `cards.updated` and `cards.deleted` for their cards |
| Answer cards through either API | `cards.updated`, and `reviews.created` for the rows it added |
| Forget cards or set their due date through either API | `cards.updated`, and `reviews.created` for the rows it added |
| Suspend, bury, flag or move cards through the API | `cards.updated` |
| Changes made in Anki | `notes.*`, `cards.*` and `reviews.created`, with IDs |
| Undo in Anki | `.stale` for what it touched (undo restores rows as they were, so they can't be found by what changed) |
| A sync | `.stale` for everything (Anki reports that anything may have changed) |
| More than 1,000 IDs from one operation | `.stale` |

An operation that changes nothing sends nothing. Changes other add-ons make
without telling Anki are reported with the next change Anki does announce.

</details>

<details>
<summary>Connection messages</summary>

- `ready`: you're connected. Sent first on every connection. `heartbeat_ms`
  is how often the server sends a heartbeat (15000): if nothing arrives for a
  few of those, treat the connection as dead and reconnect.
- `gap`: your connection fell behind and `discarded` messages were lost.
  Reload what you show.
- `access.changed`: fetch `GET /v1/capabilities` again
  ([above](#know-when-your-access-changes)).
- `close`: the server ended the stream. `reason` is `profile_closed` (the
  profile was closed; reconnect with a backoff until one is open again),
  `auth` (your key or permissions changed; reconnect), `shutdown`, or
  `timeout` / `max_events` if you asked for a limit.

Missed messages aren't replayed after a reconnect: load your data again on
the new `ready`. A new `session_id` means a new server session: Anki
restarted, or, when `ready`'s `profile` differs too, switched profile.

</details>

<details>
<summary>Reading the stream without a library</summary>

The stream is standard
[Server-Sent Events](https://html.spec.whatwg.org/multipage/server-sent-events.html).
A short stream, as sent:

```text
retry: 3000

: connected

event: ready
data: {"type":"ready","session_id":"8839…","profile":"User 1","after_seq":0,"ts":1790894419127,"resources":[],"heartbeat_ms":15000}

event: sync
id: 8839…:1
data: {"phase":"started","type":"sync","seq":1,"session_id":"8839…","ts":1790894419219}

: ping

event: close
data: {"reason": "timeout"}

```

- Lines end in a single LF; a blank line ends each message.
- The stream starts with `retry: 3000` (reconnect after 3 seconds) and a
  `: connected` comment.
- Each message has an `event:` line, then an `id:` line on all but `ready`,
  `gap`, `access.changed` and `close`, then exactly one `data:` line holding a
  JSON object.
- Lines starting with `:` are comments. `: ping` is the heartbeat, sent every
  `heartbeat_ms`; skip it.
- `close` is the last message, and its `reason` says why.

</details>

The [interactive reference](playground.md) lists every filter and field under
**GET /v1/events**.
