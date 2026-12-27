# API benchmarks

[← Documentation](README.md)

This page compares three ways of talking to Anki:

- **AnkiConnect**: the upstream add-on.
- **AnkiConnect Shim**: Tsunagi's AnkiConnect-compatible API.
- **Tsunagi**: Tsunagi's own `/v1` API.

It reports only measurements taken on the **full Anki desktop app**, over real
HTTP connections: what a client actually experiences. Test-harness
measurements, which run Anki's collection code without a window, the Qt
main-thread handoff or an HTTP server, are developer profiling data. They are
in [performance notes](performance_notes.md).

There are three benchmarks, all with the same testing profile:

- **[Real client workloads](#real-client-workloads):** fifteen goals taken
  from real AnkiConnect clients. AnkiConnect was measured on **2026-12-20**,
  the other two on **2026-12-22**.
- **[Complete tasks](#complete-tasks):** four whole things a user does in
  Yomitan, Obsidian_to_Anki and anki-mcp-server, measured on the same days.
- **[Many clients at once](#many-clients-at-once):** a burst of simultaneous
  note-ID lookups. AnkiConnect was measured on **2026-09-21**, the other two on
  **2026-09-23**.

The client workloads and complete tasks were measured with Tsunagi 0.7.12
on stock Anki 26.11, against AnkiConnect as AnkiWeb
served it on 2026-11-22, after its October 2026 rewrite. AnkiConnect's
results come from the previous run, [as it hadn't changed](#what-to-measure-again).
All three APIs ran in the same conditions: every other add-on off, and Anki
minimized and not focused. Every run is kept, with its versions, conditions
and collection, in `website/data/benchmarks.json`, and shown on the
[project site](https://mcgrizzz.github.io/Tsunagi/benchmarks.html)
([what changed since 2026-12-20](#since-the-last-run)). Compare APIs within a run:
conditions differ between runs. The burst test was measured on Anki 26.09.2
with `main` as of 2026-09-23 (around `634baf3`). Later changes, such as the
per-route permission checks and the request log, add a few microseconds per
request and are not in it.

## Summary

- **For the client goals, the Tsunagi API is faster than AnkiConnect on all
  fifteen,** often by a wide margin: fewer requests, and only the fields the
  client uses. On the small one-note goals it is within about ten milliseconds
  of the Shim, and the Shim is slightly faster on the change poll and on one
  deck's review history. It is clearly faster on a study widget's refresh
  (Tabbi: 66 ms against the Tsunagi API's 117 and AnkiConnect's 439).
- **For a whole mining session, the Tsunagi API took 302 ms against
  AnkiConnect's 6,127 ms,** in 40 requests instead of 80. Loading Yomitan's
  settings takes under 10 ms through either Tsunagi API, and 189 ms through
  AnkiConnect.
- **The AnkiConnect Shim is faster than AnkiConnect on all fifteen goals**
  with the same requests.
- **AnkiConnect took about four minutes for anki-mcp-server's review
  history of all decks** (249 s), where both Tsunagi APIs took about 1 s, and
  41 s for Jiten's import of one deck's review history, where they took about
  1 s or less. These results predate AnkiConnect 26.12.25.0 (2026-12-25), which
  [changed how it reads them](#review-history-before-ankiconnect-2612250).
- **All three APIs gave the same answers** in every run of every workload,
  the first one included.
- **Under load, both Tsunagi APIs answered every request.** AnkiConnect began
  refusing connections at 64 simultaneous requests and refused most at 256.

## Real client workloads

Each workload is a general goal apps have, taken from real AnkiConnect
clients' source code. For AnkiConnect and the AnkiConnect Shim it sends a real
client's requests, with the test-profile adjustments listed under
**Simplifications** below. Where several clients do the goal, it uses the way
that asks AnkiConnect least (checks in one request, files inside the note), so
AnkiConnect gets the benefit of the doubt. The clients a row names do that
goal, for reference; their own requests can differ. For the Tsunagi API it
uses the natural `/v1` requests for the same goal. Each run records a fingerprint of the answer, and the fingerprints of the
three APIs were compared.

Median of ten runs after a first run, in milliseconds, on the `[DEV] Yomine`
testing profile: 5,410 notes and cards (mostly Kiku and Kaishi 1.5k mining
cards), 281,534 reviews, 113 note types, 6 decks and 19,933 media files. Lower
is faster. AnkiConnect's review history of all decks took minutes per run, so
ten minutes were allowed per request.

| Client goal | Client code | AnkiConnect | AnkiConnect Shim | Tsunagi API |
| --- | --- | ---: | ---: | ---: |
| **Yomitan:** check 20 dictionary entries for duplicates and list the matching notes | [check](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/background/backend.js#L683-L700), [IDs](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/comm/anki-connect.js#L308-L362) | 251 (3 requests) | 104 (3) | **5.6** (2) |
| **Yomitan,** same check with "Check for duplicates across all models" on | [options](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/data/anki-note-builder.js#L118-L131) | 273 (3) | 102 (3) | **3.8** (1) |
| **Yomitan:** add a mined note with an audio file and a picture | [add](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/display/display-anki.js#L924), [media](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/comm/anki-connect.js#L279-L290) | 251 (3) | 24 (3) | **19** (1) |
| **asbplayer:** attach a screenshot to the most recently added note | [find](https://github.com/killergerbah/asbplayer/blob/ff63e8fff2aaa0171ab36b1977346500713e2667/common/anki/anki.ts#L549-L591), [update](https://github.com/killergerbah/asbplayer/blob/ff63e8fff2aaa0171ab36b1977346500713e2667/common/anki/anki.ts#L730-L752) | 343 (5) | 23 (5) | **20** (3) |
| **Yomine:** refresh known words: the term, reading and sentence of every note of the note types Yomine is set up for, plus each first card's latest interval | [notes](https://github.com/mcgrizzz/Yomine/blob/e3bb005b0f085c4a6269579b40f2f25f8faee595/src/anki/state.rs#L373-L392), [intervals](https://github.com/mcgrizzz/Yomine/blob/e3bb005b0f085c4a6269579b40f2f25f8faee595/src/anki/state.rs#L64-L95) | 2,950 (3, 85 MB) | 1,540 (3, 80 MB) | **557** (3, 1.2 MB) |
| **asbplayer:** first build of the mined-words cache: notes, card details, suspension and study status | [notes and cards](https://github.com/killergerbah/asbplayer/blob/ff63e8fff2aaa0171ab36b1977346500713e2667/common/dictionary-db/dictionary-db-anki.ts#L426-L509), [status](https://github.com/killergerbah/asbplayer/blob/ff63e8fff2aaa0171ab36b1977346500713e2667/common/dictionary-db/dictionary-db-anki.ts#L575-L633), [batch sizes](https://github.com/killergerbah/asbplayer/blob/ff63e8fff2aaa0171ab36b1977346500713e2667/common/anki/anki.ts#L8-L10) | 29,333 (441, 505 MB) | 9,072 (441, 475 MB) | **1,257** (8, 79 MB) |
| **asbplayer:** 10-second poll for edited or reviewed cards | [poll](https://github.com/killergerbah/asbplayer/blob/ff63e8fff2aaa0171ab36b1977346500713e2667/common/anki/anki.ts#L353-L364) | 62 | **3.2** | 3.8 |
| **Obsidian_to_Anki:** regenerate the note-type table (every note type's field names), for 20 note types | [names](https://github.com/ObsidianToAnki/Obsidian_to_Anki/blob/feb3db2708559bf386412ef6f8be00753faf7775/src/settings.ts#L350-L356), [fields](https://github.com/ObsidianToAnki/Obsidian_to_Anki/blob/feb3db2708559bf386412ef6f8be00753faf7775/main.ts#L62-L71) | 1,311 (21) | 30 (21) | **6.0** (1) |
| **anki-mcp-server:** review history for one deck | [one deck](https://github.com/ankimcp/anki-mcp-server/blob/2b2f9892d14dffa7f4fdedd05c4bcea09a4f61f5/src/mcp/primitives/essential/tools/review-stats/review-stats.tool.ts#L143-L157) | 1,664 (1, 9.3 MB) | **484** (1, 8.0 MB) | 496 (1, 20 MB) |
| **anki-mcp-server:** review history for all decks | [all decks](https://github.com/ankimcp/anki-mcp-server/blob/2b2f9892d14dffa7f4fdedd05c4bcea09a4f61f5/src/mcp/primitives/essential/tools/review-stats/review-stats.tool.ts#L248-L285) | 248,603 (2, 32 MB) | 1,132 (2, 27 MB) | **905** (1, 38 MB) |
| **Fill in a just-mined note** with its audio and a screenshot (Game Sentence Miner, Nagare, SubMiner, Manatan, mokuro-reader): the newest note, its fields, one update carrying both files, then a tag | [newest note](https://github.com/bpwhelan/Nagare/blob/87f4fd2/src/anki.rs#L301), [update with files](https://github.com/Gnathonic/mokuro-reader/blob/b82f8f3/src/lib/anki-connect/index.ts#L1097) | 283 (4) | 32 (4) | **23** (2) |
| **A pop-up dictionary** (Hachidori, Hoshi Reader, JL) checks a popup's 4 entries in one request, mines one with its files inside the note, and checks again | [check](https://github.com/bee-san/hachidori/blob/6c208d7/extension/anki-duplicates.js#L110), [add](https://github.com/bee-san/hachidori/blob/6c208d7/extension/anki-mining.js#L220) | 234 (3) | 26 (3) | **26** (3) |
| **Tabbi:** a study widget's refresh: every deck's due counts, today's and each day's review counts, and the last 30 days of reviews | [counts](https://github.com/ethanwchen/tabbi/blob/0c26aac/Sources/TabbiKitCore/Anki/AnkiConnectClient.swift#L143), [reviews](https://github.com/ethanwchen/tabbi/blob/0c26aac/Sources/TabbiKitCore/Anki/AnkiConnectClient.swift#L187) | 439 (5) | **66** (5) | 117 (4) |
| **Jiten:** import a deck's known words and review history (Kaishi 1.5k): its cards' details with only the fields Jiten reads, then their reviews | [cards](https://github.com/Sirush/Jiten/blob/d62ae140/Jiten.Web/app/components/AnkiConnectImport.vue#L169), [reviews](https://github.com/Sirush/Jiten/blob/d62ae140/Jiten.Web/app/components/AnkiConnectImport.vue#L184) | 40,615 (2, 20 MB) | 984 (2, 17 MB) | **705** (2, 13 MB) |
| **Anki Miner:** add an episode's 150 mined words at once, each with an audio file and a picture sent by path, after a duplicate check | [check](https://github.com/0xzerolight/anki_miner/blob/c540e4c/anki_miner/services/anki_service.py#L1934), [add](https://github.com/0xzerolight/anki_miner/blob/c540e4c/anki_miner/orchestration/episode_processor.py#L3391) | 8,543 (5) | 4,581 (5) | **3,388** (2) |

Links point to each client at the commit that was read. Where a client's
behavior depends on settings, the workload uses the defaults unless the row
says otherwise.

Nagare also checks its word-mining settings exactly as Yomitan opens its
own, so the settings workload (`client_settings`) now counts for both.

**How to read it:**

- **Request counts come from the clients.** asbplayer fetches card details in
  batches of 10, because full card records are large; Obsidian_to_Anki asks for
  each note type's fields separately. The Tsunagi API does each goal in as few
  requests as it allows, selecting only the fields the client reads.
- **AnkiConnect's small requests take about 60 ms each** even when the work is
  tiny, as in the change poll (about 30 ms before its October 2026 rewrite).
  That per-request delay is why its many-request goals are slow: reading 20
  note types' fields one request each took 1.3 s.
- **The note types' fields** take one request per note type, so the result
  depends on how many a collection has. The test profile has 113, far more
  than most, so the workload reads the first 20 by name, as a collection with
  20 would; the Tsunagi API asks for those 20 by name. Reading all 113
  (2026-11-26, other add-ons on) took 7,168 ms through AnkiConnect, 158
  through the Shim and 12 through the Tsunagi API.
- **Known words:** AnkiConnect returns every note with all its fields, and
  Yomine keeps the three it needs from the note types it's set up for. The
  Tsunagi API column is Yomine's own Tsunagi mode
  ([`tsunagi.rs`](https://github.com/mcgrizzz/Yomine/blob/73badd8/src/anki/tsunagi.rs)):
  the note IDs, then only those note types' notes with those three fields
  (`fields[name in [...]]`), then each first card's latest interval, one row
  per card (`distinct_on=card_id`). Its answers total 1.2 MB against
  AnkiConnect's 85 MB.
- **Review histories:** the Tsunagi API's answers are larger, because each
  row repeats its field names: for one deck's reviews, about 20 MB against
  `cardReviews`' 9 MB of plain arrays. For one deck the Shim is faster
  (484 ms against 496); for all decks the Tsunagi API is (905 against 1,132).
- **What's timed:** from the first request to the client having what it asked
  for, including what the client itself does with it (Yomine's vocab,
  asbplayer's cache). Sorting or reshaping an answer only so the three APIs'
  answers can be compared happens after the clock stops: for the review
  histories that was 220 to 410 ms for every API.
- **AnkiConnect's review history of all decks** asks for every card's reviews
  in one `getReviewsOfCards` request. Before its October 2026 rewrite that took
  1.2 s; in the version measured here it takes 249 s for the same answer.
  Jiten's import is slow for the same reason: of its 41 s, `cardsInfo` took
  0.46 s and `getReviewsOfCards`, for that one deck's cards, the rest.
- **Review statistics (Tabbi):** the Tsunagi API counts today's reviews with
  one query (20 ms), but its per-day counts still come from Anki's statistics,
  which build every graph at once: 86 of its 117 ms. The AnkiConnect Shim
  counts each day's reviews with one query (49 ms). All three count them as Anki does, leaving out set due date,
  forget and reschedule entries.
- **Listing duplicates:** Yomitan finds the matching notes with a search on
  the selected note type's first field name, which reads every note. The
  Tsunagi API asks for notes whose first field matches, using the index Anki's
  duplicate check uses. Both give the same notes on this profile. With "Check
  for duplicates across all models" on, the check's own IDs are the list, so
  the Tsunagi API needs one request. On the owner's desktop (2026-09-30),
  Yomitan's own `multi` of these searches took 349 ms; one search, repeated
  alone, took about 60 ms through the AnkiConnect Shim or the Tsunagi API
  alike.
- **Each card's latest review:** what AnkiConnect's `getIntervals` reads.
  On the owner's desktop (2026-10-01, 283,025 reviews), every review row
  took 572 ms and 15.9 MB, with the latest per card picked by the client;
  `GET /v1/reviews?search=deck:*&distinct_on=card_id&order=id:desc` took
  44 ms and 230 KB for the same 3,986 rows.
- **Paging through sorted reviews:** `GET /v1/reviews?order=interval:desc`,
  page after page with `next_cursor`. On the owner's desktop (2026-10-01,
  283,038 reviews), a page costs the same at any depth: 30 ms for 50 rows,
  80 ms for 1,000. Walking every review 1,000 at a time took 20.5 s in 284
  pages.
- **Simplifications:** asbplayer's update searches only the benchmark deck
  instead of the whole collection, to keep the test profile safe, and skips an
  optional Browser refresh. asbplayer's change poll normally also filters by
  deck and word field. The known-words workload uses the owner's Yomine setup:
  the Kiku and Kiku+ note types, with `Expression`, `ExpressionReading` and
  `Sentence`.

**Test setup:** Windows 11, client and Anki on the same machine, one API at a
time, each from a freshly started Anki. Anki was stock
26.11 installed with pip, on a data folder of its own holding a copy of the
profile and only the two add-ons (`bench_switch.py --base`); AnkiConnect
listened on port 8766, because another program had 8765. Every other add-on
was off, and Anki minimized and not focused, for all three APIs (`tools/bench_switch.py`, see
[Reproduce the benchmarks](#reproduce-the-benchmarks)). Each request uses a
new connection, one after another. Notes and media
added by a trial go into a dedicated `Tsunagi Benchmark` deck with a
`tsunagi-benchmark` tag and a `tsunagi_bench_` filename prefix, and are deleted
after each trial, outside the timed part. The run refuses to start if any
already exist, and checks at the end that the note count is unchanged. Anki
moves deleted media to its media trash; **Tools → Check Media → Empty Trash**
clears it.

### Review history before AnkiConnect 26.12.25.0

The AnkiConnect measured here collected `getReviewsOfCards` and `cardReviews`
answers 100 reviews at a time and checked every card ID again for each hundred.
[AnkiConnect 26.12.25.0](https://github.com/FooSoft/anki-connect/releases/tag/26.12.25.0)
(2026-12-25) reads them all at once. That version hasn't been measured here, so
the AnkiConnect times for the goals that read review history (both
anki-mcp-server ones, Tabbi and Jiten) don't describe it.

### Since the last run

The previous run, on 2026-12-20, measured 0.7.11 with the same Anki,
AnkiConnect, conditions, notes and benchmark runner. This run measures the
0.7.12 release: the Tsunagi API and the Shim, whose code changed. AnkiConnect's
results are the previous run's.

Anki was also restarted between the Tsunagi API and the Shim this time. Before
that, the Shim's note-adding goals were slow when they ran after the Tsunagi
API's bulk add: the 20-note file took 610 ms instead of 114, about 25 ms more
per note, until Anki restarted. Tsunagi 0.7.11 does the same when tested in that
order, so it isn't new in 0.7.12. The cause hasn't been found.

## Complete tasks

Four things a user actually does, from start to finish, each written the way
the client does it for AnkiConnect and the way an integration would for the
Tsunagi API. Median of ten runs after a first run, in milliseconds, on the same
profile as above.

| Task | Client code | AnkiConnect | AnkiConnect Shim | Tsunagi API |
| --- | --- | ---: | ---: | ---: |
| **Mine 10 new words:** ten lookups; each popup checks its own 3 to 5 entries for duplicates (some already saved), then the user adds one new word with audio, a picture and automatic suspension | [duplicates](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/background/backend.js#L651-L753), [suspend](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/background/backend.js#L808-L816) | 6,127 (80 requests, 27 KB) | 928 (80, 17 KB) | **302** (40, 18 KB) |
| **Open Yomitan's Anki settings:** the deck list, the note types, and the selected note type's fields | [lists](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/pages/settings/anki-controller.js#L439-L484), [fields](https://github.com/yomidevs/yomitan/blob/d34832d756e05dc00945e5b7d7ebc80963299a7a/ext/js/pages/settings/anki-controller.js#L1100-L1170) | 189 (3, 5.0 KB) | **4.5** (3, 4.5 KB) | 5.2 (3, 4.8 KB) |
| **Sync a note file (Obsidian_to_Anki):** 20 notes at once: 15 new (4 with a picture), 3 duplicates, one with an empty first field and one with a note type that doesn't exist | [sync request](https://github.com/ObsidianToAnki/Obsidian_to_Anki/blob/feb3db2708559bf386412ef6f8be00753faf7775/src/files-manager.ts#L172-L232), [note options](https://github.com/ObsidianToAnki/Obsidian_to_Anki/blob/feb3db2708559bf386412ef6f8be00753faf7775/src/setting-to-data.ts#L18-L26) | 386 (1, 1.4 KB) | 114 (1, 1.2 KB) | **55** (2, 2.0 KB) |
| **Show an assistant the first new cards (anki-mcp-server):** how many new cards there are in all decks, and the first 10 with their text, deck, note type and schedule | [get_cards](https://github.com/ankimcp/anki-mcp-server/blob/2b2f9892d14dffa7f4fdedd05c4bcea09a4f61f5/src/mcp/primitives/essential/tools/get-cards.tool.ts#L109-L177) | 124 (2, 688 KB) | 19 (2, 641 KB) | **17** (2, 252 KB) |

**How to read it:**

- **Mining:** each popup's duplicate check is 3 AnkiConnect requests (the
  check, then a search and a batch of searches to list the matching notes) and
  2 Tsunagi API requests (the check, then the matching notes by first field).
  Each new word then takes 5 AnkiConnect requests (store the audio, store the
  picture, add the note, find its cards, suspend them) and 2 Tsunagi API
  requests (the note with its files and card IDs, then suspend).
- **Settings:** all three ask for the deck names, the note type names, and
  then only the selected note type's fields.
- **Note file:** Obsidian_to_Anki sends the whole sync as one `multi` request:
  a deck creation and an `addNote` per note, then the pictures. The Tsunagi
  API takes two requests: check the deck exists, then add the 20 notes, each
  with its picture. Each note succeeds or fails on its
  own in every API, and a word that appears twice in the file is added once.
  The workload sends the pictures' bytes, where Obsidian_to_Anki sends file
  paths (reading a file needs the local-files permission), and leaves out the
  tag list and edits the same request carries.
- **First cards:** both APIs send every matching card's ID, which the tool
  counts for its total; that list is most of the data. AnkiConnect's
  `cardsInfo` then returns each card's full question, answer and styling,
  where the Tsunagi API returns the 10 cards with only the fields the tool
  uses.
- **Same answers:** all four tasks gave identical results through all three
  APIs: the same duplicates and matching notes, the same outcome for every
  note in the file, the same notes, tags, suspended cards and media, and the
  same total and first 10 cards.

## Many clients at once

**What happens:** a test client releases N requests at the same moment. Each
opens its own new connection and asks for the IDs of every note in a real Anki
testing profile (4,547 notes for AnkiConnect, 4,561 for the later runs). Each request gets **5 seconds**. Every level runs three
times, and the tables add the three runs together.

### Requests answered

| Simultaneous requests | AnkiConnect | AnkiConnect Shim | Tsunagi |
| --- | --- | --- | --- |
| 1 | 3 / 3 | 3 / 3 | 3 / 3 |
| 16 | 48 / 48 | 48 / 48 | 48 / 48 |
| 64 | 124 / 192 | 192 / 192 | 192 / 192 |
| 256 | 145 / 768 | 768 / 768 | 768 / 768 |

"Answered" means a complete response with exactly the expected note IDs.
**Every AnkiConnect failure was a refused connection:** the client got no
response at all, not an error message or a timeout. On this Windows machine,
each refusal took about **2 seconds** to report. Those clients waited, then
got nothing.

### Time until the whole burst finished

The clock starts when all requests are released. It stops when the last one has
either succeeded or failed, so **failures are included**. Values are the median
of the three runs, in milliseconds.

| Simultaneous requests | AnkiConnect | AnkiConnect Shim | Tsunagi |
| --- | ---: | ---: | ---: |
| 1 | 33 | 3 | 6 |
| 16 | 1,156 | 27 | 60 |
| 64 | 2,260 | 112 | 243 |
| 256 | 2,597 | 371 | 858 |

AnkiConnect's bursts at 64 and 256 take over two seconds. About a third of its
requests at 64 end in a refusal, and most at 256.

### How long a successful request waited

Median / 95th percentile in milliseconds, for each request that got an answer,
from release to the complete, verified response. **Failed requests are not
included.** AnkiConnect's 64 and 256 rows describe only the requests that got
through (124 and 145 of them).

| Simultaneous requests | AnkiConnect | AnkiConnect Shim | Tsunagi |
| --- | --- | --- | --- |
| 1 | 32.6 / 33.5 | 3.2 / 3.9 | 5.5 / 6.0 |
| 16 | 612.9 / 1,124.9 | 25.9 / 33.0 | 58.2 / 64.2 |
| 64 | 1,186.8 / 2,187.2 | 103.4 / 122.5 | 217.3 / 252.3 |
| 256 | 1,559.1 / 2,525.4 | 263.9 / 364.1 | 570.2 / 855.0 |

The Tsunagi API still plans the query and builds its response envelope, which
the AnkiConnect Shim does not. Both use the IDs Anki's search returns without
loading the notes, and every request reads fresh data.

### A longer timeout doesn't stop AnkiConnect's refusals

With a **30-second** limit instead of 5, a 256-request burst still left
AnkiConnect with 154 / 768 answered (up from 145 with 5 seconds) and 614
refused. The AnkiConnect Shim and
the Tsunagi API each answered 768 / 768.

Across both limits, the AnkiConnect Shim and the Tsunagi API each answered
**1,779 / 1,779** requests. AnkiConnect answered **474 / 1,779** and refused
1,305 connections. These counts describe this burst pattern on this Windows
machine, not a general limit on the number of clients.

### Clients that hang up or stall

| Situation | AnkiConnect | AnkiConnect Shim | Tsunagi |
| --- | --- | --- | --- |
| A client disconnects while sending headers, or right after sending a request (384 attempts) | 286 got that far; 98 were refused first. Later requests worked. | All 384 got that far. Later requests worked. | All 384 got that far. Later requests worked. |
| One client starts an upload and stops sending. Another client makes a normal request meanwhile (3 attempts, 1-second limit). | All 3 took longer than 1 second | 4.0–5.1 ms | 6.8–10.1 ms |

A request that was sent before the client hung up may or may not have run; the
test only checks that the server keeps working.

### Test setup

- **Machine:** Windows, client and Anki on the same machine (loopback).
- **Anki:** full desktop 26.09.2 with the same testing profile, which had 4,547
  notes for the AnkiConnect run and 4,561 for the later runs.
- **Request:** `findNotes` through AnkiConnect and the AnkiConnect Shim;
  `GET /v1/notes?select=id&search=` through the Tsunagi API. No pagination.
- **Isolation:** one add-on enabled at a time, with Anki restarted when switching
  between AnkiConnect and Tsunagi. Tsunagi reported version **0.2.0**, running
  the working tree after `c717ceb` with the single-field query fix.
- **No retries.** Every attempt opens a new connection. The client only reads;
  it does not change collection data.

The runner checks the profile name and the server's identity before testing.
This benchmark does not cover write cancellation, media uploads, connection
pooling, or sustained traffic over a long period.

## Reproduce the benchmarks

### Real client workloads

Start Anki with a testing profile that has a `Kiku` note type with an
`Expression` field, `Mining` and `Kaishi 1.5k` decks, and review history, then
run on the same machine:

```sh
python tools/benchmark_workloads.py \
  --url http://127.0.0.1:7777 --profile "YOUR TEST PROFILE" \
  --implementation native --output dist/benchmarks/workloads-native.json
```

Repeat with `--implementation shim`, then with AnkiConnect enabled instead of
Tsunagi and `--implementation upstream --url http://127.0.0.1:8765`. On
Windows, `python tools/bench_switch.py ankiconnect --profile "YOUR TEST PROFILE"`
closes Anki, turns AnkiConnect on and Tsunagi off, starts Anki again and waits
until AnkiConnect answers; `bench_switch.py tsunagi` switches back. Both turn
every other add-on off: add-ons that draw on the deck list redraw after each
card change while Anki has focus, and every request waits for them (Study Time
Stats added about half a second per card change on the test profile). They
also minimize Anki once it answers and leave it unfocused: while Anki's window
has the focus, it redraws the deck list after every card change, and Qt counts
a window minimized straight after start as focused (the mining session took
514 ms that way against 354 unfocused).
`bench_switch.py restore --profile "YOUR USUAL PROFILE"` puts all add-ons back
as they were and starts Anki on that profile.
To leave your everyday Anki as it is, install stock Anki with pip in a venv of
its own, copy the profile into a data folder of its own, and pass
`--base <that folder> --anki-exe <venv>\Scripts\ankiw.exe` (`ankiw.exe` starts
Anki without a console window). If another program has port 8765, set the
copy's AnkiConnect `webBindPort` to another port and pass it as
`--ankiconnect-port`.
`--workloads` runs a subset, `--repeats` sets the number of timed runs, and
`--timeout` how many seconds each request may take (120 by default). The
runner writes to the profile; use a testing profile.

To add a run to that history, name the reports
`workloads-<native|shim|upstream>-<date>.json` (a run finished or retried in
more reports: `workloads-upstream-<date>-<anything>.json`), then run
`python tools/extract_benchmarks.py --date <date> --tsunagi <version>
--anki <version> --ankiconnect "<which build>" --conditions "<other add-ons,
window>"`. A workload timed again later goes in the same run as another
report for its date (`workloads-native-<date>-again.json`): a later report's
times replace an earlier one's, and the run's conditions should say so.

#### What to measure again

A run measures the APIs whose results could have changed, and takes the
others from the last run with `--reuse "AnkiConnect=<date>"`:

| What changed | Measure again |
| --- | --- |
| Tsunagi's code | the Tsunagi API and the AnkiConnect Shim |
| The AnkiConnect build | AnkiConnect |
| How a workload asks the Tsunagi API (its `tsunagi` method) | the Tsunagi API |
| How a workload asks AnkiConnect (its `ankiconnect` method) | AnkiConnect and the AnkiConnect Shim |
| Anki, the conditions (other add-ons, window), the test collection, the runner's shared code (its client, timing and setup), the machine or the runner's Python | all three |

The extractor refuses a reuse when the earlier run's Anki, conditions,
collection or the API's own version differ from this run's, or its reports'
runner, machine or Python do, and names what changed. The runner is compared
by the side that measures the API: `side_sha256` in
`tools/benchmark_workloads.py` hashes it without the other side's methods,
the workloads' descriptions, comments and the report writing. The site shows
when each reused API was measured.

### Many clients at once

Start Anki with a testing profile, then run the client on the same operating
system as Anki:

```sh
python tools/benchmark_connections.py \
  --url http://127.0.0.1:7777 --profile "YOUR TEST PROFILE" \
  --implementation shim --output dist/benchmarks/live-connections-shim.json
```

`--implementation shim` measures the AnkiConnect Shim, `native` the Tsunagi API
and `upstream` AnkiConnect. Repeat with `--implementation native` in the same
session. Then disable Tsunagi, enable AnkiConnect, restart Anki, and run with
`--implementation upstream` and AnkiConnect's port. Keep the profile, server
settings and background activity the same. `--preflight-only` checks the setup
without load. If needed, set `TSUNAGI_BENCH_API_KEY` in the client's
environment; keys are not saved in reports.

## Raw reports

Results are saved locally as JSON under `dist/benchmarks/` (not committed): `workloads-*.json` for the
client workloads and `live-connections-*.json` for the burst test. What they
record is described in
[performance notes](performance_notes.md#live-connection-reports).
