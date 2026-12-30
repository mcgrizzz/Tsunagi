# Developing Tsunagi

[← Back to the README](../README.md) · [Documentation](README.md)

For working on the add-on itself. To build a tool that uses Tsunagi, start
with the [Yomitan walkthrough](api_recipes.md) instead. Commands run from the
repository root.

## Set up

```sh
git clone https://github.com/mcgrizzz/Tsunagi.git
cd Tsunagi
python -m venv .venv
. .venv/bin/activate                  # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install pytest pytest-xdist ruff==0.15.22 ty==1.5.0 httpx anki "kiso-anki @ git+https://github.com/mcgrizzz/Kiso.git"
kiso vendor
```

- [Kiso](https://github.com/mcgrizzz/Kiso) is the plumbing Tsunagi shares with
  other add-ons: the wiring with Anki, config migration, the dev reload, the
  bundled libraries, and the `kiso` command. It's copied into `tsunagi/_kiso/`
  (not in Git) by pytest, `kiso build` and `kiso sync`. With a Kiso checkout
  next to this one, install it with `pip install -e ../kiso` instead.
- `kiso vendor` puts the web stack pinned in
  [tools/requirements.lock.txt](../tools/requirements.lock.txt) into
  `lib/shared`, from pure-Python wheels only (pytest does it too when
  `lib/shared` isn't current). Anki itself is only a test dependency and is
  never bundled. Once the wheels are cached in `.wheelhouse/`, `--offline`
  works without downloading.
- Tsunagi supports the current Anki release and the one before it. To test
  the older one, use Python 3.10 and install `anki==26.8.1` instead of `anki`.

## Optional pre-commit check

After [setup](#set-up), install the client dependencies as described under [Tests](#tests).
The [hook](../tools/hooks/pre-commit) needs Git, a POSIX shell, directory symlinks
and either a local `.venv` or the activated development environment. Try it on the
current index from the repository root with `sh tools/hooks/pre-commit`. The index
must include the checker and its configuration.

Before enabling it, check `git config --show-origin --get core.hooksPath` and inspect
the directory from `git rev-parse --git-path hooks`. Setting a new path replaces
the hooks Git normally runs. Keep an existing hook setup intact.

In a dedicated clone with no existing hooks, opt in with
`git config --local core.hooksPath tools/hooks`. Undo with
`git config --local --unset core.hooksPath`. Check that
`git ls-files --stage tools/hooks/pre-commit` shows mode `100755` and the file is executable.

**Linked worktrees share local configuration.** To enable this in just one worktree,
first check that `git config --bool --get extensions.worktreeConfig` returns `true`.
Only then use `--worktree` in place of `--local` for both commands. Otherwise use
the one-off trial above. This project leaves the shared setting alone.

See [what the hook checks](guardrails.md#what-git-checks) for scope and limitations.

## Tests

For local verification with the TypeScript client, use Node 22.12+ and the Python
environment above. Run `npm --prefix packages/typescript ci` once after checkout
and whenever the lockfile changes. Then run this from the repository root.

```sh
python tools/check.py --full
```

This runs the [local checks](guardrails.md), cleans and tests the client, verifies that
deliberately invalid examples fail, then runs pytest against the fresh build.
Missing client tools, a missing build or a client run
[without tests](guardrails.md#which-client-tests-count) fail the run. The pytest step ignores
`PYTEST_ADDOPTS` and `TSUNAGI_UPDATE_OPENAPI` so a shell setting cannot filter
the suite or update the snapshot. It also ignores `pytest.ini` and
[filters saved in `addopts`](guardrails.md#which-python-tests-count). Optional Qt and
browser tests still need their own environments. Skips and expected failures are
listed at the end.

The pytest step uses up to 16 processes when `pytest-xdist` is installed, and one
otherwise. Set `PYTEST_XDIST_AUTO_NUM_WORKERS` to use fewer. Temporary files are kept
only for failed tests. Running `python -m pytest` yourself still uses one process.

For quick feedback without Node, `python tools/check.py` checks Python lint and
formatting, shared types, architecture, registrations, Qt discovery and the shared
client examples against the saved OpenAPI snapshot. Use `--write` to format Python
after the other checks pass.
The [Ruff file selection](guardrails.md#which-files-ruff-checks) uses Git to keep
tracked files covered and ignored drafts out of formatting. Use a Git checkout
for `--write`.
Run `python -m pytest -q` for the backend suite alone. The live client test uses
any existing build in that mode and skips when the build or Node is missing.

Focused pytest runs also check architecture, registrations and the shared contract
once before reporting success. They run without Ruff, ty or generated client files.

Backend tests use temporary Anki collections. The Qt
checks need a second environment with Anki's GUI package, as CI makes it:

```sh
python -m venv .venv-qt
. .venv-qt/bin/activate               # Windows PowerShell: .\.venv-qt\Scripts\Activate.ps1
python -m pip install pytest httpx "aqt[qt]" "kiso-anki @ git+https://github.com/mcgrizzz/Kiso.git"
```

On Linux, Qt also needs some system libraries; the list CI installs is in
[Kiso's setup action](https://github.com/mcgrizzz/Kiso/blob/main/action.yml). Run the
Qt checks with this environment active.

| Check | Needs | Run |
| --- | --- | --- |
| Qt tests and real-Anki checks | a Python with `aqt` and Qt | `tools/qt_checks.sh` (offscreen, what CI runs) |
| A single Qt check | the same | `python tools/check_add_cards.py`, etc. |
| Browser check of the API reference | Playwright and Chromium in their own environment | `TSUNAGI_BROWSER_PYTHON=/path/to/python python -m pytest -q tests/test_playground.py` |
| [TypeScript client](guardrails.md#typescript-client) | Node 22.12+ | `npm ci && npm test` in `packages/typescript`; then `python -m pytest -q tests/test_typescript_client.py` runs the built client against the server (skipped until it's built) |
| Media and FSRS Helper checks | the same; for the second, a copy of FSRS Helper | `python tools/check_media.py`, `FSRS_HELPER_DIR=/path/to/addons21/759844606 python tools/check_fsrs_helper_provider.py` (by hand, not in CI) |

- The real-Anki checks run on Kiso's harness (`tools/qt_smoke.py`): Anki starts
  offscreen in a throwaway profile with Tsunagi installed through its root
  `__init__.py`, server and all. `--screenshots DIR` keeps the images of the
  checks that take them.
- Set `TSUNAGI_GUI_PYTHON` and `TSUNAGI_BROWSER_PYTHON` to include the Qt
  tests and the browser check in a full `pytest` run. Tests for another Anki
  version still skip.
- Set `KISO_STRICT_ANKI_NOTICES=1` to fail on a deprecation notice Anki prints
  for Tsunagi's own call (CI does). Notices are always listed at the end of
  the run.
- **API contract.** `tests/snapshots/openapi.json` records the published
  schema, so any change shows up as a diff. After an intended change,
  regenerate it with
  `TSUNAGI_UPDATE_OPENAPI=1 python -m pytest -q tests/test_openapi_snapshot.py`
  and commit it.
- **Screenshots.** After changing the settings page, regenerate the images in
  `config.md` with `python tools/settings_screenshots.py` (Qt Python; writes
  `docs/images/settings-*.png`).
- Qt checks make a temporary profile; use throwaway profiles for your own
  experiments too. Offscreen checks can't show how windows behave on Windows,
  so finish with the [manual release checks](manual_testing.md).

<details>
<summary>AnkiConnect comparisons</summary>

- To see whether upstream AnkiConnect gained or dropped actions, pull a local
  checkout of it and run `python tools/check_parity.py`, adding `--clone DIR`
  if it isn't in `~/refs/anki-connect` (the weekly checks also do this). The
  routine tests only compare the [compatibility page](ankiconnect_parity.md)
  with Tsunagi's own actions.
- The broad comparison suite against upstream is archived in Git at `3c8e2dd`
  (`tests/test_upstream_*.py`, `tests/upstream_support.py`). To run it again,
  check out that revision separately and set `TSUNAGI_ANKICONNECT_CHECKOUT` to
  an upstream checkout. It isn't part of the maintained suite.
- Performance comparisons with AnkiConnect: [benchmarks](benchmarks.md).
  Profiling and past optimizations: [performance notes](performance_notes.md).

</details>

## CI

- [ci.yml](../.github/workflows/ci.yml) runs Kiso's add-on CI: ruff and the
  suite on both supported Anki versions, the Qt checks (`tools/qt_checks.sh`)
  on the newest, the build, and `pip-audit` on the bundled dependencies.
  Advisories that don't apply are listed with their reason in
  `pyproject.toml` (`audit_ignore`); any other one fails CI. So does a
  deprecation notice for Tsunagi's own call to an old Anki API (one raised
  inside Anki's own code is only listed).
- The same workflow runs the project's own check, `python tools/check.py --client`:
  formatting, shared types and the rest of the [guardrails](guardrails.md), then the
  TypeScript client (`packages/typescript`), including the shared conformance cases
  (`packages/spec/cases`, which every client runs; `packages/spec/behavior.md` says
  what a client does). Then the built client runs against the real server
  (`tests/test_typescript_client.py`).
  The client's generated code (`src/generated.ts`: types and tables from
  `tests/snapshots/openapi.json` and `packages/spec/names.json`) and the
  cases' JSON (from `packages/spec/cases/source`) aren't in git: `npm run build`
  and `npm test` make them. An API change that breaks the client fails CI in
  the same push.
- The [Anki watch](../.github/workflows/anki-watch.yml) runs daily. When PyPI
  has an Anki release, beta or RC it hasn't tested, it runs the suite and Qt
  checks against it and records the result as an `anki-watch` issue (closed if
  everything passed).
- The [weekly checks](../.github/workflows/scheduled.yml) run `ci.yml` without
  a push, and compare upstream AnkiConnect's actions with the compatibility
  page. A failure or a change upstream opens a `weekly` issue, or comments on
  the one still open.
- The [tested tools check](../.github/workflows/tools.yml) runs daily: each
  tool's latest code against the commit its declaration was read at
  (`tools/check_clients.py`), its call sites and any changed code near what it
  sends: code naming an action, port 8765, AnkiConnect's v1 API, Tsunagi or
  one of its request keys (`deckName`, `duplicateScope`...), or building a
  request envelope, anywhere; and any code within 40 lines of a call site.
  Comment-only changes don't count. Not seen: actions named at run time, a
  client library's upgrade, and, for a tool whose call sites and declared files
  share one folder, callers outside it. A change there opens the `weekly` issue "A tested tool's
  code changed"; changes elsewhere report nothing. Then, on your computer,
  `tools/tool_checks.sh` has a local model sort each changed piece
  (`tools/review_tool_changes.py`). `/recheck-tool` (a Claude Code skill)
  updates a tool's declaration when what it sends or reads changed.

  | A tool's newer code | What happens | The site says |
  | --- | --- | --- |
  | The scan finds nothing near what it sends | No pull request; its pin stays | reviewed at A, automated check through B |
  | The model finds no effect | Its pin moves in one pull request a week, for you to merge | reviewed at A, newer code awaiting review |
  | What it sends or reads changed, or a file or reference is missing | Its own pull request (below) | reviewed at A, newer code awaiting review |
  | It couldn't be checked | The next run tries again | reviewed at A, latest code not checked |
  | It isn't public any more: `CLIENT["closed"]`, the day its public code last changed | Not compared again | works in its last open-source code, with that day |

  Only the commit in a declaration was reviewed. The scan has the blind spots
  above, so a commit it cleared is never called reviewed or tested. It always
  compares with the reviewed commit, so what one day clears is read again with
  whatever comes later.

  The weekly pull request (branch `tools-recheck`) opens a week after the last
  one, whatever became of that. While one is open, a tool whose pin should move
  joins it, and it's pushed again only when a pin in it changes or it conflicts
  with `main`. The model's answers are kept: a change is judged again only when
  the reviewed commit, the tool's code, or the way of judging it (the model, its
  instructions, the declaration, the pieces the scan picks) changes.

  A run ends by saying where each changed tool is, in its log and on the issue as
  `github-actions[bot]` (through the
  [Tools verdict](../.github/workflows/tools-verdict.yml) workflow). It decides
  that from `main` and the open pull requests (`tools/tool_outcomes.py`), not
  from what a step said it did:

  | State | Meaning |
  | --- | --- |
  | clear | the scan found nothing near what it sends |
  | current | `main` has the revision that was read |
  | proposed | an open pull request, named, has it |
  | waiting | for you, with the reason: it joins the next weekly pull request, Claude left it out, you closed its pull request, or its code moved on while one is open |
  | failed | it couldn't be checked or its recheck didn't finish, with the command that tries again |

  Only one run goes at a time. If a run never finishes, the daily check says so
  on the issue once 26 hours have passed: a tool it reported that has no pull
  request and no answer. GitHub starts that check at any hour, so this is
  usually two days after the report. Set the model up once in
  `~/.config/tsunagi/llm.env`:

  ```sh
  TSUNAGI_LLM_URL=http://172.26.64.1:8080/api/chat/completions   # Open WebUI, from WSL: the Windows host's address
  TSUNAGI_LLM_MODEL=qwen3.8:27b
  TSUNAGI_LLM_KEY=sk-...                                         # Open WebUI: Settings, Account, API keys
  TSUNAGI_LLM_CONTEXT=32768
  TSUNAGI_LLM_SWAP_URL=http://HOST:PORT                           # llama-swap: wait while you're using a model
  # TSUNAGI_LLM_SERVER_URL=http://HOST:PORT                       # or the model's own llama.cpp or vLLM server
  TSUNAGI_LLM_WAIT=1,2,5,10,20,30                                # minutes between checks, then Claude
  TSUNAGI_LLM_FREE_SLOTS=4                                       # idle slots needed (default: all)
  ```

  With `TSUNAGI_LLM_SWAP_URL`, a run asks the model only when it's loaded and
  idle (llama.cpp's slots, vLLM's running requests), or not loaded with
  nothing on its GPUs (from llama-swap's model names, "GPU 2 · ..."), so it
  never cuts off a chat or swaps a model out; otherwise it waits. After the
  last wait, or when the model doesn't answer, the tools it hasn't sorted go
  to Claude unsorted (below); the issue comment and the pull request name
  them and say why. To schedule it from Open WebUI, give an automation a machine
  that reaches this repository and have it run `tools/tool_checks.sh`.
  Each run logs the model it asks (its llama-swap name, so its GPUs, and
  whether it's loaded) and how long each answer took, in
  `~/.cache/tsunagi/tool-checks.log`; the issue comment names it too.
  The model can read and search the tool's code at the new commit (as text,
  as many lookups as its context holds), so it needs tool calling (llama.cpp's
  `--jinja`). It's sampled as its server is set up: give a thinking model
  its own settings there (Qwen's `--temp 1.0 --top-p 0.95 --top-k 20`),
  since greedy decoding makes it repeat itself.

  The tools it holds for a person, or couldn't sort, go to Claude
  (`tools/recheck_held.sh`, `tools/recheck.py`), which updates their
  declarations. A tool's code is anyone's, and could be written to instruct
  Claude, so nothing that read it is trusted:

  - Claude runs in a sandbox (`tools/jail.py`) with only file tools and its own
    sign-in: no shell, no GitHub sign-in, no home folder. A `CLAUDE.md`, yours
    or a tool's, is never loaded as instructions. It gets each tool's code at both commits, as plain files.
  - The script takes back only those tools' `client.py` and catalog file, and
    makes the generated ones itself. A `client.py` that imports, opens or calls
    anything but its own functions and plain types is refused. What it says is still
    Claude's word, so read it.
  - A catalog file can do anything Python can, so the project's check and the
    tested tools' tests run in the sandbox too, without a network. It could fake
    a pass, so they only find mistakes. When one fails, Claude gets
    the output, twice at most. Nothing is opened while one fails.
  - The script then pushes a `recheck-<time>` branch and opens the pull request.
    When it changes a catalog file it says so: merging runs that on your computer,
    so read it as code.

  A tool that needs a reference recorded, or an answer from Tsunagi that differs
  from AnkiConnect's, stays out of the pull request. The issue says why, and its
  work waits on the local branch it names. A tool in an open
  pull request isn't handed over again, and neither is one whose pull request
  you closed or that Claude gave a reason to leave out, until its code changes.
  A recheck that didn't finish is tried once more by the next run. Naming a
  tool, `tools/tool_checks.sh NAME`, tries it again anyway.

  The sandbox doesn't limit memory or disk: hostile code could slow the computer
  until its step is stopped after 10 minutes. CI imports the files too, on GitHub's
  runners, with a read-only token and no secrets.

  It needs Linux on x86-64 with bubblewrap (`sudo apt install bubblewrap`), and
  a lasting sign-in: run `claude setup-token` and put the token in
  `llm.env` as `CLAUDE_CODE_OAUTH_TOKEN`. `TSUNAGI_RECHECK=0` turns it off;
  `TSUNAGI_RECHECK_MODEL` (default `sonnet`; `opus` for harder changes) and
  `TSUNAGI_RECHECK_BUDGET` (dollars a run at API prices, default 5; on a
  subscription it comes out of your plan's usage) set it.

  To see how well a model sorts, `tools/eval_tool_checks.py` runs the check
  again on each pin a person moved by hand (`--list` shows them) and scores
  it against what that person changed in the declaration: a pin it would
  have moved where the declaration changed is a miss, one it would have held
  where nothing changed a false alarm. `--model` and `--context` try another
  model or context; load the model first, since it's never swapped in over
  another.

## Try changes in Anki

Copy the add-on into Anki's add-ons folder, then restart Anki once:

```sh
kiso sync --watch     # or KISO_ADDON_DIR=/path/to/Anki2/addons21/tsunagi kiso sync --watch
```

- `kiso sync` finds Anki's add-ons folder, copies the add-on, names it
  "Tsunagi (dev)" in Anki's list, and leaves a `DEV_WATCH` file there. A
  running Anki notices each copy and reloads Tsunagi within a second or two,
  waiting for requests in progress to finish first. `--watch` keeps copying
  as you edit.
- To reload by hand, run `import tsunagi; tsunagi.reload_addon()` in Anki's
  debug console (Ctrl+Shift+;).
- Changes to the root `__init__.py` or to `lib/` need an Anki restart.
  `--watch` doesn't copy `lib/` as you edit; run `kiso sync` again to copy it.
- Tsunagi logs to the console and to its file in Anki's log folder
  (`logs/addons/tsunagi/` in Anki's data folder).
- If another add-on has already loaded a different version of FastAPI,
  Starlette, pydantic or uvicorn, Tsunagi refuses to start and names it.
  `tools/check_vendor_clash.py` tests that in a real Anki.

## Package for AnkiWeb

Keep the version the same in `pyproject.toml` and `tsunagi/shared/version.py`,
and the client's major.minor (`packages/typescript/package.json` and
`package-lock.json`) the same as theirs (a test checks both), then run
`kiso build`. It writes:

| File | Purpose |
| --- | --- |
| `dist/tsunagi-<version>.ankiaddon` | Upload to [AnkiWeb](https://ankiweb.net/shared/addons/). Also works with **Install from file**. |
| `dist/tsunagi-<version>.ankiaddon.sha256` | Checksum for verifying the package. |

- The package holds the add-on's code, assets, bundled dependencies (vendored
  afresh from the lockfile), their licence notices, `README.md`, `LICENSE` and
  `config.md`. It leaves out your local `meta.json`, bytecode, tools, tests
  and the `docs/` folder.
- It checks the required files, JSON, ZIP and that nothing compiled slipped
  in before replacing an older package, and never uploads anything.
- `kiso build --offline` vendors from cached wheels.

## GitHub releases

Commit matching versions in the files above and push. Then either:

- open **Actions → Release → Run workflow** on `main` (it uses the declared
  version, so `0.1.0` becomes `v0.1.0`), or
- push a tag yourself: `git tag -a v0.1.0 -m "Tsunagi 0.1.0" && git push origin v0.1.0`.

The [Release workflow](../.github/workflows/release.yml):

1. runs CI: the suite on both Anki versions, the Qt checks, the
   dependency audit, the client's tests, and the test that the versions agree;
2. checks the tag matches `pyproject.toml`'s version (Kiso's `addon-release`);
3. builds the package with `kiso build`;
4. creates the tag at the tested commit if a manual run needs one;
5. makes a **draft GitHub release** with generated notes, the `.ankiaddon` and
   its checksum. Review it and publish when ready.

- Uploading to AnkiWeb is a separate step with the same `.ankiaddon`. Paste the
  listing from [ankiweb.md](ankiweb.md) into the upload form, updated first if
  the release changes what it says.
- To retry, rerun the workflow or run **Release** on the existing tag
  (`gh workflow run release.yml --ref v0.1.0`). Reruns update a draft's files
  and never touch a published release.
- A tag must point at the commit that was tested. A newer `main` needs a new
  version, not the old tag.
- It uses GitHub's built-in token; no secret needed.
- Publishing a release also publishes the project site to GitHub Pages
  (<https://mcgrizzz.github.io/Tsunagi/>), with that release's API reference
  under <https://mcgrizzz.github.io/Tsunagi/reference/>, through the
  [site workflow](../.github/workflows/site.yml): the site from `website/`
  (`tools/build_site.py`), and the local reference page, read-only, over the
  release's API description. The workflow also runs when `main` changes what
  the site shows, and daily, to refresh the tested tools' comparison with
  their latest code and their GitHub stars (`tools/check_clients.py`). A
  tested tool's logo goes in `website/icons/<folder>.svg` or `.png` (64 px),
  with where it came from in `website/icons/sources.json`; a tool without one
  shows its name alone. Run it by hand with a tag to
  publish an earlier release's reference. To see it locally (first
  `python tools/check_clients.py --save website/data/tools-check.json` for the
  tools' comparison and stars, which isn't committed):
  `python tools/build_site.py --out site`, then
  `python tools/build_api_reference.py --version 0.7.8 --out site/reference`
  and `python -m http.server -d site`. It needs, once, **Settings → Pages →
  Source: GitHub Actions**, and the `github-pages` environment to allow `v*`
  tags beside `main` (**Settings → Environments → github-pages**): a release
  runs the workflow on its tag, and an environment that allows only `main`
  rejects the deploy.
- Publishing a release also stages the TypeScript client on npm as
  `tsunagi-client`, through the
  [client publish workflow](../.github/workflows/client-publish.yml): the client
  at the release's tag, which must share its major.minor, tested first, with
  provenance. Approve the staged version on npmjs.com (2FA) to publish it.
  npm trusts that workflow file (trusted publishing, staged only), so it needs
  no token. A version npm already has is skipped, so bump the client when it
  changed, and give the new version a section in its changelog. Client
  versions have no GitHub release; the changelog is their record.
- **A client-only release** ships client changes without an add-on release:
  bump the client's patch (`npm version 0.6.1 --no-git-tag-version` in
  `packages/typescript`), add its section to
  [`packages/typescript/CHANGELOG.md`](../packages/typescript/CHANGELOG.md)
  (the workflow refuses a version it doesn't list), commit, push, then
  `git tag client-v0.6.1 && git push origin client-v0.6.1`. The same workflow
  stages it, but only if the API description at the tag matches the newest
  add-on release of the same major.minor apart from wording
  (`tools/client_api_matches.py`): a client that needs an API change waits for
  an add-on release.
- The browser check isn't part of CI; run it [before tagging](#tests).

## Code organization

- `tsunagi/http/`: API routes, the AnkiConnect endpoint and the HTTP middleware.
- `tsunagi/adapters/`: everything that talks to Anki, settings, and running
  operations.
- `tsunagi/web/`: the settings page, shown in a Qt dialog by
  `adapters/settings_page.py`.
- `tsunagi/shared/`: schemas, permissions, and shared query and error
  handling.
- `tools/`: the real-Anki checks, benchmarks, the settings screenshots and
  the lockfile of bundled libraries.

For a new handler, follow [the statistics routes](../tsunagi/http/v1/statistics.py)
and [their adapter](../tsunagi/adapters/anki/statistics.py). The handler declares
the permission and calls the adapter. The adapter runs the query through
`@as_query_op`.

See [the guardrails guide](guardrails.md) for Python conventions, allowed
dependencies, registration and shared client cases. The local checks run without
waiting for GitHub.
