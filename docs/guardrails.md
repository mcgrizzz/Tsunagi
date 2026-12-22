# Tsunagi guardrails

**Ordinary feature work should require zero edits to the checks.** Add the feature,
register it where the application needs it and test what it does. If several similar
features need changes to a checker, simplify the checker or the application boundary.

Run **`python tools/check.py --full`** from the repository root for
[local verification](development.md#tests). It runs the checks below, rebuilds and
tests the TypeScript client, confirms that deliberate mistakes fail, then runs pytest
including the live client test. Pytest lists optional skips and expected failures.

For fast feedback, **`python tools/check.py`** runs only the following checks, except the
one for permissions, which needs the app.
Use `--write` to format Python files after lint, source and type checks pass.
The quick check compares shared client examples with the saved OpenAPI snapshot. It
does not start the app. After changing a route or schema, run
`python -m pytest -q tests/test_openapi_snapshot.py` to compare the snapshot with the
running API. `--full` includes that test.

| Check | Where to change policy | Also runs on focused pytest runs |
| --- | --- | --- |
| Python lint and formatting | [Ruff configuration](../pyproject.toml) | No |
| Shared Python types | [ty configuration](../pyproject.toml) | No |
| Handler registration, Qt discovery and shared client cases | [Registration](../tools/check_registration.py) and [case format](../packages/spec/cases/README.md) | Yes |
| Permission of each HTTP route | [Path rule](../tsunagi/shared/permissions.py), with exceptions at the route | When a test loads the app |
| Module placement, imports, Anki access and undo | [Layer rules](../tools/check_architecture.py) | Yes |

Even `python -m pytest tests/test_route_factory.py` exits with a failure if a new shared
module imports an adapter. The [pytest hook](../tests/conftest.py) runs these source checks
once after otherwise successful tests. Collection alone skips them. See
[development](development.md#tests) for running real Anki, Qt and client tests.

## What Git checks

The [optional pre-commit hook](development.md#optional-pre-commit-check) exports the
proposed commit to a temporary directory. It runs the quick check on that snapshot.
It links the installed dependencies and removes the snapshot on exit. It never
stashes, stages or formats your working files.

For example, suppose you stage `rights = ["cards" "notes"]`, then insert a comma
in the editor. The hook still rejects the proposed commit until you stage the fix.
An unrelated untracked experiment stays outside the snapshot.

Changes under `packages/` or `tests/snapshots/`, or to `pyproject.toml` or
`tools/check.py`, also run the policy examples and TypeScript suite. Run
`python tools/check.py --client` to repeat that combination on the working tree.
The [hook](../tools/hooks/pre-commit) owns this path selection. Changes elsewhere,
including Markdown outside the packages, get the quick check alone.

The hook does not run pytest. Use `python tools/check.py --full` for final verification,
including backend and live client tests. A commit alone gives no evidence that
those ran. Git can skip hooks with `--no-verify`, and uncommitted work can finish
without triggering Git at all.

## Which Python tests count

`python tools/check.py --full` reads pytest settings from [pyproject.toml](../pyproject.toml)
and replaces `addopts`. A `pytest.ini`, or a saved `-k`, `-m` or `--ignore`, cannot
narrow it. Those settings still apply when you run pytest yourself. Put an option
the full run needs in its own pytest setting, or in the [command](../tools/check.py).

The project configuration turns two pytest warnings into errors. This applies to
`--full` and to direct pytest runs using this configuration.

| Mistake | Repair |
| --- | --- |
| `return a == b` in a test | `assert a == b` |
| A `Test...` class with `__init__`, whose tests never run | Use a fixture. For a helper, choose a name without the `Test` prefix. |

By default pytest discovers `test_*.py` and `*_test.py`. It silently skips a test
in `tests/card_checks.py` during discovery. Weakened assertions and deleted tests also
need a review of the diff.

## Which client tests count

`--client` and `--full` run `npm test` as written in
[package.json](../packages/typescript/package.json), then require two things.

- **Node reported a test.** Node exits successfully when a glob matches no files. The
  command requires at least one test case in Node's JUnit report. Node can count a
  file with no test declarations as a test.
- **The script catches four known mistakes.** After the real run, four temporary
  copies run `npm test` in parallel, each with one [deliberate mistake](#checking-the-rules).
  For example, removing lint lets the dropped promise pass and fails verification.

The extra runs take time. For a faster edit loop, use `npm test` directly in
`packages/typescript`. It skips these safeguards. During verification the wrapper
replaces `NODE_OPTIONS` and any npm `node-options` setting, including unrelated options,
so a saved `--test-only` cannot filter the run.

These cases can still pass.

- a failing `test.todo`, a skipped test, or a test file the glob does not match while others run
- lint or formatting limited to fewer folders, if the folder holding the example is still covered
- a filter in the script that happens to keep the example test

If you add `--test-reporter` to the script, also give it a `--test-reporter-destination`.
Node otherwise rejects the combination with the report this command requests.

## Checking the rules

The [full command](../tools/check.py) copies the client and current configuration to a
temporary directory and checks these examples. The TypeScript ones go through
`npm test`. Each tool must reject the example for the expected reason. An unrelated
failure also stops the run.

| Temporary example | Required diagnostic | Valid code |
| --- | --- | --- |
| `rights = ["read:cards" "read:notes"]` | Ruff `ISC004` | `rights = ["read:cards", "read:notes"]` |
| `name: str = 42` | ty `invalid-assignment` | `name: str = "Ada"` |
| `export const a = 1` without a semicolon | Oxfmt `Format issues` | `export const a = 1;` |
| `export const a: string = 1;` in `test/` | TypeScript `TS2322` | `export const a = 1;` |
| `void Promise.resolve(1);` | Oxlint `no-floating-promises` | `await Promise.resolve(1);` inside an async function |
| A test in `test/nested/` that throws | Its own error message | A passing test |

Changing a lint setting usually needs one edit to its configuration. If you intentionally
change one of these behaviors, update its example too. There is no snapshot of the
complete rule set.

## Python style

### Which files Ruff checks

The [local command](../tools/check.py) uses one file list for both lint passes and
formatting. Ruff's [project exclusions](../pyproject.toml) still apply, including
vendored libraries and build output.

| File in a checkout | Checked and eligible for `--write` |
| --- | --- |
| Tracked Python file later covered by an ignore rule | Yes |
| New Python file visible to Git and Ruff | Yes, even before staging |
| Untracked file hidden by Git or Ruff | No |
| File symlink, deleted file or excluded directory | No |

For example, ignoring `tools/draft.py` keeps an untracked draft private. Adding a
matching pattern after tracking it cannot turn off the missing-comma check.
Ruff lists candidate paths with ignore rules disabled, then the command checks Git
ownership and ordinary discovery before giving any files to lint or format.
This scope applies to Ruff. The architecture and shared type checks have their own scope.

The [hook](#what-git-checks) checks a temporary export of the index. Without Git
metadata the checker assumes a source export and checks all Ruff candidates,
including paths matching ignore patterns. It refuses `--write` in that mode.
Run the local command in a checkout for normal development. Calling Ruff directly
uses Ruff's own discovery rules.

### Formatting and lint

The [local command](../tools/check.py) passes the root configuration to Ruff and
bypasses its cache so a nested policy cannot leave a stale pass. It rechecks
adjacent strings with suppressions disabled before formatting. Direct `ruff format`
can still merge strings. `ruff check --fix` leaves adjacent strings for you to resolve.
`ISC001` covers single lines. `ISC004` also checks multiline lists, tuples and sets.

```python
["read:cards" "read:notes"]   # Two adjacent literals become a single permission.
["read:cards", "read:notes"]  # Two permissions.
```

For one long item split over several lines, wrap that item's strings in parentheses.
The pinned Ruff version needs lint preview for `ISC004`. Preview rules require explicit selection.

- Ruff targets 100 columns. When upgrading Ruff, update the [setup command](development.md#set-up),
  the dev dependency and [CI](../.github/workflows/ci.yml) together. Review the files reported by `python tools/check.py` before using `--write`.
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

`ty check --error-on-warning --no-respect-ignore-files` checks all of `tsunagi/shared`, including new files.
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
also check the loaded app for competing routes. Two GET handlers for the same path
fail even if one calls the parameter `{id}` and the other calls it `{job_id}`.
GET and POST can share a path. Use `python tools/check_registration.py --list-qt` to see the
automated checks in execution order. Scripts importing `qt_smoke`, `kiso_dev`, `aqt` or
`PyQt6` run in individual processes. Review `MANUAL_QT` before adding a check that needs
manual setup. Stale entries fail verification.

## Permissions

A route's path implies its permission. `GET` and `POST .../query` need `read:<resource>`,
other requests `write:<resource>` and `/v1/gui...` needs `gui`. A route that declares
anything else gives a reason, which stays out of the API description. With a mismatch,
or a reason it doesn't need, `tsunagi/app.py` refuses to load, and so does any test
that imports it.

```python
@router.get("/v1/tags/count", openapi_extra=requires("read:tags"))
@router.post("/v1/notes:check", openapi_extra=requires("read:notes", because="Checks notes without adding them"))
```

A route or AnkiConnect action that declares a read or `public` can't start a collection write.
The [operation runner](../tsunagi/adapters/ops.py) fails it for every caller. For example,
`canAddNote` once saved attachments with only `read:notes`.

Review these by hand:

- whether a reason is a good one
- the resource of an AnkiConnect action, such as `read:notes` on an action returning
  tags. Nothing else in the code names it. An action needing `write` to read passes too.
- writes outside a collection operation: media files, GUI calls, a query op that
  changes data, or work in a new thread
- `permitted(...)` checks inside handlers

## Shared client behavior

The [contract checker](../packages/spec/cases/contract.py) compares example requests with
[OpenAPI](../tests/snapshots/openapi.json) and the [client vocabulary](../packages/spec/names.json).
A named operation needs a matching request in a non-raw case. A resource with a `select`
query parameter needs a GET or POST query example. A single route may serve several
methods, so test each distinct behavior.

The [case format](../packages/spec/cases/README.md) describes outcomes, scripts and key
expectations. Run `npm test` in `packages/typescript` to regenerate and execute the cases.
Case errors point to the Python source and case name. Count script steps and
exchanges from one, including steps that do not make a request. For example,
`step 3` in a call, settle, call sequence refers to the second call. Inside a
query, `steps[0]` uses the ordinary zero-based list index.
The runner checks subscription startup even when a listener expects no events.
Keep malformed response bodies when testing a decoder. Only the legacy raw method-and-path
form can target a route absent from the snapshot.

## TypeScript client

In [packages/typescript](../packages/typescript/package.json), use Node 22.12 or newer.
Run `npm ci` after checkout or a lockfile change. **Run `npm test` for a client change.**
The client command checks formatting, builds the package, checks types, runs type-aware
lint and executes `test/**/*.test.mjs` including subdirectories. Oxlint and Oxfmt use
the package configuration throughout. A [test](../packages/typescript/test/verification.test.mjs)
checks standalone lint directives. Keep exceptions to one line and name the rule,
as in the [browser example](../packages/typescript/examples/browser.mjs).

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
The test gives the server 10 seconds to start. Its 60-second client deadline includes
waiting for output and process exit. If the client stalls, check the captured output
and whether the test reached the access watch (`WATCHING`).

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
  and Node built-ins in the browser client. If Oxlint suggests an allowlist for a
  Node import, use a browser API or move the Node work into a script. Tests and
  generator scripts may use Node.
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
