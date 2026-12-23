"""SubMiner: Electron overlay joining mpv and Yomitan; mines subtitle lines into Anki notes.

Its own requests go through src/anki-connect.ts AnkiConnectClient.invoke: axios
POST {action, version: 6, params} (params {} when none, no key), Content-Type
application/json, straight to ankiConnect.url (default http://127.0.0.1:8765).
An answer whose error is truthy throws; otherwise result is used. A request
that fails on the network (reset, refused, timeout after 10 s, 30 s for
storeMediaFile) is retried up to 3 times, addNote included. The stats server
(src/core/services/stats-server) also posts guiBrowse and notesInfo with fetch,
the same envelope.

src/anki-integration/anki-connect-proxy.ts is a second, separate path: an HTTP
proxy on ankiConnect.proxy (default 127.0.0.1:8766, on by default) that the
Yomitan bundled in SubMiner is pointed at (src/main/runtime/yomitan-anki-server.ts).
It forwards each GET or POST to proxy.upstreamUrl (default
http://127.0.0.1:8765), same path and query, and answers with the upstream's
status, body and headers. Those requests are Yomitan's, not SubMiner's; what
the proxy changes about them:
- Headers: only Content-Type is passed on (application/json when the request
  had none); Origin and the rest are dropped, and axios adds its own
  User-Agent and Accept. Anki sees a local program with no Origin, not a
  browser extension. No X-Forwarded-* header is added.
- Body: passed on byte for byte, except an addNote or updateNoteFields whose
  params carry subminerEnrich or subminerDuplicateNoteIds (SubMiner's own
  markers): those keys are removed and the body re-serialized.
- Refused, never forwarded: an Origin that isn't a browser extension or a page
  on this computer (403), a path naming another server (400), a body over
  64 MB (413). OPTIONS is answered by the proxy itself (204); other methods
  get 405. A forwarded request that takes over 15 s gets 502.
- Answer: the upstream's status and body unchanged; its headers are copied
  except Content-Length, Vary and Access-Control-*, which are the proxy's own
  (the request's Origin allowed, nothing without one).
After forwarding, the proxy reads the answer to addNote (a positive id at
result, or the bare result for version 4 and lower), addNotes (the ids in
result) and multi (each addNote/addNotes item, bare or {result, error}), and
queues the new notes for enrichment: the requests below (notesInfo, findNotes,
storeMediaFile, updateNoteFields, addTags), sent by AnkiConnectClient directly,
not through the proxy. A note Yomitan overwrote (updateNoteFields) gets only
media and MiscInfo, and is never grouped or deleted.
"""

from clients.support import NOTE

CLIENT = {
    "name": "SubMiner",
    # For docs/compatible_clients.md (tools/compatible_clients.py).
    "about": "mpv overlay with Yomitan; mines subtitles into cards",
    "kind": "mining",  # its heading on the site: mining, sync or other
    "untested": ["guiBrowse", "sync"],  # actions it sends that aren't checked
    "repo": "https://github.com/ksyasuda/SubMiner",
    "commit": "833fca9",
    "read": "2026-12-23",
    "files": [
        "src/anki-connect.ts",
        "src/anki-integration/anki-search.ts",
        "src/anki-integration/field-grouping-merge.ts",
        "src/anki-integration/anki-connect-proxy.ts",
        "src/anki-integration.ts",
        "src/anki-integration/card-creation.ts",
        "src/anki-integration/card-kinds.ts",
        "src/anki-integration/duplicate.ts",
        "src/anki-integration/field-grouping.ts",
        "src/anki-integration/field-grouping-workflow.ts",
        "src/anki-integration/known-word-cache.ts",
        "src/anki-integration/known-word-maturity.ts",
        "src/anki-integration/note-update-workflow.ts",
        "src/anki-integration/pending-youtube-media-queue.ts",
        "src/anki-integration/polling.ts",
        "src/core/services/stats-server/mining-routes.ts",
        "src/core/services/stats-server/integration-routes.ts",
        "src/main/runtime/anki-setup.ts",
        "src/core/services/tokenizer/anki-setup-backend.ts",
        "src/main/runtime/config-settings-runtime.ts",
        "src/main/runtime/overlay-notifications-runtime.ts",
        "src/main/runtime/yomitan-anki-server.ts",
        "src/main/assemblies/plugins.ts",
        "src/config/definitions/defaults-integrations.ts",
        "assets/plugins/episode-tags/main.js",
        "assets/plugins/anki-sync/main.js",
    ],
    "uses": "axios (fetch in the stats server), version 6, params always sent ({} when none), no key setting",
    "notes": (
        "Requests that Yomitan sends through SubMiner's AnkiConnect proxy (port 8766) are Yomitan's "
        "(a tested tool); the proxy passes their body and answer through unchanged but drops Origin, "
        "so Anki sees a local program; the proxy itself refuses web pages from other computers. "
        "With a deck configured, duplicate searches stay in that deck and a new card outside it "
        "isn't updated (findNotes \"deck:D\" nid:N); grouping keeps both cards when one has content "
        "the other has no field for. The Yomitan bundled with SubMiner is a fork "
        "(ksyasuda/subminer-yomitan) and Hachidori is a separate engine; neither is covered here. "
        "Field names follow the user's settings (defaults Expression, Sentence, SentenceAudio, "
        "Picture, MiscInfo); the cases use the seeded Basic note. Plugins can send any action "
        "through the plugin API (src/main/assemblies/plugins.ts, no retries): the bundled "
        "episode-tags plugin sends addTags, anki-sync sends sync. The Anki setup assistant "
        "(anki-setup.ts) lists deckNames, modelNames and modelFieldNames through "
        "AnkiConnectClient, same envelope; its check of the Yomitan backend "
        "(anki-setup-backend.ts, run in Yomitan's hidden page, so Yomitan's own request) "
        "sends those three as version 2 with the Yomitan apiKey as key when one is set, "
        "and expects a bare list back: Yomitan's envelope, not declared here."
    ),
}

ENVELOPE = {"version": 6, "params": "always", "key": "absent", "method": "POST"}

# Each action its code sends: (each distinct request's shape, tests/clients/support.py;
# what it reads of the answer).
SENDS = {
    # AnkiConnectClient.addNote: tags left out when none are configured (default ["SubMiner"]).
    # Sentence cards (card-creation.ts) and the stats page's mining (mining-routes.ts).
    "addNote": (
        [{"note": NOTE}, {"note": {"deckName": str, "fields": {str: str}, "modelName": str}}],
        ("result", "error"),
    ),
    # Configured tags, tags merged from a duplicate, episode-tags plugin: joined with spaces.
    "addTags": ([{"notes": [int], "tags": str}], ("error",)),
    # mining-routes.ts moveNoteToConfiguredDeck: only when findCards found cards.
    "changeDeck": ([{"cards": [int], "deck": str}], ("error",)),
    "deckNames": ([{}], ("result", "error")),
    # Discarding a reviewed card, merging a duplicate.
    "deleteNotes": ([{"notes": [int]}], ("error",)),
    # mining-routes.ts: "nid:N".
    "findCards": ([{"query": str}], ("result", "error")),
    # '"deck:D" added:1' or "added:1" (polling, last card), duplicate and known-word searches,
    # 'nid:1,2 tag:"..."' (polling.ts), '"deck:D" nid:1,2' (anki-search.ts).
    "findNotes": ([{"query": str}], ("result", "error")),
    "modelFieldNames": ([{"modelName": str}], ("result", "error")),
    "modelNames": ([{}], ("result", "error")),
    # Batches of 50 at most; never empty. The stats page passes noteId and fields on.
    "notesInfo": (
        [{"notes": [int]}],
        (
            "result[*].noteId",
            "result[*].modelName",
            "result[*].fields.*.value",
            "result[*].tags",
            "error",
        ),
    ),
    # A word audio file named in a field, to time an animated picture (animated-image-sync.ts).
    "retrieveMediaFile": ([{"filename": str}], ("result", "error")),
    # audio_<ms>.mp3, image_<ms>.<ext>, subminer_audio_<ms>_<nid>.mp3: no folder.
    "storeMediaFile": ([{"data": str, "filename": str}], ("error",)),
    # Media and sentence fields; card-kind flags (card-kinds.ts) set one Is...Card to "x"
    # and clear the others to "".
    "updateNoteFields": (
        [
            {"note": {"fields": {str: str}, "id": int}},
            {"note": {"fields": {str: (str, "")}, "id": int}},
        ],
        ("error",),
    ),
}

# Deliberate differences from AnkiConnect this client sees, accepted (support.py).
ACCEPTS = {
    "notesInfo -1": "It sends ids Anki gave it; only -1 is answered differently, as any missing note is",
}
