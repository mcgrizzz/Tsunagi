# Conformance cases

Each JSON file here holds `cases`: a client call, the HTTP exchanges it must
make, and what it must return. Every client runs all of them (the TypeScript
runner is `packages/typescript/test/spec.test.mjs`).

The cases are written in `source/<name>.py` and built into `<name>.json`,
one case per line, by `source/build.py`. Each Python file in `source/` except
`build.py` defines a nonempty `cases` list with names unique within that file.
The builder discovers the suites, so adding a file is enough. The JSON is
generated locally. In `packages/typescript`, `npm test` runs `npm run cases`
first. The runner checks both the filenames and the full contents before
using the JSON. After renaming or deleting a suite, remove its old JSON file.

From the repository root, run `python tools/check.py` to check
the [contract](contract.py) in memory or `python packages/spec/cases/source/build.py --check`
to compare existing generated files without writing them. A new client should
build the cases, run this comparison and execute every case. A mock can answer
a route the server lacks, so typed raw routes, requests and query parameter
names are checked against OpenAPI. A legacy raw call with a separate method
and path can still exercise a newer server. Response bodies can be deliberately
invalid to test decoding. The source checker validates the shape of the
case. Each client runner must reject unknown query runners and compare
the actual error kind with the one requested.

```json
{
  "name": "a named value filters by its code",
  "call": { "query": "cards", "steps": [["where", "queue", "eq", "suspended"], ["select", "id"]], "run": ["take", 5] },
  "exchanges": [
    { "request": { "method": "GET", "path": "/v1/cards", "query": { "select": "id", "shape": "object", "where": ["queue==-1"], "limit": "5" } },
      "response": { "status": 200, "body": { "items": [{ "id": 1 }], "next_cursor": null, "stats": {} } } }
  ],
  "result": [{ "id": 1 }]
}
```

**`call`** is one of:

- `{ "query": <resource>, "steps": [[method, ...args]], "run": [runner, ...args] }`:
  a query built with the steps in order, then run. Runners: `["take", n]`;
  `["page", {size, total}]` (the result is `{items, hasMore, total}`);
  `["pages", {size}]` (every page read with `next`, the result their items
  in order), `["count"]` and `["openBrowser"]`.
- `{ "method": "notes.create", "args": [...] }`: a client method, by its
  path from the client object.

Names are the client's, in camelCase (`noteType`, `createMany`,
`idempotencyKey`). A client in another case converts them, in calls and in
results, except inside a raw request's `path`, `query` and `body` and its
answer's `data`, which are the server's names. `{"$bytes": "<base64>"}` in an
argument is a byte array. `{"$steps": [[method, ...args], ...]}` is a function
that makes those calls on what it is given, in order: `narrow`'s step.

The builder checks the instructions before running cases, including cases expecting
an argument error. Both `steps` and nested `$steps` accept an empty list. Each entry
must be a list starting with a nonblank method name. For example, `[{}]` fails during
generation. `[["select"]]` reaches the client so a case can test missing arguments.

**`exchanges`**, in order. Each `request` lists:

- `method` and `path` (after the base URL);
- `query`: every query parameter, a string or a list of strings for one
  repeated; none other may be sent;
- `body`: the JSON body, compared as JSON; left out means no body;
- `keyed`: `true` when an `Idempotency-Key` must be sent, `false` when none
  may be sent, or a string for an exact key. Omission means no key.
  The named note checks are reads, even though they use POST.
- `ifSession`: the `If-Session` a resend must send; left out, none may be.

Each `response` has a `status` and a JSON `body` (or `text` for a non-JSON
body), always sent with `content-type: application/json` unless `text`, and
`headers` when it has more (`Tsunagi-Session`). A client that has seen no
session reads `GET /v1/health` before its first write (behavior.md,
Resending), so the cases show that exchange.
The call must make exactly these requests, no more.

**The outcome** must have exactly one of `result` and `error`. Write
`"result": null` for a call that succeeds without returning a value.
An error has the form `{ "kind": <kind>, ...fields the error must have }`.
Kinds: `argument` (refused before sending), `http`, `authentication`,
`permission`, `outcomeUnknown`, `resendExpired`, `itemRejected`,
`partialWrite`, `jobFailed`, `protocol`, and `profileChanged` (a watch's error).

**`client`**, optional: constructor options for the case
(`maxGetUrlLength` and `keepAccess`).

## Scenarios

Features that listen (the access cache, `onAccessChange`, watches) are
scenarios with a `script` of steps run in order, with a clock the runner moves.
Give every call a unique name before using it. Check the outcome with `settle`
or observe its listener with `heard`. Even when `calls` is empty, the subscription must
start successfully unless a `settle` step explicitly expects its error. Checking startup
does not wait for the subscription to end. Each step performs exactly one action.

```json
{
  "name": "access is answered from the last report while the connection is up",
  "script": [
    { "call": { "method": "access" }, "as": "first" },
    { "expect": { "method": "GET", "path": "/v1/events", "query": { "types": "access.changed" } }, "stream": true },
    { "send": [{ "event": "ready", "data": { "type": "ready", "resources": [], "heartbeat_ms": 15000 } }] },
    { "expect": { "method": "GET", "path": "/v1/capabilities" }, "response": { "status": 200, "body": "…" } },
    { "settle": "first", "result": { "role": "Reader" } }
  ]
}
```

| Step | Meaning |
| --- | --- |
| `call`, `as` | Start a call without waiting for it; `as` names it. With `query` and `steps`, `method` is called on that query. A method that takes a listener gets a recording one, named by `listener`: for `watch` (`added`, `updated`, `removed`, `status`) and `onSync`, named handlers recorded as `[name, ...arguments]` (`["error", kind]` for `error`). |
| `expect`, then `response` or `stream` | A request the client must have made by now (any pending one that matches `method` and `path`), checked like an exchange's request, plus `key`: the `X-Api-Key` it must carry. `stream: true` answers with an open event stream. |
| `send` | Messages on the open stream: `{event, data}`, or `{comment}`. |
| `end` | The open stream ends. |
| `retry`, `as` | The named call failed with outcome unknown: call its `retry()`; `as` names the new call. |
| `wait` | Move the clock (timers and the date) this many milliseconds. |
| `quiet` | No request is pending. |
| `settle`, then `result`, `error` or `ok` | Wait for a named call. With `done: true`, wait for its subscription's `done`. `ok: true`: it must succeed, whatever it returns. |
| `stop` | Stop the named call's subscription. |
| `heard`, `calls` | What a recording listener was called with since the last `heard`: each call's argument, the list of them when there are several, `null` when none. |
| `setKey` | The client's key provider returns this from now on. |
| `close` | The client's `close()`. |

An access snapshot, as a result or a listener argument, is compared as
`{ "role": <caller role> }`, and a raw request's answer as
`{ "status": <status>, "data": <JSON> }`. Unless the case says otherwise, the client is
made with the key `k1`. At the end, no request may be pending.
