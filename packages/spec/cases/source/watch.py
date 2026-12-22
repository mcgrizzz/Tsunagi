"""Watching a query, as scripted scenarios. Built into ../watch.json by build.py."""


def events(resources, select=()):
    q = {"resources": ",".join(sorted(resources)), "types": "change,sync"}
    if select:
        q["select"] = list(select)
    return {"method": "GET", "path": "/v1/events", "query": q}


# The columns a plain watch asks the stream to send with its messages (behavior.md, Rows with the message).
NOTES = ["notes:first_field,id"]


def ready(resources):
    return {
        "send": [
            {
                "event": "ready",
                "data": {
                    "type": "ready",
                    "session_id": "s",
                    "profile": "User 1",
                    "after_seq": 0,
                    "ts": 1,
                    "resources": sorted(resources),
                    "heartbeat_ms": 15000,
                },
            }
        ]
    }


def page(items, cursor=None):
    return {"status": 200, "body": {"items": items, "next_cursor": cursor, "stats": {}}}


def msg(type_, ids=None, by=None, app=None, **extra):
    data = {
        "type": type_,
        "seq": 1,
        "session_id": "s",
        "ts": 1,
        **({"ids": ids} if ids is not None else {}),
        **({"by": by} if by else {}),
        **({"app": app} if app else {}),
        **extra,
    }
    return {"event": type_, "data": data}


def send(*messages):
    return {"send": list(messages)}


ALL = ["cards", "decks", "note_types", "notes", "tags"]


# A notes watch on a search, selecting firstField: the id is added to the select.
def nread(where=(), search="deck:Mining", cursor=None):
    q = {"select": "first_field,id", "shape": "object", "limit": "2000"}
    if where:
        q["where"] = list(where)
    if search:
        q["search"] = search
    if cursor:
        q["cursor"] = cursor
    return {"method": "GET", "path": "/v1/notes", "query": q, "keyed": False}


def row(i, text):
    return {"first_field": text, "id": i}


def crow(i, text):
    return {"firstField": text, "id": i}


first = {"initial": True, "by": None, "app": None}
unk = {"initial": False, "by": None, "app": None}
ui = {"initial": False, "by": "ui", "app": None}
api = {"initial": False, "by": "api", "app": "Yomitan"}
mining = {
    "query": "notes",
    "steps": [["search", "deck:Mining"], ["select", "firstField"]],
    "method": "watch",
}


def start(rows=((1, "apple"), (2, "banana"))):
    return [
        {"call": mining, "as": "w", "listener": "h"},
        {"expect": events(ALL, NOTES), "stream": True},
        ready(ALL),
        {"expect": nread(), "response": page([row(i, t) for i, t in rows])},
        {"settle": "w", "ok": True},
        {"heard": "h", "calls": [["added", [crow(i, t) for i, t in rows], first]]},
    ]


# A narrowed watch (6.142): only the Word field's text, kept current like any selection.
narrowed = {
    "query": "notes",
    "method": "watch",
    "steps": [
        ["search", "deck:Mining"],
        ["select", "fields"],
        [
            "narrow",
            "fields",
            {"$steps": [["where", "name", "eq", "Word"], ["select", "name", "text"]]},
        ],
    ],
}


def wread(search="deck:Mining"):
    return {
        "method": "GET",
        "path": "/v1/notes",
        "keyed": False,
        "query": {
            "select": 'fields[name in ["Word"]].(name,text),id',
            "shape": "object",
            "limit": "2000",
            "search": search,
        },
    }


def wrow(i, text):
    return {"fields": [{"name": "Word", "text": text}], "id": i}


def invalid_watch(name, *steps):
    return {
        "name": name,
        "script": start()
        + list(steps)
        + [
            {"heard": "h", "calls": [["error", "protocol"]]},
            {"settle": "w", "done": True, "result": None},
        ],
    }


def scalar(search, items, cursor=None, next_cursor=None):
    query = {"select": "id", "shape": "scalar", "limit": "2000", "search": search}
    if cursor:
        query["cursor"] = cursor
    return {
        "expect": {"method": "GET", "path": "/v1/notes", "query": query},
        "response": page(items, next_cursor),
    }


cases = [
    invalid_watch(
        "an update with a mismatched event type cannot report a deletion",
        send({**msg("notes.deleted", [1]), "event": "notes.updated"}),
    ),
    invalid_watch(
        "an unknown sync phase cannot release a pending deletion",
        send(msg("sync", phase="started"), msg("notes.deleted", [1]), msg("sync", phase="typo")),
    ),
    invalid_watch(
        "a malformed ready after startup ends the watch",
        send({"event": "ready", "data": {"type": "ready"}}),
    ),
    invalid_watch(
        "a malformed gap cannot trigger a fresh load",
        send(msg("gap")),
    ),
    invalid_watch(
        "a malformed access change ends the shared stream",
        send({"event": "access.changed", "data": {"type": "access.changed"}}),
    ),
    invalid_watch(
        "a carried row must be an object",
        send(msg("notes.updated", [1], notes=[None])),
    ),
    invalid_watch(
        "a carried row with the wrong key type cannot trigger a fallback request",
        send(msg("notes.updated", [1], notes=[row("1", "apple")])),
    ),
    invalid_watch(
        "a string key in a matching page cannot remove a numeric key",
        send(msg("notes.updated", [1], notes=[row(1, "apple")])),
        scalar("(deck:Mining) nid:1", ["1"]),
    ),
    invalid_watch(
        "related card lookups check keys before building a search",
        send(msg("cards.updated", [11])),
        scalar("cid:11", ["1 or nid:2"]),
    ),
    invalid_watch(
        "a repeated cursor ends a scalar watch lookup",
        send(msg("cards.updated", [11])),
        scalar("cid:11", [1], next_cursor="again"),
        scalar("cid:11", [2], cursor="again", next_cursor="again"),
    ),
    {
        "name": "an unfamiliar event and extra fields do not interrupt a watch",
        "script": start()
        + [
            send(msg("addons.example.changed", payload={}), msg("notes.deleted", [1], extra=True)),
            {"heard": "h", "calls": [["removed", [1], unk]]},
        ],
    },
    {
        "name": "the first load waits for the connection, reads the query, and comes as added with initial",
        "script": start(),
    },
    {
        "name": "a narrowed query is watched with its narrowed select; a change to the kept part is updated",
        "script": [
            {"call": narrowed, "as": "w", "listener": "h"},
            {"expect": events(ALL), "stream": True},
            ready(ALL),
            {"expect": wread(), "response": page([wrow(1, "犬")])},
            {"settle": "w", "ok": True},
            {"heard": "h", "calls": [["added", [wrow(1, "犬")], first]]},
            send(msg("notes.updated", [1], "ui")),
            {"expect": wread("(deck:Mining) nid:1"), "response": page([wrow(1, "猫")])},
            {"heard": "h", "calls": [["updated", [wrow(1, "猫")], ui]]},
        ],
    },
    {
        "name": "the first load reads every page, 2,000 rows each, and delivers them together",
        "script": [
            {"call": mining, "as": "w", "listener": "h"},
            {"expect": events(ALL, NOTES), "stream": True},
            ready(ALL),
            {"expect": nread(), "response": page([row(1, "apple")], "c1")},
            {"expect": nread(cursor="c1"), "response": page([row(2, "banana")])},
            {"settle": "w", "ok": True},
            {"heard": "h", "calls": [["added", [crow(1, "apple"), crow(2, "banana")], first]]},
        ],
    },
    {
        "name": "created ids are checked against the query: matching rows come as added, with who made them",
        "script": start()
        + [
            send(msg("notes.created", [3, 4], "api", "Yomitan")),
            {"expect": nread(search="(deck:Mining) nid:3,4"), "response": page([row(3, "carrot")])},
            {"heard": "h", "calls": [["added", [crow(3, "carrot")], api]]},
        ],
    },
    {
        "name": "updated ids: a changed row is updated, an unchanged one is nothing, one that no longer matches is removed",
        "script": start()
        + [
            send(msg("notes.updated", [1, 2], "ui")),
            {"expect": nread(search="(deck:Mining) nid:1,2"), "response": page([row(2, "banana")])},
            {"heard": "h", "calls": [["removed", [1], ui]]},
            send(msg("notes.updated", [2], "ui")),
            {"expect": nread(search="(deck:Mining) nid:2"), "response": page([row(2, "Banana")])},
            {"heard": "h", "calls": [["updated", [crow(2, "Banana")], ui]]},
        ],
    },
    {
        "name": "an update that makes a row match comes as added",
        "script": start()
        + [
            send(msg("notes.updated", [9], "ui")),
            {"expect": nread(search="(deck:Mining) nid:9"), "response": page([row(9, "date")])},
            {"heard": "h", "calls": [["added", [crow(9, "date")], ui]]},
        ],
    },
    {
        "name": "deleted ids come as removed without a request, only for rows seen",
        "script": start()
        + [
            send(msg("notes.deleted", [2, 7], "api", "Yomitan")),
            {"quiet": True},
            {"heard": "h", "calls": [["removed", [2], api]]},
        ],
    },
    {
        "name": "stale: everything is read again and only the differences are delivered",
        "script": start()
        + [
            send(msg("notes.stale", reason="details_unavailable")),
            {"expect": nread(), "response": page([row(1, "Apple"), row(3, "carrot")])},
            {
                "heard": "h",
                "calls": [
                    ["removed", [2], unk],
                    ["updated", [crow(1, "Apple")], unk],
                    ["added", [crow(3, "carrot")], unk],
                ],
            },
        ],
    },
    {
        "name": "a related resource's stale reads everything again (a deck rename changes deck: matches)",
        "script": start()
        + [
            send(msg("decks.stale", reason="details_unavailable")),
            {"expect": nread(), "response": page([row(1, "apple")])},
            {"heard": "h", "calls": [["removed", [2], unk]]},
        ],
    },
    {
        "name": "a gap reads everything again",
        "script": start()
        + [
            send(
                {
                    "event": "gap",
                    "data": {
                        "type": "gap",
                        "after_seq": 0,
                        "session_id": "s",
                        "ts": 1,
                        "reason": "lagged",
                        "discarded": 4,
                    },
                }
            ),
            {"expect": nread(), "response": page([row(1, "apple"), row(2, "banana")])},
            {"heard": "h", "calls": []},
        ],
    },
    {
        "name": "Anki's day changing reads everything again (is:due matches other cards, none was written)",
        "script": start()
        + [
            send(msg("day.changed")),
            {
                "expect": nread(),
                "response": page([row(1, "apple"), row(2, "banana"), row(3, "carrot")]),
            },
            {"heard": "h", "calls": [["added", [crow(3, "carrot")], unk]]},
        ],
    },
    {
        "name": "after a drop, the new ready reads everything again; status says reconnecting, then live",
        "script": start()
        + [
            {"end": True},
            {"heard": "h", "calls": [["status", "reconnecting"]]},
            {"wait": 1000},
            {"expect": events(ALL, NOTES), "stream": True},
            ready(ALL),
            {"expect": nread(), "response": page([row(1, "apple")])},
            {"heard": "h", "calls": [["removed", [2], unk], ["status", "live"]]},
        ],
    },
    {
        "name": "a ready naming another profile ends the watch: profile changed",
        "script": start()
        + [
            {"end": True},
            {"heard": "h", "calls": [["status", "reconnecting"]]},
            {"wait": 1000},
            {"expect": events(ALL, NOTES), "stream": True},
            {
                "send": [
                    {
                        "event": "ready",
                        "data": {
                            **ready(ALL)["send"][0]["data"],
                            "session_id": "s2",
                            "profile": "User 2",
                        },
                    }
                ]
            },
            {"quiet": True},
            {"heard": "h", "calls": [["error", "profileChanged"]]},
        ],
    },
    {
        "name": "a read that fails after the first load: reconnecting, then live once a read again succeeds",
        "script": start()
        + [
            send(msg("notes.stale", reason="details_unavailable")),
            {
                "expect": nread(),
                "response": {"status": 503, "body": {"detail": "busy", "reason": "busy"}},
            },
            {"heard": "h", "calls": [["status", "reconnecting"]]},
            {"wait": 1000},
            {"expect": nread(), "response": page([row(1, "apple"), row(2, "banana")])},
            {"heard": "h", "calls": [["status", "live"]]},
        ],
    },
    {
        "name": "during a sync, changes are held; when it finishes they are handled together",
        "script": start()
        + [
            send(msg("sync", phase="started")),
            send(msg("notes.updated", [1], "ui")),
            {"quiet": True},
            send(msg("notes.updated", [2], "ui")),
            {"quiet": True},
            send(msg("sync", phase="finished")),
            {
                "expect": nread(search="(deck:Mining) nid:1,2"),
                "response": page([row(1, "Apple"), row(2, "banana")]),
            },
            {"heard": "h", "calls": [["updated", [crow(1, "Apple")], ui]]},
        ],
    },
    {
        "name": "more than 10,000 keys gathered become one read again",
        "script": start()
        + [
            send(msg("notes.updated", list(range(1, 10_002)), "ui")),
            {"expect": nread(), "response": page([row(1, "apple"), row(2, "banana")])},
            {"quiet": True},
        ],
    },
    {
        "name": "card ids on a notes watch: their notes are found, then checked",
        "script": start()
        + [
            send(msg("cards.updated", [11, 12], "ui")),
            scalar("cid:11,12", [1]),
            {"expect": nread(search="(deck:Mining) nid:1"), "response": page([])},
            {"heard": "h", "calls": [["removed", [1], ui]]},
        ],
    },
    {
        "name": "messages that arrive during a read are held and checked after it",
        "script": [
            {"call": mining, "as": "w", "listener": "h"},
            {"expect": events(ALL, NOTES), "stream": True},
            ready(ALL),
            send(msg("notes.created", [3], "ui")),
            {"expect": nread(), "response": page([row(1, "apple")])},
            {"settle": "w", "ok": True},
            {"expect": nread(search="(deck:Mining) nid:3"), "response": page([row(3, "carrot")])},
            {
                "heard": "h",
                "calls": [["added", [crow(1, "apple")], first], ["added", [crow(3, "carrot")], ui]],
            },
        ],
    },
    {
        "name": "messages that arrive during a check become one check; a delete wins over an update",
        "script": start()
        + [
            send(msg("notes.updated", [1], "ui")),
            send(
                msg("notes.updated", [5], "ui"),
                msg("notes.updated", [2], "ui"),
                msg("notes.deleted", [2], "ui"),
            ),
            {"expect": nread(search="(deck:Mining) nid:1"), "response": page([row(1, "apple")])},
            {"expect": nread(search="(deck:Mining) nid:5"), "response": page([row(5, "egg")])},
            {"heard": "h", "calls": [["removed", [2], ui], ["added", [crow(5, "egg")], ui]]},
        ],
    },
    {
        "name": "a failed check is retried by reading everything again after 1 s",
        "script": start()
        + [
            send(msg("notes.created", [3], "ui")),
            {
                "expect": nread(search="(deck:Mining) nid:3"),
                "response": {"status": 503, "body": {"detail": "busy"}},
            },
            {"wait": 999},
            {"quiet": True},
            {"wait": 1},
            {
                "expect": nread(),
                "response": page([row(1, "apple"), row(2, "banana"), row(3, "carrot")]),
            },
            {
                "heard": "h",
                "calls": [
                    ["status", "reconnecting"],
                    ["added", [crow(3, "carrot")], unk],
                    ["status", "live"],
                ],
            },
        ],
    },
    {
        "name": "a 403 ends the watch: the error handler hears it",
        "script": start()
        + [
            send(msg("notes.created", [3], "ui")),
            {
                "expect": nread(search="(deck:Mining) nid:3"),
                "response": {"status": 403, "body": {"detail": "no"}},
            },
            {"heard": "h", "calls": [["error", "permission"]]},
            {"settle": "w", "done": True, "result": None},
        ],
    },
    {
        "name": "the first load failing fails the watch",
        "script": [
            {"call": mining, "as": "w", "listener": "h"},
            {"expect": events(ALL, NOTES), "stream": True},
            ready(ALL),
            {"expect": nread(), "response": {"status": 503, "body": {"detail": "busy"}}},
            {"settle": "w", "error": {"kind": "http", "status": 503}},
        ],
    },
    {
        "name": "a connection that can't be made at first fails the watch instead of waiting",
        "script": [
            {"call": mining, "as": "w", "listener": "h"},
            {
                "expect": events(ALL, NOTES),
                "response": {"status": 503, "body": {"detail": "No active event session"}},
            },
            {"settle": "w", "error": {"kind": "http", "status": 503}},
            {"wait": 60000},
            {"quiet": True},
        ],
    },
    {
        "name": "a stream that won't carry the watch's resource fails it with a permission error",
        "script": [
            {"call": mining, "as": "w", "listener": "h"},
            {"expect": events(ALL, NOTES), "stream": True},
            ready(["decks"]),
            {"settle": "w", "error": {"kind": "permission"}},
        ],
    },
    {
        "name": "without a search, a notes watch listens to notes alone",
        "script": [
            {
                "call": {"query": "notes", "steps": [["select", "firstField"]], "method": "watch"},
                "as": "w",
                "listener": "h",
            },
            {"expect": events(["notes"], NOTES), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "w", "ok": True},
        ],
    },
    {
        "name": "a cards watch selecting fields also listens to notes and note types (the fields' x-from); note ids find their cards",
        "script": [
            {
                "call": {"query": "cards", "steps": [["select", "fields"]], "method": "watch"},
                "as": "w",
                "listener": "h",
            },
            {
                "expect": events(["cards", "note_types", "notes"], ["cards:fields,id"]),
                "stream": True,
            },
            ready(["cards", "note_types", "notes"]),
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/cards",
                    "query": {"select": "fields,id", "shape": "object", "limit": "2000"},
                },
                "response": page(
                    [{"fields": [{"name": "Front", "value": "a", "index": 0}], "id": 11}]
                ),
            },
            {"settle": "w", "ok": True},
            {
                "heard": "h",
                "calls": [
                    [
                        "added",
                        [{"fields": [{"name": "Front", "value": "a", "index": 0}], "id": 11}],
                        first,
                    ]
                ],
            },
            send(msg("notes.updated", [1], "ui")),
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/cards",
                    "query": {
                        "select": "id",
                        "shape": "scalar",
                        "where": ["note_id in[1]"],
                        "limit": "2000",
                    },
                },
                "response": page([11]),
            },
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/cards",
                    "query": {
                        "select": "fields,id",
                        "shape": "object",
                        "where": ["id in[11]"],
                        "limit": "2000",
                    },
                },
                "response": page(
                    [{"fields": [{"name": "Front", "value": "A", "index": 0}], "id": 11}]
                ),
            },
            {
                "heard": "h",
                "calls": [
                    [
                        "updated",
                        [{"fields": [{"name": "Front", "value": "A", "index": 0}], "id": 11}],
                        ui,
                    ]
                ],
            },
        ],
    },
    {
        "name": "a decks watch checks the decks named in decks.counts",
        "script": [
            {
                "call": {
                    "query": "decks",
                    "steps": [["select", "name", "reviewCount"]],
                    "method": "watch",
                },
                "as": "w",
                "listener": "h",
            },
            {"expect": events(["decks"]), "stream": True},
            ready(["decks"]),
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/decks",
                    "query": {"select": "name,review_count,id", "shape": "object", "limit": "2000"},
                },
                "response": page([{"name": "Default", "review_count": 4, "id": 1}]),
            },
            {"settle": "w", "ok": True},
            send(
                msg(
                    "decks.counts",
                    decks=[
                        {
                            "deck_id": 1,
                            "new_count": 0,
                            "learn_count": 0,
                            "review_count": 3,
                            "total_in_deck": 9,
                        }
                    ],
                )
            ),
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/decks",
                    "query": {
                        "select": "name,review_count,id",
                        "shape": "object",
                        "where": ["id in[1]"],
                        "limit": "2000",
                    },
                },
                "response": page([{"name": "Default", "review_count": 3, "id": 1}]),
            },
            {
                "heard": "h",
                "calls": [
                    ["added", [{"name": "Default", "reviewCount": 4, "id": 1}], first],
                    ["updated", [{"name": "Default", "reviewCount": 3, "id": 1}], unk],
                ],
            },
        ],
    },
    {
        "name": "a tags watch is keyed by name and kept by reading again",
        "script": [
            {"call": {"query": "tags", "steps": [], "method": "watch"}, "as": "w", "listener": "h"},
            {"expect": events(["tags"]), "stream": True},
            ready(["tags"]),
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/tags",
                    "query": {"shape": "object", "limit": "2000"},
                },
                "response": page([{"name": "verb"}, {"name": "noun"}]),
            },
            {"settle": "w", "ok": True},
            send(msg("tags.stale", reason="details_unavailable")),
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/tags",
                    "query": {"shape": "object", "limit": "2000"},
                },
                "response": page([{"name": "verb"}, {"name": "adj"}]),
            },
            {
                "heard": "h",
                "calls": [
                    ["added", [{"name": "verb"}, {"name": "noun"}], first],
                    ["removed", ["noun"], unk],
                    ["added", [{"name": "adj"}], unk],
                ],
            },
        ],
    },
    {
        "name": "a second watch needing more reconnects the shared connection; both read again",
        "script": [
            {
                "call": {"query": "notes", "steps": [["select", "firstField"]], "method": "watch"},
                "as": "a",
                "listener": "ha",
            },
            {"expect": events(["notes"], NOTES), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "a", "ok": True},
            {
                "call": {"query": "cards", "steps": [["select", "due"]], "method": "watch"},
                "as": "b",
                "listener": "hb",
            },
            {"expect": events(["cards", "notes"], ["cards:due,id", *NOTES]), "stream": True},
            ready(["cards", "notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/cards",
                    "query": {"select": "due,id", "shape": "object", "limit": "2000"},
                },
                "response": page([{"due": 3, "id": 11}]),
            },
            {"settle": "b", "ok": True},
            {"heard": "ha", "calls": [["added", [crow(1, "apple")], first]]},
            {"heard": "hb", "calls": [["added", [{"due": 3, "id": 11}], first]]},
        ],
    },
    {
        "name": "a second watch the connection already carries starts at once",
        "script": [
            {
                "call": {"query": "notes", "steps": [["select", "firstField"]], "method": "watch"},
                "as": "a",
                "listener": "ha",
            },
            {"expect": events(["notes"], NOTES), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "a", "ok": True},
            {
                "call": {
                    "query": "notes",
                    "steps": [["select", "firstField"], ["where", "firstField", "startsWith", "a"]],
                    "method": "watch",
                },
                "as": "b",
                "listener": "hb",
            },
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/notes",
                    "query": {
                        "select": "first_field,id",
                        "shape": "object",
                        "where": ['first_field^="a"'],
                        "limit": "2000",
                    },
                },
                "response": page([row(1, "apple")]),
            },
            {"settle": "b", "ok": True},
        ],
    },
    {
        "name": "on a shared connection, a watch ignores messages about resources it doesn't follow",
        "script": [
            {
                "call": {"query": "notes", "steps": [["select", "firstField"]], "method": "watch"},
                "as": "a",
                "listener": "ha",
            },
            {"expect": events(["notes"], NOTES), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "a", "ok": True},
            {"call": {"method": "decks.onCounts"}, "as": "b", "listener": "hb"},
            {"expect": events(["decks", "notes"], NOTES), "stream": True},
            ready(["decks", "notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "b", "ok": True},
            send(msg("decks.stale", reason="details_unavailable")),
            {"quiet": True},
            {"heard": "ha", "calls": [["added", [crow(1, "apple")], first]]},
        ],
    },
    {
        "name": "rows with the message: a watch without a search compares them and reads nothing",
        "script": [
            {
                "call": {"query": "notes", "steps": [["select", "firstField"]], "method": "watch"},
                "as": "w",
                "listener": "h",
            },
            {"expect": events(["notes"], NOTES), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "w", "ok": True},
            send(
                msg("notes.updated", [1], by="ui", notes=[row(1, "apricot")]),
                msg("notes.created", [2], by="ui", notes=[row(2, "banana")]),
            ),
            {"quiet": True},
            {
                "heard": "h",
                "calls": [
                    ["added", [crow(1, "apple")], first],
                    ["updated", [crow(1, "apricot")], ui],
                    ["added", [crow(2, "banana")], ui],
                ],
            },
        ],
    },
    {
        "name": "rows with the message: with a search, one read of which keys still match",
        "script": start()
        + [
            send(
                msg("notes.updated", [1, 2], by="ui", notes=[row(1, "apricot"), row(2, "banana")])
            ),
            scalar("(deck:Mining) nid:1,2", [1]),
            {"heard": "h", "calls": [["removed", [2], ui], ["updated", [crow(1, "apricot")], ui]]},
        ],
    },
    {
        "name": "rows with the message: a key the message has no row for is read",
        "script": [
            {
                "call": {"query": "notes", "steps": [["select", "firstField"]], "method": "watch"},
                "as": "w",
                "listener": "h",
            },
            {"expect": events(["notes"], NOTES), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "w", "ok": True},
            send(msg("notes.updated", [1, 2], notes=[row(1, "apricot")])),
            {
                "expect": nread(where=["id in[2]"], search=None),
                "response": page([row(2, "banana")]),
            },
            {
                "heard": "h",
                "calls": [
                    ["added", [crow(1, "apple")], first],
                    ["updated", [crow(1, "apricot")], unk],
                    ["added", [crow(2, "banana")], unk],
                ],
            },
        ],
    },
    {
        "name": "rows with the message: the connection asks for every watch's columns; each watch keeps its own",
        "script": [
            {
                "call": {"query": "notes", "steps": [["select", "firstField"]], "method": "watch"},
                "as": "a",
                "listener": "ha",
            },
            {"expect": events(["notes"], NOTES), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {"settle": "a", "ok": True},
            {
                "call": {"query": "notes", "steps": [["select", "tags"]], "method": "watch"},
                "as": "b",
                "listener": "hb",
            },
            {"expect": events(["notes"], ["notes:first_field,id,tags"]), "stream": True},
            ready(["notes"]),
            {"expect": nread(search=None), "response": page([row(1, "apple")])},
            {
                "expect": {
                    "method": "GET",
                    "path": "/v1/notes",
                    "query": {"select": "tags,id", "shape": "object", "limit": "2000"},
                    "keyed": False,
                },
                "response": page([{"tags": [], "id": 1}]),
            },
            {"settle": "b", "ok": True},
            send(
                msg(
                    "notes.updated",
                    [1],
                    notes=[{"id": 1, "first_field": "apple", "tags": ["fruit"]}],
                )
            ),
            {"quiet": True},
            {"heard": "ha", "calls": [["added", [crow(1, "apple")], first]]},
            {
                "heard": "hb",
                "calls": [
                    ["added", [{"tags": [], "id": 1}], first],
                    ["updated", [{"tags": ["fruit"], "id": 1}], unk],
                ],
            },
        ],
    },
    {
        "name": "stop() leaves: with nothing else listening, the connection closes and nothing more is read",
        "script": start()
        + [
            {"stop": "w"},
            {"settle": "w", "done": True, "result": None},
            {"wait": 60000},
            {"quiet": True},
            {"heard": "h", "calls": []},
        ],
    },
]
