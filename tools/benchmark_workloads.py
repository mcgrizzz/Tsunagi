#!/usr/bin/env python3
"""Time real client goals against a running Anki testing profile.

Each workload is a general goal apps have, taken from real AnkiConnect clients.
For AnkiConnect and the AnkiConnect Shim it sends a real client's requests; where
several clients do the goal, the way that asks AnkiConnect least (checks in one
request, files inside the note), giving AnkiConnect the benefit of the doubt. The
tools a workload names do that goal, for reference; their own requests can
differ. For the Tsunagi API it follows the client's own Tsunagi mode
(`tsunagi_from`), or else the natural way. Every trial's result is normalized and hashed, so runs
of different implementations can be checked for the same answer.

Write workloads add notes and media to a dedicated deck, tag and filename
prefix, and delete them after every trial, outside the timed section. The run
refuses to start if any of those already exist and checks at the end that the
collection's note count and the benchmark's media are back where they started.
Run one implementation at a time; restart Anki when switching between upstream
AnkiConnect and Tsunagi.
"""

from __future__ import annotations

import argparse
import ast
import asyncio
import base64
import hashlib
import json
import os
import platform
import re
import shutil
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.connection_bench import Endpoint, action_request, exchange, wire_request

DECK = "Tsunagi Benchmark"
TAG = "tsunagi-benchmark"
PREFIX = "tsunagi_bench_"
MODEL = "Kiku"
TERM_FIELD = "Expression"
BENCH_SEARCH = f'"deck:{DECK}"'
TIMEOUT = 120  # seconds per request; --timeout changes it
NOTE_TYPES = 20  # how many note types note_type_fields reads: a typical collection's


class Client:
    """Sequential requests, one new connection each, counting requests and bytes.

    While `started` is set, each request is also logged: what it was (the
    action, or the method and path without the query, so no search terms) and
    when it started and ended, in ms from `started`."""

    def __init__(self, endpoint, api_key, timeout=TIMEOUT):
        self.endpoint, self.api_key, self.timeout = endpoint, api_key, timeout
        self.requests = self.response_bytes = 0
        self.started, self.log = None, []

    async def _send(self, wire, what):
        sent = time.perf_counter()
        result = await exchange(self.endpoint, wire, self.timeout, return_payload=True)
        self.requests += 1
        self.response_bytes += result.get("response_bytes", 0)
        if self.started is not None:
            self.log.append(
                {
                    "what": what,
                    "start_ms": round((sent - self.started) * 1000, 2),
                    "end_ms": round((time.perf_counter() - self.started) * 1000, 2),
                    "bytes": result.get("response_bytes", 0),
                }
            )
        if result["outcome"] != "ok":
            raise RuntimeError(
                f"Request failed: { ({k: v for k, v in result.items() if k != 'payload'}) }"
            )
        return result["payload"]

    async def action(self, name, **params):
        return (await self._send(action_request(self.endpoint, name, params, self.api_key), name))[
            "result"
        ]

    async def rest(self, method, path, body=None, **query):
        what = f"{method} {path}"
        if query:
            path += "?" + urlencode(query)
        return await self._send(wire_request(self.endpoint, path, body, self.api_key, method), what)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def fields_of(note):
    """notesInfo fields ({name: {value, order}}) or Tsunagi fields ([{name, value}])."""
    if isinstance(note["fields"], dict):
        return {name: item["value"] for name, item in note["fields"].items()}
    return {item["name"]: item["value"] for item in note["fields"]}


RUN = format(time.time_ns(), "x")


def media(kind, trial, size):
    # Unique names: Anki moves deleted media to its trash, and reusing a name
    # would make later stores pay for the name collision. Same bytes every trial.
    data = hashlib.sha256(kind.encode()).digest() * (size // 32)
    return f"{PREFIX}{RUN}_{trial}_{kind}.{'mp3' if kind == 'audio' else 'jpg'}", data


def attach(note, kind, name, data, field):
    """Send a file with a Tsunagi API note instead of uploading it first: the
    field then gets the same reference the note would have held."""
    note["fields"].pop(field, None)
    note.setdefault(kind, []).append(
        {"filename": name, "data": base64.b64encode(data).decode(), "fields": [field]}
    )
    return note


def tsunagi_note(note):
    """An AnkiConnect note in the Tsunagi API's names, which say note type, not model."""
    out = {("note_type_name" if k == "modelName" else k): v for k, v in note.items()}
    if "duplicateScopeOptions" in out:
        out["duplicateScopeOptions"] = {
            ("checkAllNoteTypes" if k == "checkAllModels" else k): v
            for k, v in out["duplicateScopeOptions"].items()
        }
    return out


def placeholders(value, names):
    """Replace this trial's generated media names so results compare across trials."""
    text = json.dumps(value, ensure_ascii=False)
    for index, name in enumerate(names):
        text = text.replace(name, f"<media {index}>")
    return json.loads(text)


# --------------------------------------------------------------------------
# Workloads. `ankiconnect` serves upstream and the Shim; `tsunagi` the /v1 API.
# Each returns a normalized result. `setup`/`cleanup` are never timed.
# --------------------------------------------------------------------------


class Read:
    """What a workload read, and how to put it in the form the APIs' answers are
    compared in. The runner does that after the clock stops: no tool sorts or
    reshapes an answer for our comparison. What the tool itself does with an
    answer (Yomine's vocab, asbplayer's cache) stays in the timed part."""

    def __init__(self, answer, comparable):
        self.answer, self.comparable = answer, comparable


class Workload:
    name = ""
    source = ""  # "<tool>[ / <tool>]: the goal": tools that have it, for reference; then the goal
    tsunagi_from = None  # the tool whose own Tsunagi API code `tsunagi` follows, with where
    writes = False
    scales_with = None  # a key of the report's "collection" its request count grows with

    async def setup(self, c, ctx, trial):
        pass

    async def cleanup(self, c, ctx, trial):
        pass


class LookupDuplicates(Workload):
    name = "lookup_duplicates"
    source = (
        "Yomitan: duplicate check for a popup's entries (backend.js, anki-connect.js findNoteIds); "
        "default settings: same note type"
    )
    options = {}

    def candidates(self, ctx):
        return ctx["existing_terms"] + [f"tsunagibench{i}語" for i in range(10)]

    async def ankiconnect(self, c, ctx, trial):
        words = self.candidates(ctx)
        notes = [
            {
                "deckName": "Mining",
                "modelName": MODEL,
                "fields": {TERM_FIELD: w},
                "options": {
                    "allowDuplicate": False,
                    "duplicateScope": "collection",
                    **({"duplicateScopeOptions": self.options} if self.options else {}),
                },
            }
            for w in words
        ]
        checks = await c.action("canAddNotesWithErrorDetail", notes=notes)
        dup = [
            w
            for w, r in zip(words, checks, strict=True)
            if r.get("error") and "cannot create note because it is a duplicate" in r["error"]
        ]
        ids = {w: [] for w in dup}
        if dup:
            queries = [f'"{TERM_FIELD.lower()}:{w}"' for w in dup]
            union = await c.action("findNotes", query=" or ".join(f"({q})" for q in queries))
            if union:
                found = await c.action(
                    "multi",
                    actions=[
                        {
                            "action": "findNotes",
                            "params": {"query": f"nid:{','.join(map(str, union))} ({q})"},
                        }
                        for q in queries
                    ],
                )
                ids = {
                    w: r["result"] if isinstance(r, dict) else r
                    for w, r in zip(dup, found, strict=True)
                }
        return {w: {"duplicate": w in ids, "ids": sorted(ids.get(w, []))} for w in words}

    async def tsunagi(self, c, ctx, trial):
        words = self.candidates(ctx)
        body = [
            tsunagi_note(
                {
                    "deckName": "Mining",
                    "modelName": MODEL,
                    "fields": {TERM_FIELD: w},
                    **({"duplicateScopeOptions": self.options} if self.options else {}),
                }
            )
            for w in words
        ]
        if self.options.get("checkAllModels"):
            # The check's scope already covers every note type: its IDs are the list.
            results = (await c.rest("POST", "/v1/notes:check", body, include="duplicate_ids"))[
                "results"
            ]
            return {
                w: {"duplicate": r["state"] == "duplicate", "ids": sorted(r["duplicate_note_ids"])}
                for w, r in zip(words, results, strict=True)
            }
        # Yomitan decides "duplicate" within the note type but lists every note
        # with the word, whatever its note type (its findNotes search above).
        # So: the check without IDs, then the duplicates' notes by first field.
        results = (await c.rest("POST", "/v1/notes:check", body))["results"]
        found = {
            w: {"duplicate": r["state"] == "duplicate", "ids": []}
            for w, r in zip(words, results, strict=True)
        }
        dup = [w for w in words if found[w]["duplicate"]]
        if dup:
            where = f"first_field in {json.dumps(dup, ensure_ascii=False)}"
            for row in (await c.rest("GET", "/v1/notes", where=where, select="id,first_field"))[
                "items"
            ]:
                found[row["first_field"]]["ids"].append(row["id"])
            for w in dup:
                found[w]["ids"].sort()
        return found


class LookupDuplicatesAllModels(LookupDuplicates):
    name = "lookup_duplicates_all_models"
    source = (
        "Yomitan: the same check with 'Check for duplicates across all models' on "
        "(duplicateScopeOptions.checkAllModels)"
    )
    options = {"deckName": None, "checkChildren": False, "checkAllModels": True}


class MineWithMedia(Workload):
    name = "mine_with_media"
    source = "Yomitan / asbplayer / Yomine: add a mined note with audio and a picture"
    writes = True

    def note(self, audio, image):
        return {
            "deckName": DECK,
            "modelName": MODEL,
            "tags": [TAG],
            "fields": {
                TERM_FIELD: "tsunagibench mined",
                "Sentence": "benchmark sentence",
                "ExpressionAudio": f"[sound:{audio}]",
                "Picture": f'<img src="{image}">',
            },
        }

    async def ankiconnect(self, c, ctx, trial):
        (audio, a), (image, i) = media("audio", trial, 48 * 1024), media("image", trial, 64 * 1024)
        for name, data in ((audio, a), (image, i)):
            await c.action("storeMediaFile", filename=name, data=base64.b64encode(data).decode())
        note = self.note(audio, image)
        note["options"] = {"allowDuplicate": True}
        ctx["created"] = [await c.action("addNote", note=note)]
        ctx["media"] = [audio, image]

    async def tsunagi(self, c, ctx, trial):
        (audio, a), (image, i) = media("audio", trial, 48 * 1024), media("image", trial, 64 * 1024)
        # The files travel with the note; the names are unique, so Anki keeps them.
        note = attach(
            attach(self.note(audio, image), "audio", audio, a, "ExpressionAudio"),
            "picture",
            image,
            i,
            "Picture",
        )
        note["allowDuplicate"] = True
        created = await c.rest("POST", "/v1/notes", tsunagi_note(note))
        ctx["created"] = [item["id"] for item in created["created"]]
        ctx["media"] = [audio, image]

    async def verify(self, c, ctx, trial):
        info = (await c.action("notesInfo", notes=ctx["created"]))[0]
        stored = {name: await c.action("retrieveMediaFile", filename=name) for name in ctx["media"]}
        return placeholders(
            {
                "fields": {k: v for k, v in fields_of(info).items() if v},
                "tags": info["tags"],
                "model": info["modelName"],
                "media": {
                    name: hashlib.sha256(base64.b64decode(data)).hexdigest()
                    for name, data in stored.items()
                },
            },
            ctx["media"],
        )

    async def cleanup(self, c, ctx, trial):
        await delete_created(c, ctx)


class UpdateLastMined(Workload):
    name = "update_last_mined"
    source = (
        "asbplayer: attach a screenshot to the most recently added note (anki.ts _updateNoteFields)"
    )
    writes = True

    async def setup(self, c, ctx, trial):
        ctx["created"] = [
            await c.action(
                "addNote",
                note={
                    "deckName": DECK,
                    "modelName": MODEL,
                    "tags": [TAG],
                    "fields": {TERM_FIELD: "tsunagibench update", "Sentence": "before update"},
                    "options": {"allowDuplicate": True},
                },
            )
        ]
        ctx["media"] = []

    async def ankiconnect(self, c, ctx, trial):
        ids = await c.action("findNotes", query=f"added:1 {BENCH_SEARCH}")
        note = (await c.action("notesInfo", notes=[max(ids)]))[0]
        name, data = media("shot", trial, 64 * 1024)
        stored = await c.action(
            "storeMediaFile", filename=name, data=base64.b64encode(data).decode()
        )
        ctx["media"] = [stored]
        await c.action(
            "updateNoteFields",
            note={
                "id": note["noteId"],
                "fields": {"Picture": fields_of(note)["Picture"] + f'<img src="{stored}">'},
            },
        )
        await c.action("addTags", notes=[note["noteId"]], tags=f"{TAG}-updated")

    async def tsunagi(self, c, ctx, trial):
        page = await c.rest(
            "GET", "/v1/notes", search=f"added:1 {BENCH_SEARCH}", select="id,fields"
        )
        note = max(page["items"], key=lambda n: n["id"])
        name, data = media("shot", trial, 64 * 1024)
        stored = await c.rest(
            "POST", "/v1/media", {"filename": name, "data": base64.b64encode(data).decode()}
        )
        filename = stored["created"][0]["filename"]
        ctx["media"] = [filename]
        await c.rest(
            "PATCH",
            f"/v1/notes/{note['id']}",
            {
                "fields": {"Picture": fields_of(note)["Picture"] + f'<img src="{filename}">'},
                "add_tags": [f"{TAG}-updated"],
            },
        )

    async def verify(self, c, ctx, trial):
        info = (await c.action("notesInfo", notes=ctx["created"]))[0]
        return placeholders(
            {
                "fields": {k: v for k, v in fields_of(info).items() if v},
                "tags": sorted(info["tags"]),
            },
            ctx["media"],
        )

    async def cleanup(self, c, ctx, trial):
        await delete_created(c, ctx)


class KnownWordsSnapshot(Workload):
    name = "known_words_snapshot"
    source = (
        "Yomine: known-word refresh (state.rs get_total_vocab): the term, reading and sentence "
        "of every note of a mapped note type, then its first card's latest interval"
    )
    tsunagi_from = "Yomine's Tsunagi mode (src/anki/tsunagi.rs, sync.rs harvest at 73badd8)"
    # The owner's Yomine mapping: note type -> term, reading and sentence fields.
    mapping = {
        "Kiku": (TERM_FIELD, "ExpressionReading", "Sentence"),
        "Kiku+": (TERM_FIELD, "ExpressionReading", "Sentence"),
    }

    def vocab(self, notes):
        """What Yomine reads from each mapped note; a term and a reading make it vocab."""
        out = {}
        for note_id, model, fields, cards in notes:
            if model in self.mapping:
                term, reading, sentence = (fields.get(name) for name in self.mapping[model])
                is_vocab = cards and term is not None and reading is not None
                out[str(note_id)] = {
                    "term": term,
                    "reading": reading,
                    "sentence": sentence,
                    "card": cards[0] if is_vocab else None,
                }
        return out

    async def ankiconnect(self, c, ctx, trial):
        ids = await c.action("findNotes", query="deck:*")
        notes = await c.action("notesInfo", notes=ids)
        vocab = self.vocab((n["noteId"], n["modelName"], fields_of(n), n["cards"]) for n in notes)
        firsts = [v["card"] for v in vocab.values() if v["card"] is not None]
        intervals = dict(zip(firsts, await c.action("getIntervals", cards=firsts), strict=True))
        for v in vocab.values():
            v["interval"] = intervals.get(v.pop("card"))
        return vocab

    async def tsunagi(self, c, ctx, trial):
        # Yomine's full harvest in its Tsunagi mode (sync.rs harvest, tsunagi.rs find_notes,
        # vocab_notes, intervals): every note's ID, the mapped note types' notes among them
        # with only the fields it reads, then each first card's latest interval, 0 without one.
        ids = (
            await c.rest(
                "POST", "/v1/notes/query", {"search": "deck:*", "select": "id", "shape": "scalar"}
            )
        )["items"]
        names = sorted({name for fields in self.mapping.values() for name in fields})
        notes = (
            await c.rest(
                "POST",
                "/v1/notes/query",
                {
                    "where": [
                        f"id in {json.dumps(ids)}",
                        f"note_type_name in {json.dumps(sorted(self.mapping), ensure_ascii=False)}",
                    ],
                    "select": f"id,note_type_name,cards,fields[name in {json.dumps(names, ensure_ascii=False)}].(name,value)",
                },
            )
        )["items"]
        vocab = self.vocab((n["id"], n["note_type_name"], fields_of(n), n["cards"]) for n in notes)
        firsts = [v["card"] for v in vocab.values() if v["card"] is not None]
        latest = {}
        if firsts:
            latest = {
                r["card_id"]: r["interval"]
                for r in (
                    await c.rest(
                        "POST",
                        "/v1/reviews/query",
                        {
                            "search": f"cid:{','.join(map(str, firsts))} -is:new",
                            "distinct_on": "card_id",
                            "order": "id:desc",
                            "select": "card_id,interval",
                        },
                    )
                )["items"]
            }
        for v in vocab.values():
            card = v.pop("card")
            v["interval"] = None if card is None else latest.get(card, 0)
        return vocab


class MinedWordsCache(Workload):
    name = "mined_words_cache"
    source = (
        "asbplayer: first build of the mined-words cache (dictionary-db-anki.ts): notes, card "
        "details in batches, suspension and status searches; word field Expression, sentence "
        "field Sentence, deck Mining, mature cutoff 21"
    )
    query = '("deck:Mining") ("Expression:_*" OR "Sentence:_*")'
    mature = 21

    async def statuses(self, find, card_ids):
        # asbplayer's _processAnkiCardStatuses: the first matching search wins, and
        # it stops once every card has a status. prop:s needs FSRS; else prop:ivl.
        q, grad, remaining, status = self.query, -(-self.mature // 2), set(card_ids), {}

        def assign(ids, label):
            for cid in ids:
                if cid in remaining:
                    status[cid] = label
                    remaining.discard(cid)

        assign(await find(f"is:new ({q})"), "unknown")
        if remaining:
            assign(await find(f"is:learn ({q})"), "learning")
        if remaining:
            props = ["prop:s", "prop:ivl"][0 if await find(f"prop:s>=0 ({q})") else 1 :]
            for prop in props:
                for label, cond in (
                    ("graduated", f"{prop}<{grad}"),
                    ("young", f"{prop}>={grad} {prop}<{self.mature}"),
                    ("mature", f"{prop}>={self.mature}"),
                ):
                    assign(await find(f"-is:new -is:learn {cond} ({q})"), label)
                    if not remaining:
                        return status
        return status

    @staticmethod
    def result(notes, cards, suspended, status):
        out = {}
        for note in notes:
            fields = {k: v.strip() for k, v in note["fields"].items() if v.strip()}
            modified = max([note["mod"]] + [cards[cid]["mod"] for cid in note["cards"]])
            for cid in note["cards"]:
                out[str(cid)] = {
                    "note": note["id"],
                    "fields": fields,
                    "modified": modified,
                    "suspended": bool(suspended[cid]),
                    "deck": cards[cid]["deck"],
                    "model": cards[cid]["model"],
                    "due": cards[cid]["due"],
                    "status": status.get(cid),
                }
        return out

    async def ankiconnect(self, c, ctx, trial):
        note_ids = await c.action("findNotes", query=self.query)
        infos = []
        for i in range(0, len(note_ids), 100):
            infos += await c.action("notesInfo", notes=note_ids[i : i + 100])
        card_ids = [cid for n in infos for cid in n["cards"]]
        mods = {m["cardId"]: m["mod"] for m in await c.action("cardsModTime", cards=card_ids)}
        cards = {}
        for i in range(0, len(card_ids), 10):  # every card is new to an empty cache
            for info in await c.action("cardsInfo", cards=card_ids[i : i + 10]):
                cards[info["cardId"]] = {
                    "deck": info["deckName"],
                    "model": info["modelName"],
                    "due": info["due"],
                    "mod": mods[info["cardId"]],
                }
        suspended = dict(zip(card_ids, await c.action("areSuspended", cards=card_ids), strict=True))

        async def find(query):
            return await c.action("findCards", query=query)

        notes = [
            {
                "id": n["noteId"],
                "mod": n["mod"],
                "cards": n["cards"],
                "fields": {k: v["value"] for k, v in n["fields"].items()},
            }
            for n in infos
        ]
        return self.result(notes, cards, suspended, await self.statuses(find, card_ids))

    async def tsunagi(self, c, ctx, trial):
        notes = (
            await c.rest("GET", "/v1/notes", search=self.query, select="id,modified,cards,fields")
        )["items"]
        card_ids = [cid for n in notes for cid in n["cards"]]
        rows = (
            await c.rest(
                "POST",
                "/v1/cards/query",
                {
                    "search": "cid:" + ",".join(map(str, card_ids)),
                    "select": "id,deck_name,note_type_name,due,modified,suspended",
                },
            )
        )["items"]
        cards = {
            r["id"]: {
                "deck": r["deck_name"],
                "model": r["note_type_name"],
                "due": r["due"],
                "mod": r["modified"],
            }
            for r in rows
        }

        async def find(query):
            return (await c.rest("GET", "/v1/cards", search=query, select="id", shape="scalar"))[
                "items"
            ]

        notes = [
            {
                "id": n["id"],
                "mod": n["modified"],
                "cards": n["cards"],
                "fields": {f["name"]: f["value"] for f in n["fields"]},
            }
            for n in notes
        ]
        return self.result(
            notes,
            cards,
            {r["id"]: r["suspended"] for r in rows},
            await self.statuses(find, card_ids),
        )


class ChangePoll(Workload):
    name = "change_poll"
    source = "asbplayer: 10-second poll for edited or reviewed cards"
    query = f"(edited:1 OR rated:1) -{BENCH_SEARCH}"

    async def ankiconnect(self, c, ctx, trial):
        return Read(await c.action("findCards", query=self.query), sorted)

    async def tsunagi(self, c, ctx, trial):
        return Read(
            (await c.rest("GET", "/v1/cards", search=self.query, select="id", shape="scalar"))[
                "items"
            ],
            sorted,
        )


class NoteTypeFields(Workload):
    name = "note_type_fields"
    source = (
        f"Obsidian_to_Anki: setup reads every note type's field names, one request each; "
        f"timed as a collection with {NOTE_TYPES} note types would be"
    )
    # One request per note type, so the collection's own count (113 on the
    # benchmark profile, far more than most) would decide the result. The first
    # NOTE_TYPES by name stand for every note type; the Tsunagi API asks for
    # them by name, which a real app reading them all wouldn't need.

    async def setup(self, c, ctx, trial):
        ctx["note_types"] = sorted(await c.action("modelNames"))[:NOTE_TYPES]

    async def ankiconnect(self, c, ctx, trial):
        await c.action("modelNames")
        return {
            name: await c.action("modelFieldNames", modelName=name) for name in ctx["note_types"]
        }

    async def tsunagi(self, c, ctx, trial):
        where = f"name in {json.dumps(ctx['note_types'], ensure_ascii=False)}"
        models = (await c.rest("GET", "/v1/note-types", where=where, select="name,fields[].name"))[
            "items"
        ]
        return {m["name"]: m["fields"] for m in models}


class PopupCheck(LookupDuplicates):
    """The duplicate check for one popup's entries (ctx["entries"])."""

    def candidates(self, ctx):
        return ctx["entries"]


class MineSession(Workload):
    name = "mine_session"
    source = (
        "Yomitan: a mining session. Ten lookups; each popup checks its own 3-5 entries "
        "(already saved words, a word left unsaved, the word to mine), then the user adds "
        "that word with audio and a picture and automatic suspension on (backend.js)"
    )
    writes = True
    new_words = [f"tsunagibench語{i}" for i in range(10)]

    def popups(self, ctx):
        """Each popup's entries: 1-3 saved words, one unsaved word, and the word to add."""
        saved = ctx["existing_terms"]
        out = []
        for i, word in enumerate(self.new_words):
            count = 1 + i % 3
            out.append(
                [saved[(2 * i + j) % len(saved)] for j in range(count)]
                + [f"tsunagibench未{i}", word]
            )
        return out

    def note(self, word, audio, image):
        return {
            "deckName": DECK,
            "modelName": MODEL,
            "tags": [TAG],
            "fields": {
                TERM_FIELD: word,
                "Sentence": f"{word} sentence",
                "ExpressionAudio": f"[sound:{audio}]",
                "Picture": f'<img src="{image}">',
            },
        }

    async def ankiconnect(self, c, ctx, trial):
        ctx["duplicates"], ctx["created"], ctx["media"] = [], [], []
        for i, (entries, word) in enumerate(zip(self.popups(ctx), self.new_words, strict=True)):
            found = await PopupCheck().ankiconnect(c, {"entries": entries}, trial)
            ctx["duplicates"].append(found)
            if found[word]["duplicate"]:
                continue
            (audio, a), (image, im) = (
                media(f"audio{i}", trial, 48 * 1024),
                media(f"image{i}", trial, 64 * 1024),
            )
            for name, data in ((audio, a), (image, im)):
                await c.action(
                    "storeMediaFile", filename=name, data=base64.b64encode(data).decode()
                )
            ctx["media"] += [audio, image]
            note = self.note(word, audio, image)
            note["options"] = {"allowDuplicate": False}
            note_id = await c.action("addNote", note=note)
            ctx["created"].append(note_id)
            await c.action("suspend", cards=await c.action("findCards", query=f"nid:{note_id}"))

    async def tsunagi(self, c, ctx, trial):
        ctx["duplicates"], ctx["created"], ctx["media"] = [], [], []
        for i, (entries, word) in enumerate(zip(self.popups(ctx), self.new_words, strict=True)):
            found = await PopupCheck().tsunagi(c, {"entries": entries}, trial)
            ctx["duplicates"].append(found)
            if found[word]["duplicate"]:
                continue
            (audio, a), (image, im) = (
                media(f"audio{i}", trial, 48 * 1024),
                media(f"image{i}", trial, 64 * 1024),
            )
            ctx["media"] += [audio, image]
            note = attach(
                attach(self.note(word, audio, image), "audio", audio, a, "ExpressionAudio"),
                "picture",
                image,
                im,
                "Picture",
            )
            created = (await c.rest("POST", "/v1/notes?include=cards", tsunagi_note(note)))[
                "created"
            ][0]
            ctx["created"].append(created["id"])
            await c.rest("POST", "/v1/cards:suspend", {"cardIds": created["cards"]})

    async def verify(self, c, ctx, trial):
        notes = await c.action("notesInfo", notes=ctx["created"]) if ctx["created"] else []
        added = {}
        for n in notes:
            fields = {k: v for k, v in fields_of(n).items() if v}
            added[fields[TERM_FIELD]] = {
                "fields": fields,
                "tags": n["tags"],
                "suspended": await c.action("areSuspended", cards=n["cards"]),
            }
        stored = {name: await c.action("retrieveMediaFile", filename=name) for name in ctx["media"]}
        return placeholders(
            {
                "duplicates": ctx["duplicates"],
                "added": added,
                "media": {
                    name: hashlib.sha256(base64.b64decode(data)).hexdigest()
                    for name, data in stored.items()
                },
            },
            ctx["media"],
        )

    async def cleanup(self, c, ctx, trial):
        await delete_created(c, ctx)


class ClientSettings(Workload):
    name = "client_settings"
    source = (
        "Yomitan / Nagare: the deck list, the note type list, and the fields of the selected note "
        "type: Yomitan opening its Anki settings (anki-controller.js), Nagare checking word mining's "
        "settings (word_mining/jobs.rs validate_settings)"
    )

    async def ankiconnect(self, c, ctx, trial):
        decks = await c.action("deckNames")
        models = await c.action("modelNames")
        fields = await c.action("modelFieldNames", modelName=MODEL)
        return {"decks": sorted(decks), "models": sorted(models), "fields": fields}

    async def tsunagi(self, c, ctx, trial):
        decks = (await c.rest("GET", "/v1/decks", select="name", shape="scalar"))["items"]
        models = (await c.rest("GET", "/v1/note-types", select="name", shape="scalar"))["items"]
        fields = (
            await c.rest("GET", "/v1/note-types", where=f'name=="{MODEL}"', select="fields[].name")
        )["items"]
        return {"decks": sorted(decks), "models": sorted(models), "fields": fields[0]["fields"]}


REVIEW_FIELDS = "id,card_id,rating,interval,last_interval,ease_factor,duration_ms,type"


def review_rows(rows):
    """Tsunagi review rows as sorted [card, id, ease, ivl, last ivl, factor, time, type]."""
    return sorted(
        [
            r["card_id"],
            r["id"],
            r["rating"],
            r["interval"],
            r["last_interval"],
            r["ease_factor"],
            r["duration_ms"],
            r["type"],
        ]
        for r in rows
    )


class ReviewHistory(Workload):
    name = "review_history"
    source = (
        "anki-mcp-server: review statistics for one deck (review-stats.tool.ts), "
        "one cardReviews request; the deck's own cards, not its subdecks"
    )
    deck = "Kaishi 1.5k"

    async def ankiconnect(self, c, ctx, trial):
        # cardReviews tuples: id, card, usn, ease, ivl, last ivl, factor, time, type.
        return Read(
            await c.action("cardReviews", deck=self.deck, startID=0),
            lambda rows: sorted([r[1], r[0], r[3], r[4], r[5], r[6], r[7], r[8]] for r in rows),
        )

    async def tsunagi(self, c, ctx, trial):
        search = f'"deck:{self.deck}" -"deck:{self.deck}::*"'
        return Read(
            (await c.rest("GET", "/v1/reviews", search=search, select=REVIEW_FIELDS))["items"],
            review_rows,
        )


class ReviewHistoryAll(Workload):
    name = "review_history_all"
    source = (
        "anki-mcp-server: review statistics for all decks (review-stats.tool.ts "
        "fetchCollectionReviews): every card, then one getReviewsOfCards"
    )

    async def ankiconnect(self, c, ctx, trial):
        cards = await c.action("findCards", query="deck:*")
        return Read(
            await c.action("getReviewsOfCards", cards=cards),
            lambda by_card: sorted(
                [
                    int(cid),
                    r["id"],
                    r["ease"],
                    r["ivl"],
                    r["lastIvl"],
                    r["factor"],
                    r["time"],
                    r["type"],
                ]
                for cid, reviews in by_card.items()
                for r in reviews
            ),
        )

    async def tsunagi(self, c, ctx, trial):
        return Read(
            (await c.rest("GET", "/v1/reviews", search="deck:*", select=REVIEW_FIELDS))["items"],
            review_rows,
        )


class SyncNotesBatch(Workload):
    name = "sync_notes_batch"
    source = (
        "Obsidian_to_Anki: syncing a file of 20 notes in one request (files-manager.ts requests_1): "
        "new notes, some with a picture, duplicates, and notes Anki rejects"
    )
    writes = True
    PICTURES = 4

    def notes(self, trial):
        """The file's notes, in order, with the picture names they use (index -> media)."""
        word = lambda i: f"tsunagibatch{i}"
        rows = [word(i) for i in range(15)]
        rows += [
            "tsunagibatch-dup0",
            "tsunagibatch-dup1",  # saved before, by setup
            word(5),  # the same card twice in the file
            "",  # an empty first field
            "tsunagibatch-missing-type",
        ]  # a note type that doesn't exist
        pictures = {i: media(f"batch{i}", trial, 48 * 1024) for i in range(self.PICTURES)}
        notes = []
        for i, term in enumerate(rows):
            fields = {TERM_FIELD: term, "Sentence": f"{term or 'no word'} from a note file"}
            if i in pictures:
                fields["Picture"] = f'<img src="{pictures[i][0]}">'
            notes.append(
                {
                    "deckName": DECK,
                    "modelName": "Tsunagi Missing Type" if i == 19 else MODEL,
                    "fields": fields,
                    "tags": [TAG],
                    "options": {"allowDuplicate": False, "duplicateScope": "deck"},
                }
            )
        return notes, pictures

    async def setup(self, c, ctx, trial):
        for term in ("tsunagibatch-dup0", "tsunagibatch-dup1"):
            await c.action(
                "addNote",
                note={
                    "deckName": DECK,
                    "modelName": MODEL,
                    "tags": [TAG],
                    "fields": {TERM_FIELD: term, "Sentence": "saved before"},
                },
            )
        ctx["created"], ctx["media"] = [], []

    @staticmethod
    def outcome(error):
        if error is None:
            return "added"
        text = str(error).lower()
        return "duplicate" if "duplicate" in text else "empty" if "empty" in text else "rejected"

    async def ankiconnect(self, c, ctx, trial):
        notes, pictures = self.notes(trial)
        results = await c.action(
            "multi",
            actions=[
                {
                    "action": "multi",
                    "params": {
                        "actions": [
                            {"action": "createDeck", "params": {"deck": n["deckName"]}}
                            for n in notes
                        ]
                    },
                },
                {
                    "action": "multi",
                    "params": {
                        "actions": [{"action": "addNote", "params": {"note": n}} for n in notes]
                    },
                },
                {
                    "action": "multi",
                    "params": {
                        "actions": [
                            {
                                "action": "storeMediaFile",
                                "params": {
                                    "filename": name,
                                    "data": base64.b64encode(data).decode(),
                                },
                            }
                            for name, data in pictures.values()
                        ]
                    },
                },
            ],
        )
        unwrap = lambda r: r["result"] if isinstance(r, dict) and "result" in r else r
        ctx["media"] = [unwrap(r) for r in unwrap(results[2])]
        ctx["outcomes"] = [
            self.outcome(r.get("error") if isinstance(r, dict) else None)
            for r in unwrap(results[1])
        ]

    async def tsunagi(self, c, ctx, trial):
        notes, pictures = self.notes(trial)
        # The deck exists already here; a client creates it only when it's missing.
        decks = sorted({n["deckName"] for n in notes})
        found = (
            await c.rest(
                "GET",
                "/v1/decks",
                where=f"name in {json.dumps(decks)}",
                select="name",
                shape="scalar",
            )
        )["items"]
        for name in set(decks) - set(found):
            await c.rest("POST", "/v1/decks", {"name": name})
        # Each picture travels with its note.
        for i, (name, data) in pictures.items():
            attach(notes[i], "picture", name, data, "Picture")
        ctx["media"] = [name for name, _ in pictures.values()]
        # The Tsunagi API takes the duplicate options on the note itself.
        answer = await c.rest(
            "POST",
            "/v1/notes",
            [
                tsunagi_note({**{k: v for k, v in n.items() if k != "options"}, **n["options"]})
                for n in notes
            ],
        )
        failures = {f["index"]: f"{f['code']} {f.get('message', '')}" for f in answer["failed"]}
        ctx["outcomes"] = [self.outcome(failures.get(i)) for i in range(len(notes))]

    async def verify(self, c, ctx, trial):
        ids = await c.action("findNotes", query=BENCH_SEARCH)
        ctx["created"] = ids  # the cleanup removes setup's notes too
        added = {}
        for n in await c.action("notesInfo", notes=ids):
            fields = {k: v for k, v in fields_of(n).items() if v}
            if fields.get("Sentence") != "saved before":
                added[fields[TERM_FIELD]] = {"fields": fields, "tags": sorted(n["tags"])}
        stored = {name: await c.action("retrieveMediaFile", filename=name) for name in ctx["media"]}
        return placeholders(
            {
                "outcomes": ctx["outcomes"],
                "added": added,
                "media": {
                    name: hashlib.sha256(base64.b64decode(data)).hexdigest()
                    for name, data in stored.items()
                },
            },
            ctx["media"],
        )

    async def cleanup(self, c, ctx, trial):
        await delete_created(c, ctx)


def clean_html(html):
    """anki-mcp-server's cleanHtml (anki.utils.ts): the card text it hands the assistant."""
    text = re.sub(r"<(style|script)\b[^>]*>[\s\S]*?</\1>", "", html or "", flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(?:div|p)>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]*>", "", text)
    for entity, char in (
        ("&nbsp;", " "),
        ("&lt;", "<"),
        ("&gt;", ">"),
        ("&quot;", '"'),
        ("&#39;", "'"),
        ("&amp;", "&"),
    ):
        text = text.replace(entity, char)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return re.sub(r"\n{2,}", "\n", text).strip()


class FirstPageCards(Workload):
    name = "first_page_cards"
    source = (
        "anki-mcp-server: an assistant asks for new cards (get-cards.tool.ts get_cards, "
        "the default 10): every matching card's ID for the total, then details for the first 10"
    )
    query = "-is:suspended is:new"
    limit = 10

    @staticmethod
    def card(card_id, question, deck, model, due, interval, factor):
        return {
            "cardId": card_id,
            "front": clean_html(question),
            "deckName": deck,
            "modelName": model,
            "due": due or 0,
            "interval": interval or 0,
            "factor": factor or 2500,
        }

    async def ankiconnect(self, c, ctx, trial):
        ids = await c.action("findCards", query=self.query)
        info = await c.action("cardsInfo", cards=ids[: self.limit])
        return {
            "total": len(ids),
            "cards": [
                self.card(
                    i["cardId"],
                    i["question"],
                    i["deckName"],
                    i["modelName"],
                    i["due"],
                    i["interval"],
                    i["factor"],
                )
                for i in info
            ],
        }

    async def tsunagi(self, c, ctx, trial):
        page = (
            await c.rest(
                "GET",
                "/v1/cards",
                search=self.query,
                limit=self.limit,
                select="id,question,deck_name,note_type_name,due,interval,ease_factor",
            )
        )["items"]
        # The tool also reports how many cards matched.
        ids = (await c.rest("GET", "/v1/cards", search=self.query, select="id", shape="scalar"))[
            "items"
        ]
        return {
            "total": len(ids),
            "cards": [
                self.card(
                    r["id"],
                    r["question"],
                    r["deck_name"],
                    r["note_type_name"],
                    r["due"],
                    r["interval"],
                    r["ease_factor"],
                )
                for r in page
            ],
        }


def duplicates(checks):
    """canAddNotesWithErrorDetail's answers, or the Tsunagi API's, as duplicate or not."""
    return [
        r["state"] == "duplicate"
        if "state" in r
        else "cannot create note because it is a duplicate" in (r.get("error") or "")
        for r in checks
    ]


async def media_state(c, ctx):
    """The stored files' contents, by name, for verify."""
    stored = {name: await c.action("retrieveMediaFile", filename=name) for name in ctx["media"]}
    return {
        name: hashlib.sha256(base64.b64decode(data)).hexdigest() for name, data in stored.items()
    }


class EnrichMinedNote(Workload):
    name = "enrich_mined_note"
    source = (
        "Game Sentence Miner / Nagare / SubMiner / Manatan / mokuro-reader: fill in the note just "
        "mined with its sentence audio and a screenshot. Through AnkiConnect, the fewest requests "
        "seen: the newest note, its fields, one update carrying both files (as Manatan and "
        "mokuro-reader send it), then a tag"
    )
    writes = True

    async def setup(self, c, ctx, trial):
        # Mined a moment ago by a dictionary, outside the clock.
        ctx["created"] = [
            await c.action(
                "addNote",
                note={
                    "deckName": DECK,
                    "modelName": MODEL,
                    "tags": [TAG],
                    "fields": {TERM_FIELD: "tsunagibench enrich", "Sentence": "before enrich"},
                    "options": {"allowDuplicate": True},
                },
            )
        ]
        ctx["media"] = []

    async def ankiconnect(self, c, ctx, trial):
        ids = await c.action("findNotes", query=f"added:1 {BENCH_SEARCH}")
        note = (await c.action("notesInfo", notes=[max(ids)]))[0]
        (audio, a), (image, i) = media("audio", trial, 48 * 1024), media("image", trial, 64 * 1024)
        await c.action(
            "updateNoteFields",
            note={
                "id": note["noteId"],
                "fields": {"Sentence": "benchmark sentence"},
                "audio": [
                    {
                        "filename": audio,
                        "data": base64.b64encode(a).decode(),
                        "fields": ["SentenceAudio"],
                    }
                ],
                "picture": [
                    {"filename": image, "data": base64.b64encode(i).decode(), "fields": ["Picture"]}
                ],
            },
        )
        await c.action("addTags", notes=[note["noteId"]], tags=f"{TAG}-enriched")
        ctx["media"] = [audio, image]

    async def tsunagi(self, c, ctx, trial):
        note = (
            await c.rest(
                "GET",
                "/v1/notes",
                search=f"added:1 {BENCH_SEARCH}",
                order="id:desc",
                limit=1,
                select="id,tags,fields",
            )
        )["items"][0]
        (audio, a), (image, i) = media("audio", trial, 48 * 1024), media("image", trial, 64 * 1024)
        patch = {"fields": {"Sentence": "benchmark sentence"}, "add_tags": [f"{TAG}-enriched"]}
        await c.rest(
            "PATCH",
            f"/v1/notes/{note['id']}",
            attach(
                attach(patch, "audio", audio, a, "SentenceAudio"), "picture", image, i, "Picture"
            ),
        )
        ctx["media"] = [audio, image]

    async def verify(self, c, ctx, trial):
        info = (await c.action("notesInfo", notes=ctx["created"]))[0]
        return placeholders(
            {
                "fields": {k: v for k, v in fields_of(info).items() if v},
                "tags": sorted(info["tags"]),
                "media": await media_state(c, ctx),
            },
            ctx["media"],
        )

    async def cleanup(self, c, ctx, trial):
        await delete_created(c, ctx)


class PopupMine(Workload):
    name = "popup_mine"
    source = (
        "Hachidori / Hoshi Reader / Hoshi Reader Android / Hoshi Reader Desktop / JL: a pop-up "
        "dictionary checks a popup's four entries against Anki, mines one with its audio and picture, "
        "and checks again. Through AnkiConnect, the fewest requests seen: each check in one request "
        "(as Hachidori sends it), the files inside the note"
    )
    writes = True
    options = {"allowDuplicate": False, "duplicateScope": "collection"}

    def entries(self, ctx):
        return ctx["existing_terms"][:2] + ["tsunagibench-popup0", "tsunagibench-popup1"]

    def check_notes(self, ctx):
        return [
            {"deckName": DECK, "modelName": MODEL, "fields": {TERM_FIELD: w}, "tags": [TAG]}
            for w in self.entries(ctx)
        ]

    def note(self, ctx):
        return {
            "deckName": DECK,
            "modelName": MODEL,
            "tags": [TAG],
            "fields": {TERM_FIELD: self.entries(ctx)[2], "Sentence": "benchmark sentence"},
        }

    async def ankiconnect(self, c, ctx, trial):
        checks = [{**n, "options": self.options} for n in self.check_notes(ctx)]
        first = duplicates(await c.action("canAddNotesWithErrorDetail", notes=checks))
        (audio, a), (image, i) = media("audio", trial, 24 * 1024), media("image", trial, 64 * 1024)
        note = {
            **self.note(ctx),
            "options": self.options,
            "audio": [
                {
                    "filename": audio,
                    "data": base64.b64encode(a).decode(),
                    "fields": ["ExpressionAudio"],
                }
            ],
            "picture": [
                {"filename": image, "data": base64.b64encode(i).decode(), "fields": ["Picture"]}
            ],
        }
        ctx["created"], ctx["media"] = [await c.action("addNote", note=note)], [audio, image]
        again = duplicates(await c.action("canAddNotesWithErrorDetail", notes=checks))
        ctx["checks"] = [first, again]

    async def tsunagi(self, c, ctx, trial):
        body = [tsunagi_note(n) for n in self.check_notes(ctx)]
        first = duplicates((await c.rest("POST", "/v1/notes:check", body))["results"])
        (audio, a), (image, i) = media("audio", trial, 24 * 1024), media("image", trial, 64 * 1024)
        note = attach(
            attach(
                {**self.note(ctx), "allowDuplicate": False}, "audio", audio, a, "ExpressionAudio"
            ),
            "picture",
            image,
            i,
            "Picture",
        )
        created = await c.rest("POST", "/v1/notes", tsunagi_note(note))
        ctx["created"], ctx["media"] = [item["id"] for item in created["created"]], [audio, image]
        again = duplicates((await c.rest("POST", "/v1/notes:check", body))["results"])
        ctx["checks"] = [first, again]

    async def verify(self, c, ctx, trial):
        info = (await c.action("notesInfo", notes=ctx["created"]))[0]
        return placeholders(
            {
                "checks": ctx["checks"],
                "fields": {k: v for k, v in fields_of(info).items() if v},
                "tags": sorted(info["tags"]),
                "media": await media_state(c, ctx),
            },
            ctx["media"],
        )

    async def cleanup(self, c, ctx, trial):
        await delete_created(c, ctx)


class StatsRefresh(Workload):
    name = "stats_refresh"
    source = (
        "Tabbi: a study widget's refresh: every deck's due counts, today's and each day's review "
        "counts, and the last 30 days of reviews (AnkiSummary.swift), every deck's reviews in one multi"
    )

    async def setup(self, c, ctx, trial):
        # "30 days ago", fixed for the run so trials compare.
        ctx.setdefault("since", int(time.time() * 1000) - 30 * 86_400_000)

    @staticmethod
    def comparable(answer):
        # An empty deck (Default) has no stats in AnkiConnect's answer; it lists the days
        # newest first, the Tsunagi API oldest first.
        decks, today, days, reviews = answer
        return {
            "decks": {name: n for name, n in decks.items() if any(n)},
            "today": today,
            "days": sorted(map(list, days)),
            "reviews": sorted(reviews),
        }

    async def ankiconnect(self, c, ctx, trial):
        names = sorted(await c.action("deckNamesAndIds"))
        stats = await c.action("getDeckStats", decks=names)
        counts = {
            s["name"]: [s["new_count"], s["learn_count"], s["review_count"], s["total_in_deck"]]
            for s in stats.values()
        }
        today = await c.action("getNumCardsReviewedToday")
        days = await c.action("getNumCardsReviewedByDay")
        found = await c.action(
            "multi",
            actions=[
                {
                    "action": "cardReviews",
                    "version": 6,
                    "params": {"deck": name, "startID": ctx["since"]},
                }
                for name in names
            ],
        )
        # cardReviews rows: id, card, usn, ease, ivl, last ivl, factor, time, type.
        rows = [
            [r[1], r[0], r[3], r[4], r[5], r[6], r[7], r[8]]
            for one in found
            for r in (one["result"] if isinstance(one, dict) else one)
        ]
        return Read((counts, today, days, rows), self.comparable)

    async def tsunagi(self, c, ctx, trial):
        decks = (
            await c.rest(
                "GET", "/v1/decks", select="name,new_count,learn_count,review_count,total_in_deck"
            )
        )["items"]
        counts = {
            d["name"]: [d["new_count"], d["learn_count"], d["review_count"], d["total_in_deck"]]
            for d in decks
        }
        today = (await c.rest("GET", "/v1/statistics/today"))["reviews"]
        days = [
            [d["date"], d["reviews"]]
            for d in (await c.rest("GET", "/v1/review-days", select="date,reviews"))["items"]
        ]
        reviews = (
            await c.rest(
                "GET",
                "/v1/reviews",
                search="deck:*",
                where=f"id >= {ctx['since']}",
                select=REVIEW_FIELDS,
            )
        )["items"]
        return Read((counts, today, days, review_rows(reviews)), self.comparable)


class KnownWordsImport(Workload):
    name = "known_words_import"
    source = (
        "Jiten: importing a deck's known words and review history (AnkiConnectImport.vue): each "
        "chunk of up to 2,000 cards' details with only the fields it reads, then their reviews"
    )
    deck = "Kaishi 1.5k"
    FIELDS = [
        "cardId",
        "due",
        "queue",
        "type",
        "interval",
        "factor",
        "reps",
        "lapses",
        "mod",
        "flags",
        "fields",
        "modelName",
        "deckName",
    ]
    scales_with = "cards"

    async def setup(self, c, ctx, trial):
        if "jiten" in ctx:
            return
        # Before the import: the deck's cards, and the word and reading fields picked
        # from a sample (the first two here); then whether cardsInfo takes a field list
        # (an AnkiConnect without it gets chunks of 500 with every field).
        cards = await c.action("findCards", query=f'deck:"{self.deck}"')
        sample = (await c.action("cardsInfo", cards=cards[:20]))[0]["fields"]
        word, reading = sorted(sample, key=lambda name: sample[name]["order"])[:2]
        try:
            await c.action("cardsInfo", cards=[], fields=self.FIELDS)
            filtered = True
        except RuntimeError:
            filtered = False
        ctx["jiten"] = {"cards": cards, "word": word, "reading": reading, "filtered": filtered}

    def card(self, queue, interval, factor, reps, lapses, due, mod, word, reading):
        return {
            "queue": queue,
            "interval": interval,
            "factor": factor,
            "reps": reps,
            "lapses": lapses,
            "due": due,
            "mod": mod,
            "word": word,
            "reading": reading,
        }

    async def ankiconnect(self, c, ctx, trial):
        j = ctx["jiten"]
        size = 2000 if j["filtered"] else 500
        known, reviews = {}, {}
        for start in range(0, len(j["cards"]), size):
            chunk = j["cards"][start : start + size]
            extra = {"fields": self.FIELDS} if j["filtered"] else {}
            for card in await c.action("cardsInfo", cards=chunk, **extra):
                if card["queue"] in (-1, 0):  # suspended and new cards aren't known
                    continue
                fields = card["fields"]
                known[str(card["cardId"])] = self.card(
                    card["queue"],
                    card["interval"],
                    card["factor"],
                    card["reps"],
                    card["lapses"],
                    card["due"],
                    card["mod"],
                    fields.get(j["word"], {}).get("value"),
                    fields.get(j["reading"], {}).get("value"),
                )
            for cid, rows in (await c.action("getReviewsOfCards", cards=chunk)).items():
                reviews[cid] = [[r["id"], r["ease"], r["time"], r["type"]] for r in rows]
        return {"known": known, "reviews": {k: sorted(v) for k, v in reviews.items() if v}}

    async def tsunagi(self, c, ctx, trial):
        j = ctx["jiten"]
        search = f'"deck:{self.deck}"'
        names = json.dumps([j["word"], j["reading"]], ensure_ascii=False)
        cards = (
            await c.rest(
                "GET",
                "/v1/cards",
                search=f"{search} -is:suspended -is:new",
                select=f"id,queue,interval,ease_factor,reps,lapses,due,modified,"
                f"fields[name in {names}].(name,value)",
            )
        )["items"]
        known = {}
        for card in cards:
            fields = fields_of(card)
            known[str(card["id"])] = self.card(
                card["queue"],
                card["interval"],
                card["ease_factor"],
                card["reps"],
                card["lapses"],
                card["due"],
                card["modified"],
                fields.get(j["word"]),
                fields.get(j["reading"]),
            )
        reviews = {}
        for r in (
            await c.rest(
                "GET", "/v1/reviews", search=search, select="card_id,id,rating,duration_ms,type"
            )
        )["items"]:
            reviews.setdefault(str(r["card_id"]), []).append(
                [r["id"], r["rating"], r["duration_ms"], r["type"]]
            )
        return {"known": known, "reviews": {k: sorted(v) for k, v in reviews.items()}}


class BulkAddNotes(Workload):
    name = "bulk_add_notes"
    source = (
        "Anki Miner: adding an episode's 150 mined words at once, each with its sentence audio and "
        "a screenshot written to disk and sent by path (anki_service.py create_cards_batch): the note "
        "type's fields, then for each batch of 100 a duplicate check and the notes"
    )
    writes = True
    WORDS = 150

    async def setup(self, c, ctx, trial):
        # The files on disk, as the tool writes them before adding; Anki reads them by path.
        folder = Path(tempfile.mkdtemp(prefix="tsunagi-bench-"))
        ctx["folder"], ctx["files"] = folder, []
        audio, image = media("audio", trial, 16 * 1024)[1], media("image", trial, 24 * 1024)[1]
        for i in range(self.WORDS):
            for data, extension in ((audio, "mp3"), (image, "jpg")):
                name = f"{PREFIX}{RUN}_{trial}_episode{i}.{extension}"
                (folder / name).write_bytes(data)
                ctx["files"].append(name)
        ctx["media"] = []

    def notes(self, ctx):
        out = []
        for i in range(self.WORDS):
            audio, image = ctx["files"][2 * i : 2 * i + 2]
            out.append(
                {
                    "deckName": DECK,
                    "modelName": MODEL,
                    "tags": [TAG],
                    "fields": {
                        TERM_FIELD: f"tsunagibench-episode{i}",
                        "Sentence": f"episode line {i}",
                        "MainDefinition": f"meaning {i}",
                        "Picture": "",
                        "SentenceAudio": "",
                    },
                    "audio": [
                        {
                            "filename": audio,
                            "path": str(ctx["folder"] / audio),
                            "fields": ["SentenceAudio"],
                        }
                    ],
                    "picture": [
                        {
                            "filename": image,
                            "path": str(ctx["folder"] / image),
                            "fields": ["Picture"],
                        }
                    ],
                }
            )
        return out

    async def ankiconnect(self, c, ctx, trial):
        first = (await c.action("modelFieldNames", modelName=MODEL))[0]
        created = []
        notes = self.notes(ctx)
        for start in range(0, self.WORDS, 100):
            batch = notes[start : start + 100]
            checks = await c.action(
                "canAddNotesWithErrorDetail",
                notes=[
                    {
                        "deckName": n["deckName"],
                        "modelName": n["modelName"],
                        "tags": n["tags"],
                        "fields": {first: n["fields"][first]},
                        "options": {"allowDuplicate": False},
                    }
                    for n in batch
                ],
            )
            batch = [
                n for n, duplicate in zip(batch, duplicates(checks), strict=True) if not duplicate
            ]
            if batch:
                created += [nid for nid in await c.action("addNotes", notes=batch) if nid]
        ctx["created"], ctx["media"] = created, list(ctx["files"])

    async def tsunagi(self, c, ctx, trial):
        await c.rest("GET", "/v1/note-types", where=f'name=="{MODEL}"', select="fields[].name")
        # The add checks for duplicates itself: a duplicate comes back failed.
        result = await c.rest(
            "POST",
            "/v1/notes",
            [tsunagi_note({**n, "allowDuplicate": False}) for n in self.notes(ctx)],
        )
        ctx["created"], ctx["media"] = (
            [item["id"] for item in result["created"]],
            list(ctx["files"]),
        )

    async def verify(self, c, ctx, trial):
        notes = []
        for start in range(0, len(ctx["created"]), 100):
            notes += await c.action("notesInfo", notes=ctx["created"][start : start + 100])
        stored = await c.action("getMediaFilesNames", pattern=f"{PREFIX}{RUN}_{trial}_*")
        sample = {
            name: await c.action("retrieveMediaFile", filename=name) for name in ctx["files"][:2]
        }
        return placeholders(
            {
                "notes": sorted(
                    ([fields_of(n), sorted(n["tags"])] for n in notes),
                    key=lambda note: note[0][TERM_FIELD],
                ),
                "stored": sorted(stored) == sorted(ctx["files"]),
                "sample": {
                    k: hashlib.sha256(base64.b64decode(v)).hexdigest() for k, v in sample.items()
                },
            },
            ctx["files"],
        )

    async def cleanup(self, c, ctx, trial):
        if ctx.get("created"):
            await c.action("deleteNotes", notes=ctx["created"])
        if ctx.get("media"):
            await c.action(
                "multi",
                actions=[
                    {"action": "deleteMediaFile", "version": 6, "params": {"filename": n}}
                    for n in ctx["media"]
                ],
            )
        shutil.rmtree(ctx["folder"], ignore_errors=True)
        ctx["created"], ctx["media"] = [], []


WORKLOADS = [
    LookupDuplicates(),
    LookupDuplicatesAllModels(),
    MineWithMedia(),
    UpdateLastMined(),
    KnownWordsSnapshot(),
    MinedWordsCache(),
    ChangePoll(),
    NoteTypeFields(),
    ReviewHistory(),
    ReviewHistoryAll(),
    MineSession(),
    ClientSettings(),
    SyncNotesBatch(),
    FirstPageCards(),
    EnrichMinedNote(),
    PopupMine(),
    StatsRefresh(),
    KnownWordsImport(),
    BulkAddNotes(),
]


async def delete_created(c, ctx):
    if ctx.get("created"):
        await c.action("deleteNotes", notes=ctx["created"])
    for name in ctx.get("media", []):
        await c.action("deleteMediaFile", filename=name)
    ctx["created"], ctx["media"] = [], []


async def leftovers(c):
    return {
        "deck_notes": len(await c.action("findNotes", query=BENCH_SEARCH)),
        "tagged_notes": len(await c.action("findNotes", query=f"tag:{TAG}*")),
        "media": await c.action("getMediaFilesNames", pattern=f"{PREFIX}*"),
    }


async def collection(c):
    """How big the collection is, reported with the results; read before the
    benchmark deck exists, through requests every implementation answers."""
    return {
        "notes": len(await c.action("findNotes", query="")),
        "cards": len(await c.action("findCards", query="")),
        "reviews": sum(count for _day, count in await c.action("getNumCardsReviewedByDay")),
        "note_types": len(await c.action("modelNames")),
        "decks": len(await c.action("deckNames")),
        "media_files": len(await c.action("getMediaFilesNames", pattern="*")),
    }


async def run(args, report):
    endpoint = Endpoint.parse(args.url)
    # AnkiConnect refuses any key but its own, including a key it doesn't have,
    # so upstream runs send AnkiConnect's key, if one is set, never Tsunagi's.
    key_env = "ANKICONNECT_API_KEY" if args.implementation == "upstream" else args.api_key_env
    c = Client(endpoint, os.environ.get(key_env), getattr(args, "timeout", TIMEOUT))
    if await c.action("getActiveProfile") != args.profile:
        raise RuntimeError(f"Expected testing profile {args.profile!r}")
    before = await leftovers(c)
    if any(before.values()):
        raise RuntimeError(
            f"Benchmark deck, tag or media already present; clean up first: {before}"
        )
    report["collection"] = await collection(c)
    report["baseline_notes"] = report["collection"]["notes"]
    if MODEL not in await c.action("modelNames"):
        raise RuntimeError(f"The testing profile needs the {MODEL!r} note type")
    # Ten real terms for the duplicate lookup: the lowest note IDs with plain text.
    ids = sorted(await c.action("findNotes", query=f'"note:{MODEL}"'))
    terms = []
    for note in await c.action("notesInfo", notes=ids[:200]):
        term = fields_of(note).get(TERM_FIELD, "")
        if term and all(ch not in term for ch in '"\\:*_()<> ') and term not in terms:
            terms.append(term)
        if len(terms) == 10:
            break
    if len(terms) < 10:
        raise RuntimeError(
            f"Found {len(terms)} of 10 plain {TERM_FIELD} values among the first 200 "
            f"{MODEL!r} notes; the duplicate workloads need saved words"
        )
    ctx = {"existing_terms": terms}
    report["existing_terms"] = terms
    await c.action("createDeck", deck=DECK)
    selected = [w for w in WORKLOADS if not args.workloads or w.name in args.workloads]
    impl = "tsunagi" if args.implementation == "native" else "ankiconnect"
    try:
        for workload in selected:
            entry = {"workload": workload.name, "source": workload.source, "trials": []}
            report["workloads"].append(entry)
            for trial in range(args.repeats + 1):  # trial 0 is the first-use run
                await workload.setup(c, ctx, trial)
                c.requests = c.response_bytes = 0
                c.log = []
                started = c.started = time.perf_counter()
                result = await getattr(workload, impl)(c, ctx, trial)
                elapsed = (time.perf_counter() - started) * 1000
                c.started = None
                if isinstance(result, Read):
                    result = result.comparable(result.answer)
                requests, size = c.requests, c.response_bytes
                if workload.writes:
                    result = await workload.verify(c, ctx, trial)
                    await workload.cleanup(c, ctx, trial)
                parts = (
                    {key: digest(value) for key, value in result.items()}
                    if isinstance(result, dict) and len(result) <= 5
                    else None
                )
                entry["trials"].append(
                    {
                        "trial": trial,
                        "elapsed_ms": elapsed,
                        "requests": requests,
                        "response_bytes": size,
                        "request_log": c.log,
                        "result_sha256": digest(result),
                        **({"part_sha256": parts} if parts else {}),
                    }
                )
                if trial == 0:
                    entry["result_sample"] = result if len(json.dumps(result)) < 4000 else None
            timed = [t["elapsed_ms"] for t in entry["trials"][1:]]
            entry["median_ms"] = statistics.median(timed)
            entry["min_ms"], entry["max_ms"] = min(timed), max(timed)
            entry["consistent_result"] = len({t["result_sha256"] for t in entry["trials"]}) == 1
            save(args.output, report)
            print(
                f"{workload.name}: median {entry['median_ms']:.1f} ms, "
                f"{entry['trials'][1]['requests']} requests, "
                f"{entry['trials'][1]['response_bytes']:,} bytes, "
                f"result {entry['trials'][1]['result_sha256'][:12]}"
                + "".join(
                    f", {k} {v[:8]}" for k, v in entry["trials"][1].get("part_sha256", {}).items()
                )
                + ("" if entry["consistent_result"] else " (VARIED)"),
                flush=True,
            )
    finally:
        await delete_created(c, ctx)
        await c.action("deleteDecks", decks=[DECK], cardsToo=True)
        after = await leftovers(c)
        report["leftovers"] = after
        report["final_notes"] = len(await c.action("findNotes", query=""))
        if any(after.values()) or report["final_notes"] != report["baseline_notes"]:
            raise RuntimeError(
                f"Cleanup incomplete: {after}, notes {report['final_notes']} "
                f"vs baseline {report['baseline_notes']}"
            )
    report["completed"] = True


# What changes no timing: workload attributes that only describe it, and the
# functions that write the report.
DESCRIPTIONS = {"source", "tsunagi_from"}
REPORTING = {"main", "save", "side_sha256"}


def side_sha256(source: str) -> dict:
    """A hash of the runner per side: AnkiConnect (upstream and the Shim) and the
    Tsunagi API. A side's hash leaves out the other side's workload methods and
    what changes no timing (comments, docstring, imports, DESCRIPTIONS,
    REPORTING), so rewriting how the Tsunagi API does a goal doesn't make
    AnkiConnect's results stale (tools/extract_benchmarks.py --reuse)."""
    out = {}
    for side, other in (("ankiconnect", "tsunagi"), ("tsunagi", "ankiconnect")):
        tree = ast.parse(source)
        tree.body = [
            n
            for n in tree.body[1:]
            if not isinstance(n, (ast.Import, ast.ImportFrom))
            and not (isinstance(n, ast.FunctionDef) and n.name in REPORTING)
            and not (
                isinstance(n, ast.Assign)
                and getattr(n.targets[0], "id", None) in ("DESCRIPTIONS", "REPORTING")
            )
        ]
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                node.body = [
                    n
                    for n in node.body
                    if not (isinstance(n, ast.AsyncFunctionDef) and n.name == other)
                    and not (
                        isinstance(n, ast.Assign)
                        and len(n.targets) == 1
                        and getattr(n.targets[0], "id", None) in DESCRIPTIONS
                    )
                ] or [ast.Pass()]
        out[side] = hashlib.sha256(ast.unparse(tree).encode()).hexdigest()
    return out


def save(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument(
        "--profile", required=True, help="Exact testing profile name; checked first"
    )
    parser.add_argument("--implementation", required=True, choices=("upstream", "shim", "native"))
    parser.add_argument("--workloads", nargs="*", choices=[w.name for w in WORKLOADS])
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument(
        "--timeout", type=float, default=TIMEOUT, help="seconds to wait for each answer"
    )
    parser.add_argument(
        "--api-key-env",
        default="TSUNAGI_BENCH_API_KEY",
        help="Tsunagi key variable; upstream runs use ANKICONNECT_API_KEY, if set",
    )
    parser.add_argument("--server-label", default="")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("Use at least one repeat")
    if args.output.exists():
        parser.error("Output already exists; choose a new path")
    report = {
        "schema": 1,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "mode": "live_anki_workloads",
        "python": sys.version,
        "platform": platform.platform(),
        "config": {
            k: str(v) if isinstance(v, Path) else v
            for k, v in vars(args).items()
            if k != "api_key_env"
        },
        "source_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (Path(__file__), Path(__file__).with_name("connection_bench.py"))
        },
        "side_sha256": side_sha256(Path(__file__).read_text(encoding="utf-8")),
        # Workloads whose Tsunagi API side follows a tool's own Tsunagi code.
        **(
            {"tsunagi_from": {w.name: w.tsunagi_from for w in WORKLOADS if w.tsunagi_from}}
            if args.implementation == "native"
            else {}
        ),
        "limits": [
            "One new connection per request, sequential, no pooling.",
            "Setup, verification and cleanup are not timed.",
            "Write workloads add and delete notes and media in a dedicated deck.",
        ],
        "workloads": [],
        "completed": False,
    }
    try:
        asyncio.run(run(args, report))
    except (Exception, KeyboardInterrupt) as exc:
        report["failure"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        report["finished_at"] = datetime.now(timezone.utc).isoformat()
        save(args.output, report)


if __name__ == "__main__":
    main()
