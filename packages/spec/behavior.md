# Tsunagi client behavior

What every Tsunagi client library does, whatever its language. The
TypeScript client (`packages/typescript`) follows it; any later client
(Rust is planned) follows it too, so an app gets the same results from
either.

- This page says what a client does, in no particular language. Each
  client spells it in its own idiom: `noteType` in TypeScript is
  `note_type` in Rust, an async iterator in one may be a stream in the
  other. The behavior, the requests sent and the values returned are the
  same.
- [`cases/`](cases) holds the conformance cases: calls, the exact requests
  they send, the responses they get and what the client must return. Every
  client runs them in its tests.
- [`names.json`](names.json) is the client vocabulary that every client's
  generator reads. It names resources and operations. `readOnlyPosts`
  identifies named operations that use POST for a read even when the raw
  endpoint accepts an idempotency key.
- Each client also runs a live test against the real server in Tsunagi's
  CI (`tests/test_<language>_client.py`), covering the scenarios listed at
  the end of this page.

Each named operation needs a shared example that expects its request through the
client. Each query resource needs an example making its GET or POST query.
A raw request alone only exercises the transport. Use
`python tools/check.py` at the repository root to check coverage
and the [case format](cases/README.md) against the published API snapshot.

A change to client behavior changes this page and the cases in the same
commit, and every client follows before it lands.

## Names and values

Row types come from Tsunagi's API description
(`tests/snapshots/openapi.json`): for each list in `names.json`
`resources`, the row schema of its `GET` response. Nested objects (a
note's fields, a card's memory state) become their own types.

A wire name becomes the client's name in the language's case
(`note_type_name`, `noteTypeName`): the API keeps one vocabulary, so a
client renames nothing. Sorts are named the same way. A row's key, the field that identifies it, is `id` unless `keys` names
another (a tag's `name`, a media file's `filename`). Names in
`omit` don't exist in the client (`usn` everywhere; a note type's
`req`). Names in `selectOnly` exist only where a query names them: a note's
or card's field has `text` only through `narrow` (Narrowing a list). Nested
types are named by `nestedTypes`, row types by `types`.

**Coded values.** A field with `x-values` in the description reads and
filters by name, never by number: the value's text in the language's case
(`sibling_buried` is `siblingBuried` in TypeScript). A string field with an
`enum` reads the same way (a failure's `invalid_note` is `invalidNote`). `valueOverrides`
replaces a name: a review's `rating` 0 is null, since the row records no
answer.

**Nullable.** A field is null only where the description says
`x-nullable`, or where a value override gives null.

**Decoding a row.** The client checks every value it returns against the
description, and refuses the response (a protocol error) when:

- a selected field is missing;
- a value has the wrong type (a string for a number, a non-finite number);
- a field that can't be null is null;
- a coded field has a code the description doesn't list.

Nested objects decode the same way and use their client names.

**Generated.** From the description and `names.json`, each client generates
(and decodes every answer and event message through):

- each resource's row type and its field table (wire name, kind, values,
  nullability), its sorts and its key;
- for each operation in `names.json` `operations`: its method and path, its
  request body in wire names (so an encoder can't send a key the server
  doesn't take), and its answers by status, in client names, decoded through
  the same tables. In an answer, a field the schema doesn't require may be
  absent, and reads as null when it can be null;
- each event message (`x-events` on `GET /v1/events`): its schema, and the
  resource or events option that carries it;
- each row field's and search's `x-from`, for watching;
- the error body (`detail`, and `reason` on a 503: `busy`, `closed`,
  `syncing`).

The rest is written by hand on top: the query builder, the friendly inputs
(below) and how they map to the bodies, watching and listening. Answers are
read-only.

## Queries

Every list in `names.json` `resources` is a query, except `addons`, which
is a plain list. A query describes rows and runs nothing until one of
`take`, `page`, `iterate` or `count` is called. Every method returns a new
query; the old one is unchanged.

| Method | Effect |
| --- | --- |
| `search(text)` | Anki search (cards, notes, reviews). Replaces a previous search; `is` states stay. |
| `is(state)` | Rows in one of Anki's states (cards, notes, reviews). Several mean all must hold. |
| `where(field, operator, value)` | A filter. Several mean all must hold. |
| `orderBy(sort, direction)` | One of the resource's sorts, ascending by default. Replaces a previous order. |
| `distinctOn(field)` | One row per value of a field: the first in the order. |
| `select(fields...)` | Only these fields. The row type has exactly these. |
| `narrow(list, step)` | Only some elements of a list field, or some parts of each (below). |
| `values(field)` | Each row's value of one field, bare. |
| `take(n)` | At most `n` rows, one request. `take(0)` sends nothing. |
| `page(size = 50, total = false)` | One page, and a way to get the next. |
| `iterate(size = 100)` | Every row, a page at a time, fetched only as it is consumed. |
| `count()` | How many rows match. Reads none of them. |

Without `select`, rows have every field, as the server sends them. On cards
that renders each card's question and answer, so a client's docs say to
select what you need.

**States.** `is` takes a name from `states` in `names.json`, each one of
Anki's search states: `new`, `learning` (`is:learn`), `review`, `due`,
`buried`, `siblingBuried` (`is:buried-sibling`), `manuallyBuried`
(`is:buried-manually`) and `suspended`. They are the queue's names where both
have one. It means what Anki's search means: `due` has no field, and a note
is in a state when one of its cards is.

**Operators.** `eq` and `ne` on any single value; `gt`, `gte`, `lt`,
`lte` on numbers; `contains`, `startsWith`, `endsWith` on free text (not on
named values); `in` and `notIn` with a list. `null` only on a field that can
be null.

### Narrowing a list

`narrow(list, step)` works on a field that is a list of objects: a note's
or card's `fields`, a note type's `fields` and `templates` (every such field
in the description). `step` gets an element query with two methods, both
optional:

- `where(key, operator, value)`: the elements whose `key` is `value` (`eq`)
  or one of the values (`in`). `key` is a key of the element holding text or
  a whole number. One `where`, and only these two operators: the server
  keeps elements only by membership. `in` with an empty list keeps none.
- `select(parts...)`: only these parts of each element; without it,
  elements are whole.

```text
notes.search("note:Kiku")
  .select("id", "fields")
  .narrow("fields", f => f.where("name", "in", ["Word", "Reading"]))
  -> {id, fields: [{name: "Word", value, index}, {name: "Reading", value, index}]}

  .narrow("fields", f => f.where("name", "eq", "Word").select("name", "text"))
  -> {id, fields: [{name: "Word", text: "犬"}]}
```

- Rows have the list with only the kept elements, in the server's order (a
  note type's), each with the selected parts. A value that matches no element
  adds nothing: no placeholder, no reordering.
- The list must be in the rows: a query without `select`, or with one that
  names it. A second `narrow` on the same list replaces the first, and a
  later `select` or `values` drops every `narrow` (the rows get a new shape).
- A field's `text` (as Anki's Browser shows it: no HTML, on one line, media
  filenames kept) exists only when `select` in the step names it. Whole
  elements are `name`, `value`, `index`.
- A narrowed query can be watched like any other: its list follows the same
  resources (`x-from`), and the fingerprint is of the narrowed row.

In the request, the list's term in `select` becomes
`<wire>[<key> in [<values>]].(<parts>)`: without `where`, `<wire>[]`;
without `select` in the step, no `.(…)`. Values are JSON, comma-separated,
no spaces; `eq` sends a list of one. Parts always go in parentheses, even
one (`.(text)`), so elements stay objects. Without a query `select`, the
client sends every field of the row in wire names, in the description's
order, with the list's term in place of its name. An empty list, `[<key> in []]`, needs add-on 0.7.7; an
older one answers 400.

### The request

A query is `GET <path>` with these parameters, or, when the URL would be
longer than 2,000 characters, `POST <path>/query` with the same names in a
JSON body:

| Parameter | Value |
| --- | --- |
| `select` | Wire names, comma-separated, a narrowed list as its term (above). Left out without `select` and `narrow`. |
| `shape` | `scalar` for `values`, otherwise `object`. |
| `where` | One clause per filter, repeated: `<wire><op><value>`. |
| `search` | The Anki search, as given, then each `is` term once, in order: `(<search>) is:suspended`, or the terms alone without a search. |
| `order` | `<wire sort>:asc` or `:desc`. |
| `distinct_on` | The wire name. |
| `include` | `total` with `page(total)` and `count()`. |
| `limit` | `n`, the page size, or `0` for `count()`. |
| `cursor` | The previous page's `next_cursor`, for the next page. |

A clause's operator is `==`, `!=`, `>`, `>=`, `<`, `<=`, `~=` (contains),
`^=` (starts with), `$=` (ends with), ` in` or ` not in`. The value is
JSON: strings quoted and escaped, numbers as numbers, `true`, `false`,
`null`; a list is `[a,b]` with no spaces. A named value is sent as its code
(`queue in[-2,-3]`; `rating eq null` is `rating==0`).

### Pages

A page has its rows, whether there is a next page (`next_cursor` isn't
null), the total when asked for, and a way to read the next one with the
same query and size. A cursor the server already gave for this query is a
protocol error, so a loop can't go on forever. More rows than the limit is
a protocol error.

### Checks before sending

A client refuses these before any request, so a mistake fails at the call
(a type error in typed languages, an argument error at run time):

- a field, sort or operator the resource doesn't have, in client names;
- a value of the wrong type, or a value name the field doesn't list;
- `null` on a field that can't be null;
- `in`/`notIn` without a list, or a list with another operator;
- `values` or `distinctOn` on a list or object field;
- `is` with a state `names.json` doesn't list, or on a list that takes no search;
- `select` with no fields; `take` with a negative count; a page size below 1;
- `narrow` on a field that isn't a list of objects, or that the query's
  `select` leaves out; in the step, a key or part the element doesn't have, a
  key that holds neither text nor a whole number, an operator other than
  `eq` and `in`, a second `where`, or `select` with no parts;
- `watch` or `openBrowser` on a query they can't take (below), with the reason.

A typed client makes the last a compile error that carries the same words as
the run-time error, so the editor says why:

| Step | `watch` | `openBrowser` |
| --- | --- | --- |
| `where` | | `where() can't be shown in Anki's Browser, which takes only search() and is()` |
| `orderBy` | `orderBy() can't be watched: changes have no order (use onChange() and take())` | `orderBy() can't be shown in Anki's Browser, which takes only search() and is()` |
| `distinctOn` | `distinctOn() can't be watched: one row per value can't be kept from changes` | `distinctOn() can't be shown in Anki's Browser, which takes only search() and is()` |
| `values` | `values() can't be watched: a watch needs each row's key (use select())` | |

## Writes

Every write sends an `Idempotency-Key`: a new random key per call unless the
caller gives one. Writes are never retried by the client unless the caller
asks (Resending, below). The body is
encoded before anything else is awaited (a key provider, the network), so a
caller changing its input afterwards can't change what is sent.

| Method | Request | Returns |
| --- | --- | --- |
| `notes.create(note)` | `POST /v1/notes`, a list of one | the created note, or an item error; with `ifDuplicate: "skip"`, created or skipped |
| `notes.createMany(notes)` | `POST /v1/notes` | per-item results (below) |
| `notes.update(id, patch)` | `PATCH /v1/notes/{id}` | nothing |
| `notes.exists(note)` | `POST /v1/notes:check`, a list of one; a read, no key | whether it's saved |
| `notes.existsMany(notes)` | the same, every note | one answer per note, in order |
| `notes.check(note)` | `POST /v1/notes:check`, a list of one; a read, no key | its check |
| `notes.checkMany(notes)` | the same, every note | one check per note, in order |
| `notes.upsert(note)` | `POST /v1/notes:upsert`, a list of one | created or updated, or an item error |
| `notes.upsertMany(notes)` | `POST /v1/notes:upsert` | per-item results |
| `notes.delete(ids)` | `POST /v1/notes:delete`, `{note_ids}` | `affected` |
| `cards.<verb>(ids, ...)` | `POST /v1/cards:<verb>`, `{card_ids, ...}` | `affected` |
| `cards.answer(answers)` | `POST /v1/cards:answer`, `{answers: [{card_id, rating}]}` | `affected` |
| `media.upload(file)` | `POST /v1/media`, a list of one | the stored file, or an item error |
| `media.uploadMany(files)` | `POST /v1/media` | per-item results |
| `collection.sync()` | `POST /v1/collection:sync` | the result, after waiting for the job |
| `collection.startSync()` | the same | a handle to wait on |

The card verbs are `suspend`, `unsuspend`, `bury`, `unbury`, `forget`
(`restore_position`, `reset_counts`, both false by default), `setDueDate`
(`days`, in Anki's syntax), `changeDeck` (a name or an id), `reposition`
(`starting_from` 0, `step_size` 1, `randomize` and `shift_existing` false by
default) and `setFlag` (a flag name, sent as its code). `answer` takes a
rating name, sent as its code.

**A note's body.** `deck` and `noteType` are a name (`deck_name`,
`note_type_name`) or `{id}` (`deck_id`, `note_type_id`). `fields`, `tags`.
`duplicates` maps to `duplicate_scope` and `duplicate_scope_options` (`deck_name`, `check_children`,
`check_all_note_types`). `audio`, `video`, `picture`: lists of files, each
exactly one of `data` (bytes, sent as base64), `url` or `path`, with an
optional `filename` and `fields`. A patch sends only what was given; `tags`
replaces, `addTags`/`removeTags` add and remove, `noteType` retypes
(deprecated with the server's PATCH retype, removed in 0.8; changing note type
is `POST /v1/notes:change-note-type`, through typed raw).
Upsert adds `match` (`matchField`) and `on_match` (`fieldRules` with
`replaceIfEmpty` as `replace_if_empty`, `tagRule`, `separator`).
`create` and `createMany` can ask for card ids (`include=cards`), `upsert`
for card ids, `check` for duplicate ids. Upsert takes no files.

**Duplicates on create.** `ifDuplicate` decides what a note that duplicates a
saved one does, for every note of the call: `error` (default) sends
`include=duplicate_ids` and the duplicate is an item error naming the saved
notes; `allow` sends `allow_duplicate: true` on each note and no
`duplicate_ids`; `skip` sends `include=duplicate_ids` and turns each
`duplicate` failure with ids into `{action: "skipped", index, id, duplicateIds}`
(`id` the first saved note), and each created note into
`{action: "created", ...}`. A duplicate failure without ids, and every other
failure, stays a failure. Any other value is an argument error.

**Exists.** A note is saved when its check's `state` is `duplicate`: by the
rules a create refuses a duplicate (its first field among notes of its note
type, or the scope `duplicates` gives). Any other state is not saved, except
`invalid` (a deck, note type or field that doesn't exist), which raises an
item error with code `invalid` and the check's `reason`, as a create would.
One note and a list are separate methods everywhere (`exists`/`existsMany`,
`check`/`checkMany`, `create`/`createMany`): apps keep separate paths for one
and for a batch, and not every language overloads. An empty list sends nothing.

**Per-item results.** A batch's response has `created` (and `updated` for
upsert) and `failed`, each item with its `index`. The client returns one
result per submitted item, in input order: a success with its value (the
answer's item: a created note's `index`, `id`, `cards`, `files`), or a
failure (the answer's failure: `index`, `code` by name, `message`, and for
notes `duplicateNoteIds` and `attachment`). A missing, repeated or
out-of-range index is a protocol error, and so is a code the description
doesn't list; for a write either means the outcome is unknown.

- A single-item method returns the value, or raises the item's failure.
- A batch method raises a partial-write error carrying every result when
  any item failed (successes are not rolled back), or returns every result
  when the caller asks to collect them.
- An empty batch sends nothing.

**Outcome unknown.** When a write was sent and the client can't tell what
happened, it raises "outcome unknown" with the key, and never retries:

- the connection failed or was cancelled after sending;
- the server answered 5xx (a 503 doesn't cancel a write);
- the response can't be decoded.

**Resending.** The outcome-unknown error can send its write again.
`retry()` sends the same request (method, path, the encoded body, the same
key) and returns or raises what the original call would. Seeing the key, the
server answers the first attempt's result, waits for it while it runs, or
runs the write when the first attempt never arrived. That is safe only while
the server remembers the key, so:

- The error has `resendableUntil`: when the first attempt was sent, plus the
  key's retention (`x-retention-seconds` on the `Idempotency-Key` parameter
  in the description, 600), less 60 seconds.
- A resend sends `If-Session`: the server session the client last saw before
  the first attempt, from the `Tsunagi-Session` header every `/v1`
  response carries. When it has seen none yet, the client reads `GET /v1/health` once
  before its first write. The server answers 412 when its session differs:
  Anki restarted (the key is gone) or switched profile (the write would land
  in another collection).
- `retry()` after `resendableUntil`, or answered 412, raises "resend
  expired". The write may or may not have happened: the app checks before
  writing again (for a note, a search on its first field, or on a tag the app
  adds), and the error's message says so.
- A write sent without a key (the older raw form) has no `retry()`.

`resendIfUnknown: true`, an option of every write, resends by itself: after
1 s, then each wait twice as long up to 30 s, each attempt with its own
deadline, until an answer, `resendableUntil`, a 412, or the call's
cancellation. Then it raises what the last attempt gave: outcome unknown
(still with `retry()`), or resend expired. A job write (sync) resent gets the
same job, and waiting goes on as before.

**Sync.** `POST /v1/collection:sync` answers the result (200) or a job (202,
`job_id`). A job is polled at `GET /v1/jobs/{id}`, first after 500 ms, each
wait 1.5 times longer up to 5 s, until `done` (the result), `failed` or
`aborted` (a job error with the server's detail). Waiting has its own
deadline (120 s by default); when it passes, the client raises a wait
timeout carrying the handle, so the app can wait again. Waiting never
submits again.

**Opening windows in Anki.** Every method that opens a window starts with
`open`; each is a keyed POST that resolves with nothing once Anki shows the
window, and raises as any request does (a deck or note that doesn't exist is
an HTTP 404).

| Method | Request |
| --- | --- |
| `query.openBrowser()` on cards and notes | `POST /v1/gui:browse`, `{query}`: the query's search with its `is()` states, `deck:*` when it has none; the server answers once the Browser shows it |
| `notes.openEditor(id)` | `POST /v1/gui:edit-note`, `{note_id}` |
| `notes.openAdd(note)` | `POST /v1/gui:add-cards`: the note's body as create sends it, without duplicate options; files are stored and referenced in their fields, and nothing is added until the user confirms |
| `decks.openOverview(deck)` | `POST /v1/gui:deck-overview`, `{deck_name}` or `{deck_id}` |
| `decks.openReview(deck)` | `POST /v1/gui:deck-review`, the same |

## Errors

| Kind | When | Keeps |
| --- | --- | --- |
| HTTP error | any non-2xx answer | status, the body, `detail`, `reason`, `errors` |
| authentication | 401 | as above |
| permission | 403 | as above |
| outcome unknown | a write whose result is unknown (above) | the key, the cause, `resendableUntil`, `retry()` |
| resend expired | `retry()` or `resendIfUnknown` past the window, or after Anki restarted or switched profile | the key, why (`window` or `session`) |
| profile changed | a watch's connection came back on another profile | the old and the new profile |
| item rejected | a single-item write's item failed | the failure |
| partial write | a batch with failed items | every result |
| job failed | a job ended `failed` or `aborted` | the job id, status, detail |
| wait timeout | waiting for a job passed its deadline | the handle |
| request timeout | a request passed its deadline (30 s by default) | |
| transport | the request couldn't be made | the cause |
| protocol | a response the description doesn't allow | |

An error's message never contains server text, which can hold note
content; `detail` is there for the app to show. A client never decides
anything by matching English text.

## Access

`access()` returns a snapshot of `GET /v1/capabilities`: the versions, the
caller (`name`, `role`, `enabled`, `key`: `valid`, `unknown` or `none`,
`thisComputer`, `host`), and each operation's state. A snapshot answers
whether a client method or query is available: the client maps each method
to its operation (`notes.create` to `POST /v1/notes`, a query on cards to
`GET /v1/cards`) and reads that operation's `status`. Checks take a method or
a query, never a name. Checking never runs the operation, and a request is
never held back by a snapshot: each is checked by the server and can still
fail with a permission error.

**Kept current (`keepAccess`, on by default).** The client keeps the last
snapshot and returns it without a request while it is known to be current:

1. The first `access()` fetches the report and joins the event connection
   (below), which then always carries `access.changed`.
2. A snapshot is current when its fetch started while the connection was up
   (after `ready`) and nothing below happened since it started. Calls while a
   fetch is running share it.
3. The snapshot stops being current on:
   - `access.changed`;
   - `gap`;
   - the connection dropping, and every new `ready`;
   - a different key: the client reads its key on each `access()`, and on a
     change also reconnects the event connection with the new key;
   - a 401 or 403 answer to any request.
4. While the connection is down, nothing is current: each `access()`
   fetches.
5. `access({ fresh: true })` always fetches.

With `keepAccess` off, every `access()` fetches and joins nothing.

**`onAccessChange(listener)`.** Whenever the snapshot stops being current
because of the server (`access.changed`, `gap`, a reconnect), the client
fetches the report at once and calls the listener with the new snapshot; a
fetch that fails is not reported (the next `access()` fetches). Like every
listener (below), it completes once the connection is up. A refused key
(401) ends it with an authentication error.

`health()` reads `GET /v1/health`: the server, port, versions, the
collection's state (`ready`, `syncing`, `closed`, `busy`) and profile, and
the caller.

`requestAccess({ name, role })` sends `POST /v1/permissions:request`, keyed
like any write, with only what was given (`{}` for nothing). Anki asks the
user, so the request waits up to two minutes: its default timeout is 135
seconds, not the client's usual one. The answer is `{ permission, key, app,
role, keyRequired }`; `denied` is an answer, not an error. The key comes this
once: the app keeps it and makes a client with it. A client can ask without a
key of its own.

## The event connection

One connection to `GET /v1/events` per client, shared by every feature
that listens: the access cache, `onAccessChange`, and the features below.

- **What it asks for.** The union of what its listeners need:
  `resources=` the resources, comma-separated and sorted; `types=` `change`
  (every data event of those resources) when there are resources, plus
  `cards.answered` and `sync` when asked for; and one
  `select=<resource>:<columns>` per resource whose rows a listener wants
  with the messages, the union of their columns, sorted. With no resources
  and no types, `types=access.changed`, which needs no permission. Every
  stream gets `access.changed`.
- **Opening and closing.** It opens when the first listener joins and closes
  when the last one leaves, or on `close()`. When a listener joins that
  needs something the connection doesn't carry, the client reconnects with
  the new union; listeners already there then see a new `ready`.
- **Validating events.** Each event carries a JSON object whose `type` matches
  the event name. A `close` may carry its reason alone. Invalid JSON, a
  mismatched name or a malformed `ready`, `gap`, `access.changed` or `close`
  ends the shared connection's listeners with a protocol error. A new
  subscription can connect immediately. Allow unfamiliar event names and
  extra fields. Each listener validates the message fields it uses. A bad
  payload for a particular feature ends the affected subscription.
- **Keeping it up.**
  - `ready` gives `heartbeat_ms`; with nothing received for three of those,
    the connection is dead.
  - A dead or dropped connection, or `close` (any reason), reconnects after
    a delay: 1 s, doubling to 30 s, back to 1 s after a `ready`. `close`
    with `auth` reconnects at once.
  - Listeners learn of each drop and each `ready`.
- **The first try.** A listener that hasn't seen `ready` yet fails with the
  error when the connection can't be made (the server unreachable, a 5xx
  such as no profile open), so an awaited `watch` or `on…` call doesn't wait
  forever; drops after a `ready` are retried. A reconnect the client makes on
  purpose (a new need, a new key) doesn't count.
- **Refusals.** 401 ends every listener with an authentication error and
  closes the connection. 403 (the app may not read the collection) ends the
  listeners that needed data, with a permission error, and the client
  reconnects with what remains.
- **Subscriptions.** Each listening feature returns a subscription: `stop()`
  ends it; `done` settles when it ends: resolves on `stop()` or `close()`,
  rejects with the error that ended it otherwise. A cancellation signal can
  be given instead of calling `stop()`.

## Watching a query

`watch(handlers)` keeps an app in step with a query: every row matching its
search and filters, reported as it changes. It is on `notes`, `cards`,
`reviews`, `decks`, `noteTypes` and `tags` (the server sends no events for
media or deck presets), and not on a query with `orderBy`, `distinctOn` or
`values` (Checks before sending): changes have no order, and one row per
value can't be kept current from per-row changes. Limits don't apply; a watch covers every matching row.

```text
watch = query.watch({
  added(rows, change)     the first load (change.initial), new rows, rows that joined
  updated(rows, change)   rows whose selected values changed
  removed(keys, change)   rows deleted, or no longer matching
  status(state)           "reconnecting" when it loses Anki, "live" when it's back
  error(error)            the error that ended the watch
})
```

- Every handler is optional. Rows have the query's selected fields plus the
  resource's key (`id`; a tag's `name`), which the watch adds to the select
  when it isn't there. `removed` gets keys.
- `change` says `initial` (the first load), and who made the change when
  the server said: `by` (`ui` or `api`) and `app` (the app's name, for
  `api`); both null when the change was found by reading again.
- The call completes once the first load has been delivered, and fails with
  the error when it can't be made (a permission error when the app can't
  read the resource). It returns a subscription.
- After that, an error ends the watch only when it would repeat: 401, 403,
  a protocol error, or a handler raising. Anything else (a dropped
  connection, a 5xx, a timeout) is retried: the watch reads everything
  again after 1 s, doubling to 30 s.
- `status` is called with `reconnecting` when the watch loses the server (its
  connection drops, or a read fails and is retried), and with `live` once it
  has read everything again; only when the state changes, never before the
  first load completes. It is about the watch's link to Anki, not Anki's
  state (syncing, busy: `collection.onSync`, `health()`).
- A profile switch ends the watch with "profile changed" (the old and the new
  profile): an app's copy belongs to one profile. The watch keeps the
  profile of its first load's `ready` (`ready.profile`); a later `ready` with
  another ends it. A restart of the same profile is a read again.
- A handler may return a promise: the watch waits for it to settle before
  its next call, and messages meanwhile are gathered (Batching and order).

**What the watch keeps:** each row's key and a fingerprint of its selected
values (a hash of the row as the server sent it). Not the rows.

**Its connection need:** its resource (`notes`, `cards`, `reviews`,
`decks`, `note_types`, `tags`), plus the resources whose changes
can change its rows, from the description's `x-from`: on the list's
`search` parameter when the query has a search (what Anki's search reads:
`deck:`, `note:`, tags, card states), and on each selected field built from
another resource (a card's `deckName` from `decks`, its `fields` from
`notes` and `note_types`). The connection is shared, so a watch acts only on
messages about its own resources.

If `ready.resources` lacks the watch's own resource, the app may not read
it: the watch fails with a permission error. A related resource missing is
ignored.

**What each message does.**

| Message | Then |
| --- | --- |
| `<own>.created`, `.updated` (ids); `reviews.created`; `decks.counts` (each deck's `id`) | check those keys |
| `<own>.deleted` (ids) | `removed` for keys seen before; no request |
| cards ids on a notes watch | find their notes (`notes`, `search=cid:<ids>`, values `id`), then check those |
| notes ids on a cards watch | find their cards (`cards`, `where=note_id in[<ids>]`, values `id`), then check those |
| ids from another of its resources (cards on a reviews watch) | nothing: only that resource's `.stale` is followed |
| any `.stale` of its resources; `day.changed`; `gap`; a `ready` after a drop | read everything again |
| `sync` `started`, then `finished` | hold: gather messages, handle none; after `finished`, handle them together |
| a `ready` whose `profile` differs from the first load's | end the watch: profile changed |

**Rows with the message.** A watch on `notes`, `cards` or `reviews` whose
select is plain fields (no narrowed list, not every field) adds them to its
connection need: `select=<resource>:<their wire names>`. The server then
sends the rows with `<own>.created` and `.updated` (`reviews.created`),
under the resource's name, with the union of every listener's columns. The
watch keeps a key's row from its latest message, cut to its own fields in
its select's order, so its fingerprint matches a read's. A key whose latest
message carried no row for it (an older server, a row that couldn't be read
or is gone) is checked as below. A supplied row must be an object with a key
of the declared type. Validate scalar keys against that same field before
matching rows or building a related search. A malformed key or repeated page
cursor ends the watch with a protocol error.

Checking keys with rows:

- Without a search or filters, no request: compare the rows.
- With them, one request for which still match: the query narrowed to those
  keys, values of the key (as below). Compare only the matching rows; the
  others count as no longer matching.

**Checking keys** is one request, read in pages of 2,000: the query
(search, filters, select) narrowed to those keys. On notes and cards with a
search, the ids go into the search, `(<search>) nid:<ids>` or
`(<search>) cid:<ids>`, so Anki narrows before it searches (measured
2026-10-04 on 5,410 notes: about 15 ms against 20 ms for the filter);
otherwise a filter, `<key> in[<keys>]`. Then, for each key:

| Matches now | Seen before | Handler |
| --- | --- | --- |
| yes | no | `added` |
| yes | yes, other fingerprint | `updated` |
| yes | yes, same fingerprint | none |
| no | yes | `removed` |
| no | no | none |

**Reading everything** (the first load, and each read again): wait for the
connection's `ready`, read the query in pages of 2,000 (no order), then
compare with what was seen: new keys `added`, missing keys `removed`, other
fingerprints `updated`. A read that fails delivers nothing and is retried.

**Batching and order.** One piece of work runs at a time: a read, or a check.
Messages that arrive meanwhile are gathered and handled together next: a
read again replaces any check, deletes win over updates of the same key, and
a key's latest message gives its `by`/`app`. Handlers are called in the order
`removed`, `updated`, `added`, once per `by`/`app` within a piece of work.
When more than 10,000 keys are gathered, they become one read again instead
of a check.

**During a sync.** A watch also asks for `types=sync`, which the server
sends only to apps allowed it (the capabilities report's `sync` option on
`GET /v1/events`). From a sync's `started` to its `finished`, messages are
gathered and none is handled, so the app never sees a half-synced
collection; then they are handled together, as one piece of work. A `ready`
after a drop ends the hold (it reads everything again). An app without the
option gets no sync messages, and its messages are handled as they come.

## Listening

Methods that call a listener as things happen. Each joins the event
connection, completes once the connection is up (after `ready`), fails when
the app may not receive what it asked for, and returns a subscription.

| Method | Connection need | Calls the listener with |
| --- | --- | --- |
| `<resource>.onChange(listener)` | the resource | nothing: something changed |
| `cards.onAnswered(listener)` | `types=cards.answered` | the answer, and who answered |
| `collection.onSync({started, finished})` | `types=sync` | nothing |
| `decks.onCounts(listener)` | `resources=decks` | the decks whose due counts changed |

- **`onChange`** is on every resource Tsunagi sends events for (the ones a
  watch is on). Each of the resource's messages counts (created, updated,
  deleted, stale), and so do `day.changed` (Anki's day changed), `gap` and a
  `ready` after a drop. Messages that arrive while the listener is still
  running (until the value it returns settles, when it returns one) are one
  more call afterwards, not one each.
  It doesn't follow related resources: for "the 20 newest, kept current",
  run the query again in the listener.
- **`cards.onAnswered`**: the `cards.answered` message in client names and
  values: `cardId`, `rating`, `interval`, `due`, `queue` by
  name, `memoryState` (`{stability, difficulty}` or null), who answered
  (`by`, `app`), and `ts`. Every card answer, in Anki or through
  either API. Needs the capabilities report's
  `operations["GET /v1/events"].options["cards.answered"]` to be available;
  otherwise it fails with a permission error carrying the report's reason.
- **`collection.onSync`**: `started` and `finished` for each sync's `phase`.
  Needs the `sync` option, like `cards.answered`. An unknown phase is a protocol
  error for both sync listeners and watches. Never release pending changes on
  an invalid phase.
- **`decks.onCounts`**: `[{deckId, newCount, learnCount, reviewCount,
  totalInDeck}]`, from `decks.counts`. Fails with a permission error when
  `ready.resources` lacks `decks`.

`onChange` fails like `onCounts` when `ready.resources` lacks its resource.

## Transport

- The base URL is an HTTP(S) server root without credentials, query or
  fragment; a path prefix is kept (a reverse proxy). Requests stay under
  `<root>/v1/`.
- The key goes in `X-Api-Key`, read again for every request (it may
  rotate), never in a URL.
- Redirects are refused; cookies are never sent.
- `raw.request(route, {path, query, body})` reaches every operation in the
  API description by its route, `"METHOD /v1/path"` with path parameters in
  braces (`"PATCH /v1/notes/{id}"`), generated from the description: path
  and query parameters and the body in wire names, typed where the language
  allows. It answers the status, headers and the JSON undecoded, in wire
  names, its type chosen by the status. A write the description gives an
  `Idempotency-Key` is keyed like the client's own writes; a read (`GET`, or
  a `POST …/query`) sends no key. A path parameter is one encoded segment;
  empty, `.` or `..` is refused before sending. Nothing is retried unless
  asked: `resendIfUnknown` and the error's `retry()` work on keyed raw writes
  as on the client's own.
- `raw.request(method, path, options)`, the older form, is deprecated: untyped,
  for routes newer than the client; a write sends a key only when the caller
  gives one.

## Live scenarios

Each client's live test, against the real server on a fresh collection,
covers at least:

- access and health of a keyless local caller;
- creating notes, one with a file, a batch with a duplicate (its duplicate
  ids), an update, a check, an upsert;
- queries with each operator kind, through `GET` and `POST /query`, paged
  and iterated, `count`;
- a narrowed query: note fields by name, with and without parts, with
  `text`, and an empty `in`;
- a write resent with `retry()` after an outcome-unknown error answers the
  first attempt's result (one note created);
- every resource read whole (no `select`), and each of its sorts;
- named values both ways (flag, queue, rating, review type);
- card verbs, a media upload, a note delete;
- a watch's first load on a search, and `onChange` subscribing;
- `access()` served from the cache, and `onAccessChange` called after a
  role change;
- a card answer heard by `cards.onAnswered` (with the Everything role).

Changes reach watches and `onChange` through Anki's operation hooks, which
only a running Anki fires; the test server doesn't. The scenarios in
`cases/` cover them, and a release is checked on a desktop Anki: a watch on
a search sees a note added, edited, losing its tag and deleted.
