# Tsunagi guardrails

**Ordinary feature work should require zero edits to the checks.** Add the feature,
register it where the application needs it and test what it does. If several similar
features need changes to a checker, simplify the checker or the application boundary.

Run **`python tools/check.py`** from the repository root. It runs offline after [setup](development.md#set-up).
Use `--write` to format files after lint and the source checks pass.

| Check | Where to change policy | Also runs on focused pytest runs |
| --- | --- | --- |
| Python lint and formatting | [Ruff configuration](../pyproject.toml) | No |
| Shared Python types | [ty configuration](../pyproject.toml) | No |
| Handler registration, Qt discovery and shared client cases | [Registration](../tools/check_registration.py) and [case format](../packages/spec/cases/README.md) | Yes |
| Module placement, imports, Anki access and undo | [Layer rules](../tools/check_architecture.py) | Yes |

Even `python -m pytest tests/test_route_factory.py` exits with a failure if a new shared
module imports an adapter. The [pytest hook](../tests/conftest.py) runs these source checks
once after otherwise successful tests. Collection alone skips them. See
[development](development.md#tests) for running real Anki, Qt and client tests.

## Python style

The [local command](../tools/check.py) runs lint before formatting. Direct `ruff format`
can still merge strings. `ruff check --fix` leaves adjacent strings for you to resolve.
`ISC001` covers single lines. `ISC004` also checks multiline lists, tuples and sets.

```python
["read:cards" "read:notes"]   # Two adjacent literals become a single permission.
["read:cards", "read:notes"]  # Two permissions.
```

For one long item split over several lines, wrap that item's strings in parentheses.
The pinned Ruff version needs lint preview for `ISC004`. Preview rules require explicit selection.

- Ruff targets 100 columns. When upgrading Ruff, update the [setup command](development.md#set-up)
  and the dev dependency together. Review `ruff format --diff .` before applying changes.
- Keep callback signatures intact. The [AnkiConnect registry](../tsunagi/http/compat/registry.py)
  supplies one positional argument even to `def count(_params)`. Keep names passed by keyword.
- Choose `zip(..., strict=True)` for matching inputs and `subprocess.run(..., check=True)`
  for required commands. An explicit `False` needs a reason. Prefer immutable class defaults
  or factories. The [FSRS model](../tsunagi/shared/schemas/fsrs.py) preserves its list default
  because it appears in the API description.
- Catch expected failures by type in shared code. Report unexpected failures at worker and
  UI boundaries. Explain intentional fallbacks beside a rule-specific `# noqa`. Ruff detects
  redundant suppressions. Include a diagnostic code in `# type: ignore` too.

## Shared Python types

`ty check --error-on-warning` checks all of `tsunagi/shared`, including new files.
It uses the pinned libraries in `lib/shared` and the development interpreter. The
host-dependent adapters and HTTP layer are outside this check.

The [planner](../tsunagi/shared/planning.py) builds a `FetchPlan` for a single fetch or
an `IdPlan` for paged reads. An `IdPlan` requires both ID lookup and row loading.
For example, `IdPlan("scan", find_ids=lookup)` fails until you supply `hydrate`.

Use ordinary Python syntax for dynamic framework operations. The
[route factory](../tsunagi/shared/route_factory.py) explains two rule-specific
`ty: ignore` comments beside the runtime signature and generated page model.
Blanket and unused ty ignores fail the local check. Keep the OpenAPI snapshot test
for behavior that depends on those generated signatures and models.

## Architectural boundaries

Handlers own request validation, permissions and responses. Adapters own Anki objects,
thread dispatch, undo and database access. Shared code can build SQL and pass values.
The [statistics route](../tsunagi/http/v1/statistics.py) calls
[its adapter](../tsunagi/adapters/anki/statistics.py) without receiving a collection.

```python
# Inside an adapter
@as_query_op
def count(col):
    return col.db.scalar("select count(*) from cards")

# Inside a handler
total = count()
```

- `ALLOWED` lists dependencies by layer. Native and compatibility handlers stay separate.
  `WIRING` contains the application entry points. Bundled Kiso code is excluded.
- `SETTINGS_IMPORTS` permits the settings UI to show the live URL and restart the server.
  Removing the last use of a permitted import flags its exception for removal.
- Import Qt through `aqt.qt` in adapters. The [sync handler](../tsunagi/http/v1/collection.py)
  calls `start_sync(on_done)`. Its [adapter](../tsunagi/adapters/anki/collection.py) uses
  `@on_main` to dispatch the operation.
- The [architecture checker](../tools/check_architecture.py) owns host imports. Run
  `python tools/check_architecture.py` for this check alone. Standalone Ruff covers style
  and lint. The combined command and focused pytest runs include the architecture check.
- Keep collection callbacks in adapters, as in the [FSRS job](../tsunagi/adapters/anki/fsrs.py).
  The checker flags `col.db`, `getattr(handle, "db")` and `handle.execute(sql)` outside
  adapters. A zero-argument `plan.execute()` is allowed. These are syntax checks. They can
  miss an aliased method or flag an unrelated `command.execute(payload)`.
- In adapters, use `col.update_card(card)`. Omit the `skip_undo_entry` keyword throughout
  Tsunagi. Skipping undo can clear earlier entries. The [undo tests](../tests/test_undo_kept.py)
  also exercise actual writes and undo against an Anki collection.

## Registration

| Add a file | Ordinary feature work |
| --- | --- |
| `tsunagi/http/v1/search.py` | Import its router and mount it once in [app.py](../tsunagi/app.py). |
| `tsunagi/http/compat/actions/search.py` | Import the module in [actions](../tsunagi/http/compat/actions/__init__.py) and register each local `ac_name` under `name`. |
| `tools/check_search.py` | Import the Qt harness. The [runner](../tools/qt_checks.sh) discovers the script automatically. |
| `packages/spec/cases/source/search.py` | Define a nonempty `cases` list with unique names. The [builder](../packages/spec/cases/source/build.py) discovers it. |

The two handler directories use flat files and explicit imports. The [registration tests](../tests/test_registration.py)
also inspect the loaded app. Use `python tools/check_registration.py --list-qt` to see the
automated checks in execution order. Scripts importing `qt_smoke`, `kiso_dev`, `aqt` or
`PyQt6` run in individual processes. Review `MANUAL_QT` before adding a check that needs
manual setup. Stale entries fail verification.

## Shared client behavior

The [contract checker](../packages/spec/cases/contract.py) compares example requests with
[OpenAPI](../tests/snapshots/openapi.json) and the [client vocabulary](../packages/spec/names.json).
A named operation needs a matching request in a non-raw case. A resource with a `select`
query parameter needs a GET or POST query example. A single route may serve several
methods, so test each distinct behavior.

The [case format](../packages/spec/cases/README.md) describes outcomes, scripts and key
expectations. Run `npm test` in `packages/typescript` to regenerate and execute the cases.
The runner checks subscription startup even when a listener expects no events.
Keep malformed response bodies when testing a decoder. Only the legacy raw method-and-path
form can target a route absent from the snapshot.

## TypeScript client

In [packages/typescript](../packages/typescript/package.json), use Node 22.12 or newer.
Run `npm ci` after checkout or a lockfile change. **Run `npm test` for a client change.**
The Python command checks the shared examples. The client command checks formatting,
builds the package, checks types, runs type-aware lint and executes the Node tests.

- `npm run format` formats source, examples, tests and scripts. The
  [Oxfmt configuration](../packages/typescript/.oxfmtrc.json) targets 100 columns.
  Generated files are excluded. Use `npm run format -- --check` for a read-only check.
  If an example changes, keep its Markdown snippets in sync. The
  [documentation test](../packages/typescript/test/readme.test.mjs) checks them against
  the compiled examples.
- `npm run check` builds from the current API snapshot and checks all TypeScript in
  `src/`, `test/` and `examples/`. The [public type tests](../packages/typescript/test/types.ts)
  import `tsunagi-client` through its package exports. Edit the generator or its inputs
  to change generated code. Each build replaces `src/generated.ts` and `dist/`.
- [Oxlint](../packages/typescript/.oxlintrc.json) rejects dropped promises, explicit
  `any` and blanket TypeScript suppressions in handwritten source. For example,
  `anki.cards.suspend([1]);` drops the outcome of a write. Use
  `await anki.cards.suspend([1]);` to observe failures or return the promise to the caller.
  A `void` prefix alone still fails.
- In handwritten client source, typed lint rejects unsafe uses of `any`, redundant casts
  and some contradictory non-null assertions. Assign untrusted JSON to `unknown` and check
  it before using it. The [array guard](../packages/typescript/src/array.ts) preserves
  the element types of read-only inputs while checking JavaScript callers at runtime.
- [Named decoders](../packages/typescript/src/decode.ts) infer the result from the schema.
  For example, `decodeAs("SyncResult", payload)` cannot satisfy a parameter of type
  `Health`. The [generator](../packages/typescript/scripts/generate.mjs) derives this
  mapping from the same objects as the decoder tables.
- Use a described `@ts-expect-error` in a negative type test. If an invalid call
  becomes accepted, TypeScript reports the unused directive. Keep runtime checks on
  external data. Type assertions can still be wrong.

After the build, run `python -m pytest -q tests/test_typescript_client.py` from the
repository root in the Anki development environment for the real-server test.

The [event connection](../packages/typescript/src/events.ts) checks the event name
against the JSON body before routing it. The [watch](../packages/typescript/src/watch.ts)
uses the generated key field for both event rows and scalar lookups. Keep valid and
malformed cases together in the [shared watch tests](../packages/spec/cases/source/watch.py).
For example, a string `"1"` where the server promised a number must end the watch
with a protocol error. Reporting note 1 as removed would give the app a false change.

### TypeScript module boundaries

- In `src/`, import names from the module that defines them. Avoid the package root,
  `index.js`, `dist/` and namespace imports. Use `import type { Health } from "./generated.js"`
  when you only need the type. With the current compiler settings, an inline type-only
  import can still load a JavaScript module.
- The [source lint rules](../packages/typescript/.oxlintrc.json) reject circular imports
  and Node built-ins in the browser client. Tests and generator scripts may use Node.
  When two modules need a shared operation, give it a home both can import directly,
  as with the [cancellable delay](../packages/typescript/src/pause.ts).
- Consumers import from `tsunagi-client`. Add public values and types by name in
  [the package entry point](../packages/typescript/src/index.ts). Wildcard re-exports
  fail lint. A [package test](../packages/typescript/test/api-rules.test.mjs) checks
  that the manifest exposes only the root. Internal helpers can stay internal even
  when other source files import them.

## When a rule should change

1. Reproduce a real mistake and a nearby legitimate example. Check both.
2. First try removing the opportunity for the mistake or using an existing tool.
3. Derive requirements from the application, file tree or specification. Avoid parallel lists.
4. Change a custom check only for a lasting convention. If it needs frequent exceptions,
   narrow or remove it. Keep examples with the tests and update this guide only when
   the workflow or policy changes.
