# AnkiConnect compatibility

[← Documentation](README.md) · [Switch from AnkiConnect](../README.md#replace-ankiconnect)

Tsunagi answers AnkiConnect's protocol at `POST /`, so tools built for
AnkiConnect, such as Yomitan and asbplayer, should generally work without
changes beyond pointing them at Tsunagi's port (or importing AnkiConnect's
settings so Tsunagi takes over its port). The
[differences](#differences-you-might-notice) mostly concern less common
actions and settings. This page lists every AnkiConnect action and how
Tsunagi handles it.

| | |
| --- | --- |
| Actions upstream | **122** |
| Implemented | **122** |
| Planned | **0** |
| Out of scope | **0** |

## Differences you might notice

- **Permissions.** Each action needs a permission from the caller's role
  ([configuration](../config.md#roles)). Keyless requests from this computer
  get the Default role, which allows everything AnkiConnect does except one
  thing: **websites using files on this computer**. A `path` (in
  `storeMediaFile`, the media of `addNote`/`addNotes`, `importPackage` or
  `exportPackage`) works for programs on this computer, as in AnkiConnect. A
  website or browser extension (a request with a browser's `Origin`) and other
  devices need the `local_files` permission, which only the Everything role has
  by default.
  Without it, `exportPackage` can still create a new `.apkg` file named without
  a folder.
- A key is checked for each action, including inside `multi`. A refused action
  returns the usual `{"result": null, "error": "..."}` naming the app, its role
  and what's missing.
- **Every action but `requestPermission` needs a key** when keyless requests
  get No access, `version` included, as in AnkiConnect. `version` and
  `apiReflect` answer any app's key, whatever the app is allowed to do, so an
  answer doesn't show access; `GET /v1/health` names the app and its role.
- **`requireApikey`** in the `requestPermission` answer is `true` when the
  caller must send a key: requests without one, from where the caller is, get
  No access.
- **Anki's own pages.** Card templates and other add-ons' pages inside Anki
  are refused unless you turn on **Allow card templates and add-on pages**.
  AnkiConnect lets any card template use it.
- **Looking up a deck doesn't create it.** AnkiConnect creates a deck that
  `cardReviews`, `getLatestReviewID` or `getDeckStats` is asked about. Tsunagi
  answers `[]` and `0`, and leaves the deck out of `getDeckStats`.
- **Raw review inserts** accept plain values, not SQL expressions.

Arguments and error messages match AnkiConnect wherever the compatibility
tests cover them. Inputs or window states they don't cover may still differ.

## Where Tsunagi keeps AnkiConnect's earlier answer

AnkiConnect was rewritten in October 2026, and some tools that worked before
broke. Tsunagi follows
AnkiConnect as it is now, except where the rewrite refuses or changes
something tools sent before it. There, Tsunagi answers as AnkiConnect did
before the rewrite:

| Request | AnkiConnect now | Tsunagi | Through Tsunagi's API |
| --- | --- | --- | --- |
| `notesInfo` with the note id `-1`, which Yomitan's duplicate check sent | Error: "Expected a positive signed 64-bit decimal ID." | `[{}]`, as for any note that doesn't exist | |
| `setSpecificValueOfCard` on `due` of a card that isn't new, or on another scheduling column | Error: "Raw due writes only set new card positions outside filtered decks; use setDueDate.", or "Use native scheduling commands for protected state." It refused `due` of new cards too, which scripts that reorder them write, until 26.11.28.0 | Writes the value; the columns that needed `warning_check` still do | `POST /v1/cards:reposition` and `POST /v1/cards:set-due-date`, through Anki's own scheduler, with undo |
| `updateNoteModel` to a note type with more cards, the new fields leaving one empty | Makes that card anyway, from the fields before the change: its front is blank | Writes the new fields first, so only cards with something on their front are made | |

"AnkiConnect now" is release 26.12.25.0 (2026-12-25).

## What newer AnkiConnect answers differently

AnkiConnect changed these answers after the version Tsunagi is compared with
([below](#how-this-list-is-checked)). Tsunagi hasn't followed them:

| Request | AnkiConnect 26.12.25.0 | Tsunagi |
| --- | --- | --- |
| `areDue` for a suspended or buried new card | `false` | `true` |
| A note field whose value is a number or a boolean | Saves it as text | Error: "bad argument type for built-in operation" |
| Base64 media `data` without its trailing `=` | Stores the file | Error: "Incorrect padding" |
| `replaceTags` and `replaceTagsInAllNotes` with a space in `tag_to_replace` | Replaces it on notes that have each of the tags | Changes nothing |
| `addNote` whose field names match none of the note type's | "cannot create note because it is empty", then the unknown names | "cannot create note because it is empty" |
| `addNote` without `modelName` or `deckName` | "Model name is required", "Deck name is required" | "'modelName'", "'deckName'" |

## How this list is checked

- **Source:** AnkiConnect's repository, `FooSoft/anki-connect` on GitHub, at
  commit `1f872f9` (2026-11-25). It moved there from SourceHut on 2026-12-06,
  and the SourceHut copy no longer changes. Counts come from the
  `@util.api()` decorators in `plugin/__init__.py`, not the README.
- `GET /actions` returns the live list, and `tests/test_parity_doc.py` fails CI
  if an action is registered but not listed here, or listed but not
  registered.
- A full count isn't proof of identical behaviour: a
  [history-based audit](archive/parity_history_audit.md) (2026-09-07) still
  found and fixed optional-argument and deprecated-alias mismatches.
- Older audit work: the [coverage plan](archive/shim_behavioral_coverage.md)
  and [execution matrix](archive/shim_coverage_matrix.md). The broad upstream
  comparison tests are archived in Git at `3c8e2dd`
  (`tests/test_upstream_*.py`, `tests/upstream_support.py`).

## Where AnkiConnect is broken or mislabeled

Things AnkiConnect gets wrong, or documents differently from what it does,
read from its source at the commit above. Tsunagi fixes the ones a client
can't be relying on, and keeps the rest so existing clients behave the same.

**Fixed in Tsunagi:**

- **`guiExitAnki` doesn't close Anki.** AnkiConnect answers success, then
  starts a timer it keeps no reference to (`plugin/__init__.py:2121`); inside
  Anki that timer never fires, so Anki stays open (seen on Anki 26.09.2,
  2026-10-03). Tsunagi closes Anki a second after answering.
- **Edits wipe Anki's undo history.** `updateNoteFields`, `updateNote`,
  `updateNoteModel`, `replaceTags`, `replaceTagsInAllNotes`, `setEaseFactors`,
  `setSpecificValueOfCard`, `relearnCards` and `changeDeck` write without an
  undo step, or with raw SQL, and either one clears everything you could undo
  in Anki. In Tsunagi each of them is one step in **Edit → Undo**.
- **Card IDs go straight into SQL.** `relearnCards`, `cardsToNotes` and
  `changeDeck` paste the IDs they're given into a query, so a crafted "ID"
  can relearn every card or read every note's text. Tsunagi refuses anything
  that isn't a number.
- **`getMediaFilesNames` looks outside the media folder.** A pattern such as
  `../*` or an absolute path lists files elsewhere on the computer. Tsunagi
  only matches names in the media folder.
- **`deckNameFromId` answers `"Default"` for a deck that doesn't exist.** Its
  "deck was not found" error can never happen, because Anki's lookup falls
  back to the Default deck. Tsunagi returns the error.
- **`guiDeckReview` can leave you on the deck page.** It opens the deck
  overview and then the reviewer, and the overview can repaint over the
  reviewer. Tsunagi goes straight to the reviewer.
- **`sync` syncs twice.** It syncs the collection, then starts a second sync
  through Anki's sync button. Tsunagi runs one sync and waits for it.
- **`areDue` and `getIntervals` fail with "list index out of range"** for a
  card that isn't new but has no review history (after an import, or a raw
  queue change), and for an ID that isn't a card. Tsunagi answers the first
  from the card itself (whether it's due; its current interval) and names the
  missing card in its error. `getIntervals` with `complete` still answers `[]`
  for both, as AnkiConnect does.
- **`insertReviews` runs values as SQL.** Each value is pasted into the
  insert, so a value can be any SQL expression. Tsunagi accepts plain values
  only.
- **Reads create decks.** `getDeckStats`, `cardReviews` and `getLatestReviewID`
  create a deck they're asked about if it doesn't exist. Tsunagi doesn't.

**Kept as AnkiConnect does it:**

- **`removeEmptyNotes` removes note types, not notes.** The README promises
  "Removes all the empty notes for the current user", but the code removes
  note *types* that no note uses. No notes are lost, but each removed note
  type's fields, templates and styling are.
- **Return values that differ from the README:**
  - `unsuspend` returns `null`, not `true`/`false`.
  - `suspend` can return `true` when every card was already suspended: it
    removes items from the list it's looping over, so it skips some.
  - `setEaseFactors` returns a list, not `true`/`false`.
  - `setSpecificValueOfCard` returns at most a one-item list; the README's
    example (`[true, true]`) can't happen.
  - `requestPermission` answers `requireApikey`, not the README's
    `requireApiKey`.
  - `getDeckStats` names each deck by its last part (`JLPT N5`), not its full
    name (`Japanese::JLPT N5`).
  - `reloadCollection` does nothing on supported Anki versions.
- **Other quirks:**
  - `modelTemplateAdd` with an existing template's name changes the cached
    template without saving it.
  - `getDecks` lists unknown card IDs under `Default`.
  - `notesInfo` repeats a note's card IDs once for each batch of 999 note IDs
    it was found in.
  - `guiSelectNote` takes a card ID, despite its name.
  - `addTags` takes an undocumented `add` argument.
- **Six actions are undocumented:** `canAddNote`, `canAddNoteWithErrorDetail`,
  `deckNameFromId`, `modelNameFromId`, `guiReviewActive` and `guiSelectNote`
  answer over the wire but appear under no README heading. They are marked
  below.

## Status

Every action is **implemented**: it answers over `POST /`, with tests for
supported behaviour. Actions checked by hand only are marked.

### Card Actions

| Action | Status | Notes |
| --- | --- | --- |
| `answerCards` | implemented | Uses the Tsunagi API's scheduler answer method. Missing keys and invalid ease preserve preceding answers; earlier invalid ease takes precedence over later missing keys. Responses, review rows and backend undo/redo are compared. |
| `areDue` | implemented | Batched Tsunagi API reader. A card without review history is answered from its state, and a missing card is named in the error, where upstream fails with "list index out of range" ([above](#where-ankiconnect-is-broken-or-mislabeled)). |
| `areSuspended` | implemented |  |
| `cardsInfo` | implemented | Includes `fields` (AnkiConnect `0a5be02`, 2026-10-12): it picks the record's names to return, and what isn't asked for isn't read (no rendering unless `question` or `answer` is asked for). |
| `cardsModTime` | implemented |  |
| `cardsToNotes` | implemented |  |
| `findCards` | implemented |  |
| `forgetCards` | implemented |  |
| `getEaseFactors` | implemented |  |
| `getIntervals` | implemented | Batched. A card without review history answers its current interval, and a missing card is named in the error, where upstream fails with "list index out of range" ([above](#where-ankiconnect-is-broken-or-mislabeled)); complete=true still returns empty histories. The Tsunagi API's fallback defaults remain unchanged. |
| `relearnCards` | implemented | Sets the same type and queue as upstream's raw UPDATE, through Anki's card update. Unlike upstream, it can be undone: a raw UPDATE wipes Anki's whole undo history. |
| `setDueDate` | implemented | Uses the Tsunagi API's scheduler mutation; exposes Anki's unprefixed invalid-input message. |
| `setEaseFactors` | implemented | Uses the Tsunagi API's factor writer. Short arrays keep earlier writes, skip missing cards and fail at the first present card without a factor. Unlike upstream, the writes can be undone, as one step: upstream skips undo entries, which wipes Anki's whole undo history. |
| `setSpecificValueOfCard` | implemented | Quirk-for-quirk, including the bare `false` for every input problem, `[true]` on success, `[[false, "err"]]` on failure, and the `warning_check is False` guard that a JSON `null` slips past. Unlike upstream, it can be undone: upstream skips the undo entry, which wipes Anki's whole undo history. Tsunagi API: POST /v1/cards:set-values. |
| `suspend` | implemented | Supports suspend=false and reproduces upstream's list-removal iteration, including repeated-state return values and skipped missing-ID validation. State reads stay batched; writes use the Tsunagi API's methods. |
| `suspended` | implemented |  |
| `unsuspend` | implemented | Returns null, matching canonical. |

### Deck Actions

| Action | Status | Notes |
| --- | --- | --- |
| `changeDeck` | implemented | Creates the target deck, matching canonical; POST /v1/cards:change-deck refuses instead. |
| `cloneDeckConfigId` | implemented |  |
| `createDeck` | implemented |  |
| `deckNameFromId` | implemented | Not in the upstream README. |
| `deckNames` | implemented |  |
| `deckNamesAndIds` | implemented |  |
| `deleteDecks` | implemented |  |
| `getDeckConfig` | implemented |  |
| `getDeckStats` | implemented | Deviation: a missing deck is left out, not created. |
| `getDecks` | implemented | Preserves order/duplicates and groups missing card IDs through Anki's default-deck fallback, matching upstream. |
| `removeDeckConfigId` | implemented |  |
| `saveDeckConfig` | implemented |  |
| `setDeckConfigId` | implemented |  |

### Model Actions

| Action | Status | Notes |
| --- | --- | --- |
| `createModel` | implemented | Requires both template sides and preserves Anki validation errors. Standard/cloze creation and failure side effects have differential coverage. |
| `findAndReplaceInModels` | implemented | Calls the Tsunagi API's replacement method with explicit saving of unmatched targets, matching upstream's sync metadata side effects. The Tsunagi API's default remains save-matches-only. |
| `findModelsById` | implemented |  |
| `findModelsByName` | implemented |  |
| `modelFieldAdd` | implemented |  |
| `modelFieldDescriptions` | implemented |  |
| `modelFieldFonts` | implemented |  |
| `modelFieldNames` | implemented |  |
| `modelFieldRemove` | implemented |  |
| `modelFieldRename` | implemented | Uses the Tsunagi API's field mutation, fixed to preserve rewritten template references and rendering. |
| `modelFieldReposition` | implemented |  |
| `modelFieldSetDescription` | implemented |  |
| `modelFieldSetFont` | implemented |  |
| `modelFieldSetFontSize` | implemented |  |
| `modelFieldsOnTemplates` | implemented |  |
| `modelNameFromId` | implemented | Not in the upstream README. |
| `modelNames` | implemented |  |
| `modelNamesAndIds` | implemented |  |
| `modelStyling` | implemented |  |
| `modelTemplateAdd` | implemented | Existing-template updates match canonical's unsaved model-cache edit; new templates use the Tsunagi API's creation method. Cache and persisted state are compared separately. |
| `modelTemplateRemove` | implemented |  |
| `modelTemplateRename` | implemented |  |
| `modelTemplateReposition` | implemented |  |
| `modelTemplates` | implemented |  |
| `updateModelStyling` | implemented |  |
| `updateModelTemplates` | implemented | Empty/unknown template updates still save the model, matching canonical's sync metadata side effect. |

### Note Actions

| Action | Status | Notes |
| --- | --- | --- |
| `addNote` | implemented | Deviation: media entries with `path` from a website, browser extension or other device need the `local_files` permission (see `storeMediaFile`). |
| `addNotes` | implemented |  |
| `addTags` | implemented | Supports upstream's undocumented `add=false` argument to remove tags. |
| `canAddNote` | implemented | Not in the upstream README. |
| `canAddNoteWithErrorDetail` | implemented | Not in the upstream README. |
| `canAddNotes` | implemented | Attachments are neither fetched nor saved, as in AnkiConnect since its rewrite, so a bad file or link isn't reported. |
| `canAddNotesWithErrorDetail` | implemented | Attachments as in `canAddNotes`; errors remain per-note. |
| `clearUnusedTags` | implemented |  |
| `deleteNotes` | implemented |  |
| `findNotes` | implemented |  |
| `getNoteTags` | implemented |  |
| `getTags` | implemented |  |
| `notesInfo` | implemented |  |
| `notesModTime` | implemented |  |
| `removeEmptyNotes` | implemented | Removes note TYPES nothing uses, despite the name - see the note below. |
| `removeTags` | implemented |  |
| `replaceTags` | implemented | Exact-tag match, so 'verb' leaves 'verb::transitive' alone. Unlike upstream, the writes can be undone, as one step: upstream skips undo entries, which wipes Anki's whole undo history. |
| `replaceTagsInAllNotes` | implemented | Exact-tag match and one undo step, as above. |
| `updateNote` | implemented | Field updates can be undone, as for `updateNoteFields`. |
| `updateNoteFields` | implemented | Unlike upstream, it can be undone: upstream skips the undo entry, which wipes Anki's whole undo history. |
| `updateNoteModel` | implemented | Unlike upstream, it can be undone: upstream skips the undo entry, which wipes Anki's whole undo history. |
| `updateNoteTags` | implemented |  |

Plain-note batches sent to `canAddNotes` or `canAddNotesWithErrorDetail` share
note-type and deck lookups within bounded groups of 64 candidates. Every
candidate still gets its own validation and result; no lookup cache survives
that operation. Requests containing media are checked one note at a time.

### Media Actions

| Action | Status | Notes |
| --- | --- | --- |
| `deleteMediaFile` | implemented |  |
| `getMediaDirPath` | implemented |  |
| `getMediaFilesNames` | implemented |  |
| `retrieveMediaFile` | implemented |  |
| `storeMediaFile` | implemented | Deviation: `path` (a file on this computer) from a website, browser extension or other device needs the `local_files` permission, which only the Everything role has by default. Programs on this computer don't need it. A name with folders is stored under its last part, without characters Anki can't store (`sub/x.png` is stored as `x.png`), as in AnkiConnect; the Tsunagi API refuses such names. Deviation: with `deleteExisting` on, a file stored under exactly the sent name is replaced and keeps its name, capitals included, so notes that use it show the new content. AnkiConnect 26.12.28.0 replaces the file under Anki's lowercase form of the name and leaves the one with capitals, so on a file system that tells capitals apart those notes keep the old content. Without a file of exactly that name, both replace the lowercase one. |

### Miscellaneous Actions

| Action | Status | Notes |
| --- | --- | --- |
| `apiReflect` | implemented | Exact scope omission, validation errors, requested order and duplicate-action behavior covered by `test_shim_coverage_gaps.py`. |
| `exportPackage` | implemented | Deviation: a website, browser extension or other device without the `local_files` permission can only create a new `.apkg` file named without a folder. Preserves AnkiConnect's legacy package format, media inclusion and `includeSched` behavior. Bypasses deprecated wrappers on newer Anki; retains the original exporter on older versions. |
| `getActiveProfile` | implemented | Tested with a stand-in main window (`tests/test_v1_collection.py`). |
| `getProfiles` | implemented | Checked by hand only (needs Anki's profile manager). |
| `importPackage` | implemented | Deviation: a website, browser extension or other device needs the `local_files` permission. Preserves AnkiConnect's import behavior, including scheduling. On newer Anki, calls the backend directly with the wrapper's fixed options. Tsunagi API imports separately follow saved Anki choices and accept explicit overrides. |
| `loadProfile` | implemented | Checked by hand only (needs Anki's profile manager). The collection is unavailable mid-switch; requests get a 503. |
| `multi` | implemented |  |
| `reloadCollection` | implemented | Returns `null` with an open collection. This is a no-op on supported Anki versions: it leaves caches and undo history intact. The Tsunagi API's reload endpoint is deprecated for the same reason. |
| `requestPermission` | implemented | Deviation: Anki's own pages (card templates, add-on pages) are denied without a dialog and cannot use either API unless `gates.anki_page_scripts` is on. |
| `sync` | implemented | Runs Anki's sync path (hooks, media, refresh) without its dialogs and waits for the end; `tests/test_sync.py` with stand-ins, live AnkiWeb by hand. Deviation: canonical then starts a second sync through Anki's sync button (`mw.onSync()`); a full sync required is an error instead of Anki's prompt. |
| `version` | implemented |  |

### Graphical Actions

| Action | Status | Notes |
| --- | --- | --- |
| `guiAddCards` | implemented | Uses the legacy Add editor. Returns an explicit unsupported-editor error if Anki’s experimental Add window is open, preserving that draft. |
| `guiAddNoteSetData` | implemented | Uses the legacy Add editor. Returns an explicit unsupported-editor error if Anki’s experimental Add window is open, preserving that draft. |
| `guiAnswerCard` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_reviewer.py`) and in a real Anki, offscreen (`tools/check_reviewer.py`). |
| `guiBrowse` | implemented |  |
| `guiCheckDatabase` | implemented | Tsunagi API equivalent: `POST /v1/collection:check-database`. |
| `guiCurrentCard` | implemented | The Tsunagi API's `GET /v1/gui/current-card` reports null when no review is active; this raises, as canonical does. |
| `guiDeckBrowser` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_navigation.py`) and in a real Anki, offscreen (`tools/check_reviewer.py`). |
| `guiDeckOverview` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_navigation.py`). |
| `guiDeckReview` | implemented | Goes straight to the reviewer. Canonical routes through the overview first, which races the reviewer and can leave you on the deck page. |
| `guiEditNote` | implemented | Opens a reusable standalone Anki editor with save-before-switch/close, history, Browser search and card preview. HTTP routing and Qt lifecycle are tested; a disposable Anki 26.08.1 app smoke check also passed editor open, preview and save/close. Complete visual equivalence remains unverified. The Tsunagi API's edit-note route still opens the Browser. |
| `guiExitAnki` | implemented | Closes Anki, where upstream answers success and leaves it open ([above](#where-ankiconnect-is-broken-or-mislabeled)). Checked by hand (needs a live main window). |
| `guiImportFile` | implemented | Waits for Anki's initial GUI call, not confirmed import completion. Dispatch has an operation timeout; accepted dialog interaction does not. Client HTTP timeouts still apply. |
| `guiPlayAudio` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_reviewer.py`) and in a real Anki, offscreen (`tools/check_reviewer.py`). |
| `guiReviewActive` | implemented | Tested in a real Anki, offscreen (`tools/check_reviewer.py`). |
| `guiSelectCard` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_gui.py`, `tests/test_parity_history.py`). |
| `guiSelectNote` | implemented | Deprecated alias: accepts `note` containing a **card ID**; `guiSelectCard` accepts `card`. Fixed by the 2026-09-07 history audit. |
| `guiSelectedNotes` | implemented | Returns the Browser's selection, which is checked in a real Anki, offscreen (`tools/check_browser.py`). |
| `guiShowAnswer` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_reviewer.py`) and in a real Anki, offscreen (`tools/check_reviewer.py`). |
| `guiShowQuestion` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_reviewer.py`) and in a real Anki, offscreen (`tools/check_reviewer.py`). |
| `guiStartCardTimer` | implemented | Tested in a real Anki, offscreen (`tools/check_reviewer.py`). |
| `guiUndo` | implemented | Tested with stand-ins for Anki's windows (`tests/test_compat_navigation.py`) and in a real Anki, offscreen (`tools/check_reviewer.py`). |

### Statistic Actions

| Action | Status | Notes |
| --- | --- | --- |
| `cardReviews` | implemented | Arrays in revlog column order. Deviation: a missing deck returns no rows and isn't created. Both `deck` and `startID` are required. The cutoff is bound unchanged through Anki’s database API; strings are values, never SQL expressions. |
| `getCollectionStatsHTML` | implemented | Anki's own stats report. |
| `getLatestReviewID` | implemented | Deviation: a missing deck returns 0 and isn't created. |
| `getNumCardsReviewedByDay` | implemented | Counted as Anki's review graph counts: each day runs from one rollover to the next, and set due date, forget and reschedule entries aren't reviews (AnkiConnect counted them before its rewrite). Tsunagi API: GET /v1/review-days (by kind, with time; filter, sort and page like any list). |
| `getNumCardsReviewedToday` | implemented | Counted from the day's rollover, as Anki's "Studied today" counts: set due date, forget and reschedule entries aren't reviews (AnkiConnect counted them before its rewrite). Tsunagi API: GET /v1/statistics/today (by kind, with time and correct answers). |
| `getReviewsOfCards` | implemented | Map of card id to reviews; every requested card gets an entry. |
| `insertReviews` | implemented | Ordinary integer rows use the Tsunagi API's writer; a scalar-only compatibility path preserves tested SQLite coercion/errors. Duplicate/malformed-row failures are atomic upstream too. SQL-expression values remain outside the scalar contract. Tsunagi API: POST /v1/reviews. |
