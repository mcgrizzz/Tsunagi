"""Queries: the requests a query sends, and how answers decode. Built into ../queries.json by build.py."""

import json
from pathlib import Path


def page(items, cursor=None, **extra):
    return {"status": 200, "body": {"items": items, "next_cursor": cursor, "stats": {}, **extra}}


def get(path, **query):
    return {"method": "GET", "path": path, "query": query, "keyed": False}


q = lambda resource, steps, run: {"query": resource, "steps": steps, "run": run}
value = 'Japanese "quotes" \\ slash\n猫'
cases = [
    {
        "name": "deck presets use the hyphenated path and decode the selected name",
        "call": q("deckPresets", [["select", "name"]], ["take", 1]),
        "exchanges": [
            {
                "request": get("/v1/deck-presets", select="name", shape="object", limit="1"),
                "response": page([{"name": "Default"}]),
            }
        ],
        "result": [{"name": "Default"}],
    },
    {
        "name": "media rows use the filename as their key and return the file size",
        "call": q("media", [["select", "filename", "size"]], ["take", 1]),
        "exchanges": [
            {
                "request": get("/v1/media", select="filename,size", shape="object", limit="1"),
                "response": page([{"filename": "猫.jpg", "size": 42}]),
            }
        ],
        "result": [{"filename": "猫.jpg", "size": 42}],
    },
    {
        "name": "take sends one bounded GET with the selection, filters and search",
        "call": q(
            "cards",
            [["search", "is:due"], ["where", "interval", "gte", 30], ["select", "id", "question"]],
            ["take", 20],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/cards",
                    select="id,question",
                    shape="object",
                    where=["interval>=30"],
                    search="is:due",
                    limit="20",
                ),
                "response": page([{"id": 1, "question": "<b>食べる</b>"}]),
            }
        ],
        "result": [{"id": 1, "question": "<b>食べる</b>"}],
    },
    {
        "name": "filters, sorts and distinct use wire names and codes; rows come back in client names and values",
        "call": q(
            "cards",
            [
                ["where", "queue", "in", ["siblingBuried", "manuallyBuried"]],
                ["where", "flag", "ne", "none"],
                ["where", "originalPosition", "eq", None],
                ["where", "deckName", "startsWith", "日本::"],
                ["where", "deckName", "notIn", ["a", "b"]],
                ["orderBy", "ease", "desc"],
                ["distinctOn", "noteId"],
                ["select", "id", "queue", "flag", "originalPosition", "memoryState"],
            ],
            ["take", 5],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/cards",
                    select="id,queue,flag,original_position,memory_state",
                    shape="object",
                    where=[
                        "queue in[-2,-3]",
                        "flag!=0",
                        "original_position==null",
                        'deck_name^="日本::"',
                        'deck_name not in["a","b"]',
                    ],
                    order="ease:desc",
                    distinct_on="note_id",
                    limit="5",
                ),
                "response": page(
                    [
                        {
                            "id": 1,
                            "queue": -2,
                            "flag": 3,
                            "original_position": None,
                            "memory_state": {"stability": 2.5, "difficulty": 5},
                        }
                    ]
                ),
            }
        ],
        "result": [
            {
                "id": 1,
                "queue": "siblingBuried",
                "flag": "green",
                "originalPosition": None,
                "memoryState": {"stability": 2.5, "difficulty": 5},
            }
        ],
    },
    {
        "name": "text values are sent as JSON strings, each filter its own where",
        "call": q(
            "cards",
            [
                ["select", "id"],
                ["where", "deckName", "eq", value],
                ["where", "interval", "gt", 1],
                ["where", "suspended", "eq", True],
            ],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/cards",
                    select="id",
                    shape="object",
                    where=[
                        "deck_name==" + json.dumps(value, ensure_ascii=False),
                        "interval>1",
                        "suspended==true",
                    ],
                    limit="1",
                ),
                "response": page([{"id": 1}]),
            }
        ],
        "result": [{"id": 1}],
    },
    {
        "name": "contains and endsWith on free text",
        "call": q(
            "notes",
            [
                ["where", "firstField", "contains", "a"],
                ["where", "firstField", "endsWith", "ot"],
                ["select", "firstField"],
            ],
            ["take", 10],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes",
                    select="first_field",
                    shape="object",
                    where=['first_field~="a"', 'first_field$="ot"'],
                    limit="10",
                ),
                "response": page([{"first_field": "carrot"}]),
            }
        ],
        "result": [{"firstField": "carrot"}],
    },
    {
        "name": "a review's rating 0 reads and filters as null",
        "call": q(
            "reviews",
            [
                ["where", "rating", "eq", None],
                ["where", "type", "notIn", ["manual", "rescheduled"]],
                ["select", "rating", "type"],
            ],
            ["take", 2],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/reviews",
                    select="rating,type",
                    shape="object",
                    where=["rating==0", "type not in[4,5]"],
                    limit="2",
                ),
                "response": page([{"rating": 0, "type": 4}, {"rating": 3, "type": 1}]),
            }
        ],
        "result": [{"rating": None, "type": "manual"}, {"rating": "good", "type": "review"}],
    },
    {
        "name": "nested rows use client names",
        "call": q("notes", [["select", "fields"]], ["take", 1]),
        "exchanges": [
            {
                "request": get("/v1/notes", select="fields", shape="object", limit="1"),
                "response": page([{"fields": [{"name": "Front", "value": "犬", "index": 0}]}]),
            }
        ],
        "result": [{"fields": [{"name": "Front", "value": "犬", "index": 0}]}],
    },
    {
        "name": "a template's index and deck override",
        "call": q("noteTypes", [["select", "templates"]], ["take", 1]),
        "exchanges": [
            {
                "request": get("/v1/note-types", select="templates", shape="object", limit="1"),
                "response": page(
                    [
                        {
                            "templates": [
                                {
                                    "name": "Card 1",
                                    "index": 0,
                                    "qfmt": "{{Front}}",
                                    "afmt": "",
                                    "bqfmt": "",
                                    "bafmt": "",
                                    "deck_override_id": None,
                                }
                            ]
                        }
                    ]
                ),
            }
        ],
        "result": [
            {
                "templates": [
                    {
                        "name": "Card 1",
                        "index": 0,
                        "qfmt": "{{Front}}",
                        "afmt": "",
                        "bqfmt": "",
                        "bafmt": "",
                        "deckOverrideId": None,
                    }
                ]
            }
        ],
    },
    {
        "name": "without select there is no select parameter and rows have every field",
        "call": q("tags", [], ["take", 1]),
        "exchanges": [
            {
                "request": get("/v1/tags", shape="object", limit="1"),
                "response": page([{"name": "a::b"}]),
            }
        ],
        "result": [{"name": "a::b"}],
    },
    {
        "name": "values reads bare values with shape=scalar",
        "call": q("cards", [["values", "id"]], ["take", 3]),
        "exchanges": [
            {
                "request": get("/v1/cards", select="id", shape="scalar", limit="3"),
                "response": page([1, 2, 3]),
            }
        ],
        "result": [1, 2, 3],
    },
    {
        "name": "values on a named field returns names",
        "call": q("cards", [["values", "flag"]], ["take", 2]),
        "exchanges": [
            {
                "request": get("/v1/cards", select="flag", shape="scalar", limit="2"),
                "response": page([0, 4]),
            }
        ],
        "result": ["none", "blue"],
    },
    {
        "name": "count asks for the total with limit 0",
        "call": q("notes", [["search", "tag:verb"]], ["count"]),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes", shape="object", search="tag:verb", include="total", limit="0"
                ),
                "response": page([], total=12),
            }
        ],
        "result": 12,
    },
    {
        "name": "a page can carry the total",
        "call": q("notes", [["select", "id"]], ["page", {"size": 10, "total": True}]),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes", select="id", shape="object", include="total", limit="10"
                ),
                "response": page([{"id": 1}], total=12),
            }
        ],
        "result": {"items": [{"id": 1}], "hasMore": False, "total": 12},
    },
    {
        "name": "a page without total says null",
        "call": q("notes", [["select", "id"]], ["page", {}]),
        "exchanges": [
            {
                "request": get("/v1/notes", select="id", shape="object", limit="50"),
                "response": page([{"id": 1}]),
            }
        ],
        "result": {"items": [{"id": 1}], "hasMore": False, "total": None},
    },
    {
        "name": "the next page repeats the query with the cursor",
        "call": q("cards", [["search", "is:due"], ["select", "id"]], ["pages", {"size": 1}]),
        "exchanges": [
            {
                "request": get(
                    "/v1/cards", select="id", shape="object", search="is:due", limit="1"
                ),
                "response": page([{"id": 1}], "opaque +/="),
            },
            {
                "request": get(
                    "/v1/cards",
                    select="id",
                    shape="object",
                    search="is:due",
                    limit="1",
                    cursor="opaque +/=",
                ),
                "response": page([{"id": 2}]),
            },
        ],
        "result": [{"id": 1}, {"id": 2}],
    },
    {
        "name": "a long query is sent as POST /query with the same names, and no key",
        "client": {"maxGetUrlLength": 80},
        "call": q("cards", [["search", "tag:" + "長" * 100], ["values", "id"]], ["take", 1]),
        "exchanges": [
            {
                "request": {
                    "method": "POST",
                    "path": "/v1/cards/query",
                    "query": {},
                    "keyed": False,
                    "body": {
                        "select": "id",
                        "where": [],
                        "shape": "scalar",
                        "search": "tag:" + "長" * 100,
                        "limit": 1,
                    },
                },
                "response": page([12]),
            }
        ],
        "result": [12],
    },
    {
        "name": "take(0) sends nothing",
        "call": q("cards", [], ["take", 0]),
        "exchanges": [],
        "result": [],
    },
    {
        "name": "is adds Anki states to the search, after the text, all of which must hold",
        "call": q(
            "cards",
            [
                ["search", "deck:Mining OR deck:Kaishi"],
                ["is", "suspended"],
                ["is", "due"],
                ["select", "id"],
            ],
            ["take", 5],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/cards",
                    select="id",
                    shape="object",
                    search="(deck:Mining OR deck:Kaishi) is:suspended is:due",
                    limit="5",
                ),
                "response": page([{"id": 1}]),
            }
        ],
        "result": [{"id": 1}],
    },
    {
        "name": "is without a search sends the terms alone, in Anki's words, each once",
        "call": q(
            "notes",
            [
                ["is", "siblingBuried"],
                ["is", "learning"],
                ["is", "siblingBuried"],
                ["select", "id"],
            ],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes",
                    select="id",
                    shape="object",
                    search="is:buried-sibling is:learn",
                    limit="1",
                ),
                "response": page([{"id": 7}]),
            }
        ],
        "result": [{"id": 7}],
    },
    {
        "name": "a later search replaces the text and keeps the states; count sends them too",
        "call": q(
            "reviews",
            [["search", "deck:A"], ["is", "manuallyBuried"], ["search", "deck:B"]],
            ["count"],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/reviews",
                    shape="object",
                    search="(deck:B) is:buried-manually",
                    include="total",
                    limit="0",
                ),
                "response": page([], total=3),
            }
        ],
        "result": 3,
    },
]
# narrow(): its step is {"$steps": [[method, args...], ...]}, called on the element query.
steps = lambda *calls: {"$steps": [list(c) for c in calls]}
_api = json.loads(
    (Path(__file__).resolve().parents[4] / "tests/snapshots/openapi.json").read_text(
        encoding="utf-8"
    )
)
_names = json.loads(
    (Path(__file__).resolve().parents[2] / "names.json").read_text(encoding="utf-8")
)
# Every field of a note row in wire names, in the description's order (a narrow without select sends them all).
note_wires = [
    w
    for w in _api["components"]["schemas"]["NoteRow"]["properties"]
    if w not in _names["omit"]["*"] + _names["omit"].get("NoteRow", [])
]
word = {"name": "Word", "value": "<b>犬</b>", "index": 0}
cases += [
    {
        "name": "narrow keeps the elements whose key is one of the values, whole",
        "call": q(
            "notes",
            [
                ["select", "id", "fields"],
                ["narrow", "fields", steps(["where", "name", "in", ["Word", "Reading"]])],
            ],
            ["take", 5],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes",
                    select='id,fields[name in ["Word","Reading"]]',
                    shape="object",
                    limit="5",
                ),
                "response": page(
                    [
                        {
                            "id": 1,
                            "fields": [word, {"name": "Reading", "value": "いぬ", "index": 1}],
                        },
                        {"id": 2, "fields": []},
                    ]
                ),
            }
        ],
        "result": [
            {"id": 1, "fields": [word, {"name": "Reading", "value": "いぬ", "index": 1}]},
            {"id": 2, "fields": []},
        ],
    },
    {
        "name": "narrow's select gives only those parts, and a field's text only there; eq sends a list of one",
        "call": q(
            "notes",
            [
                ["select", "id", "fields"],
                [
                    "narrow",
                    "fields",
                    steps(["where", "name", "eq", "Word"], ["select", "name", "text"]),
                ],
            ],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes",
                    select='id,fields[name in ["Word"]].(name,text)',
                    shape="object",
                    limit="1",
                ),
                "response": page([{"id": 1, "fields": [{"name": "Word", "text": "犬"}]}]),
            }
        ],
        "result": [{"id": 1, "fields": [{"name": "Word", "text": "犬"}]}],
    },
    {
        "name": "parts go in parentheses even alone, so elements stay objects; no where keeps every element",
        "call": q(
            "cards",
            [["select", "id", "fields"], ["narrow", "fields", steps(["select", "value"])]],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/cards", select="id,fields[].(value)", shape="object", limit="1"
                ),
                "response": page([{"id": 7, "fields": [{"value": "犬"}, {"value": "dog"}]}]),
            }
        ],
        "result": [{"id": 7, "fields": [{"value": "犬"}, {"value": "dog"}]}],
    },
    {
        "name": "narrow without select sends every field, the list as its term",
        "call": q(
            "notes", [["narrow", "fields", steps(["where", "index", "in", [0]])]], ["take", 1]
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes",
                    select=",".join(
                        "fields[index in [0]]" if w == "fields" else w for w in note_wires
                    ),
                    shape="object",
                    limit="1",
                ),
                "response": page(
                    [
                        {
                            "id": 1,
                            "guid": "g",
                            "note_type_id": 2,
                            "note_type_name": "Kiku",
                            "modified": 3,
                            "tags": [],
                            "first_field": "犬",
                            "fields": [word],
                            "cards": [4],
                        }
                    ]
                ),
            }
        ],
        "result": [
            {
                "id": 1,
                "guid": "g",
                "noteTypeId": 2,
                "noteTypeName": "Kiku",
                "modified": 3,
                "tags": [],
                "firstField": "犬",
                "fields": [word],
                "cards": [4],
            }
        ],
    },
    {
        "name": "in with an empty list keeps no elements",
        "call": q(
            "notes",
            [["select", "id", "fields"], ["narrow", "fields", steps(["where", "name", "in", []])]],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes", select="id,fields[name in []]", shape="object", limit="1"
                ),
                "response": page([{"id": 1, "fields": []}]),
            }
        ],
        "result": [{"id": 1, "fields": []}],
    },
    {
        "name": "narrow on a note type's templates, by a whole number, values as JSON",
        "call": q(
            "noteTypes",
            [
                ["select", "templates"],
                [
                    "narrow",
                    "templates",
                    steps(["where", "name", "in", ['Say "hi"', "表"]], ["select", "index"]),
                ],
            ],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/note-types",
                    select='templates[name in ["Say \\"hi\\"","表"]].(index)',
                    shape="object",
                    limit="1",
                ),
                "response": page([{"templates": [{"index": 1}]}]),
            }
        ],
        "result": [{"templates": [{"index": 1}]}],
    },
    {
        "name": "a second narrow on a list replaces the first; a later select drops it",
        "call": q(
            "notes",
            [
                ["select", "id", "fields"],
                ["narrow", "fields", steps(["where", "name", "eq", "A"])],
                ["narrow", "fields", steps(["where", "name", "eq", "B"])],
            ],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes", select='id,fields[name in ["B"]]', shape="object", limit="1"
                ),
                "response": page([{"id": 1, "fields": []}]),
            }
        ],
        "result": [{"id": 1, "fields": []}],
    },
    {
        "name": "select after narrow is a new shape: the list comes whole",
        "call": q(
            "notes",
            [
                ["select", "id", "fields"],
                ["narrow", "fields", steps(["select", "name"])],
                ["select", "id", "fields"],
            ],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get("/v1/notes", select="id,fields", shape="object", limit="1"),
                "response": page([{"id": 1, "fields": [word]}]),
            }
        ],
        "result": [{"id": 1, "fields": [word]}],
    },
    {
        "name": "a protocol error: a narrowed element without a selected part",
        "call": q(
            "notes",
            [["select", "fields"], ["narrow", "fields", steps(["select", "name", "text"])]],
            ["take", 1],
        ),
        "exchanges": [
            {
                "request": get(
                    "/v1/notes", select="fields[].(name,text)", shape="object", limit="1"
                ),
                "response": page([{"fields": [{"name": "Word"}]}]),
            }
        ],
        "error": {"kind": "protocol"},
    },
]
refused = [
    ("an unknown field", "cards", [["select", "questoin"]]),
    ("a wire name instead of the client's", "cards", [["select", "note_id"]]),
    ("a string for a number", "cards", [["where", "interval", "gte", "30"]]),
    ("null on a field that can't be null", "cards", [["where", "interval", "eq", None]]),
    ("a code instead of a value name", "cards", [["where", "queue", "eq", -1]]),
    ("a value name the field doesn't list", "cards", [["where", "queue", "eq", "buried"]]),
    ("an order comparison on a named value", "cards", [["where", "flag", "gt", "red"]]),
    ("a text operator on a number", "cards", [["where", "interval", "contains", 30]]),
    ("in without a list", "cards", [["where", "queue", "in", "new"]]),
    ("a list with eq", "cards", [["where", "interval", "eq", [1]]]),
    ("an unknown operator", "cards", [["where", "deckName", "like", "x"]]),
    ("values on a list field", "notes", [["values", "tags"]]),
    ("distinctOn on a list field", "notes", [["distinctOn", "fields"]]),
    ("an unknown sort", "cards", [["orderBy", "question"]]),
    ("select with no fields", "cards", [["select"]]),
    ("a state Anki doesn't have", "cards", [["is", "sleeping"]]),
    ("Anki's term instead of the client's name", "cards", [["is", "learn"]]),
    ("is on a list that takes no search", "decks", [["is", "suspended"]]),
    (
        "narrow on a list the rows don't have",
        "notes",
        [["select", "id"], ["narrow", "fields", steps()]],
    ),
    ("narrow on a list of strings", "notes", [["narrow", "tags", steps()]]),
    ("narrow after values", "notes", [["values", "id"], ["narrow", "fields", steps()]]),
    (
        "narrow keeping elements by contains",
        "notes",
        [["narrow", "fields", steps(["where", "value", "contains", "犬"])]],
    ),
    (
        "narrow with a second where",
        "notes",
        [["narrow", "fields", steps(["where", "name", "eq", "A"], ["where", "index", "eq", 0])]],
    ),
    (
        "narrow with a key the element doesn't have",
        "notes",
        [["narrow", "fields", steps(["where", "nmae", "eq", "A"])]],
    ),
    (
        "narrow with a value of the wrong type",
        "notes",
        [["narrow", "fields", steps(["where", "index", "in", ["0"]])]],
    ),
    (
        "narrow with a number that isn't whole",
        "notes",
        [["narrow", "fields", steps(["where", "index", "eq", 1.5])]],
    ),
    (
        "narrow keeping elements by true or false",
        "noteTypes",
        [["narrow", "fields", steps(["where", "sticky", "eq", True])]],
    ),
    (
        "narrow in without a list",
        "notes",
        [["narrow", "fields", steps(["where", "name", "in", "A"])]],
    ),
    ("narrow's select with no parts", "notes", [["narrow", "fields", steps(["select"])]]),
    (
        "narrow's select with a part the element doesn't have",
        "notes",
        [["narrow", "fields", steps(["select", "txet"])]],
    ),
    (
        "narrow's select twice",
        "notes",
        [["narrow", "fields", steps(["select", "name"], ["select", "value"])]],
    ),
]
for name, resource, steps in refused:
    cases.append(
        {
            "name": f"refused before sending: {name}",
            "call": q(resource, steps, ["take", 1]),
            "exchanges": [],
            "error": {"kind": "argument"},
        }
    )
cases.append(
    {
        "name": "refused before sending: a negative take",
        "call": q("cards", [], ["take", -1]),
        "exchanges": [],
        "error": {"kind": "argument"},
    }
)
for name, row in [
    ("a string id", {"id": "1", "question": "q"}),
    ("a missing selected field", {"id": 1}),
    ("null where none is allowed", {"id": 1, "question": None}),
]:
    cases.append(
        {
            "name": f"a protocol error: {name}",
            "call": q("cards", [["select", "id", "question"]], ["take", 1]),
            "exchanges": [
                {
                    "request": get("/v1/cards", select="id,question", shape="object", limit="1"),
                    "response": page([row]),
                }
            ],
            "error": {"kind": "protocol"},
        }
    )
cases += [
    {
        "name": "a protocol error: a code the description doesn't list",
        "call": q("cards", [["select", "queue"]], ["take", 1]),
        "exchanges": [
            {
                "request": get("/v1/cards", select="queue", shape="object", limit="1"),
                "response": page([{"queue": 9}]),
            }
        ],
        "error": {"kind": "protocol"},
    },
    {
        "name": "a protocol error: more rows than the limit",
        "call": q("cards", [["values", "id"]], ["take", 1]),
        "exchanges": [
            {
                "request": get("/v1/cards", select="id", shape="scalar", limit="1"),
                "response": page([1, 2]),
            }
        ],
        "error": {"kind": "protocol"},
    },
    {
        "name": "a protocol error: a cursor given twice",
        "call": q("cards", [["values", "id"]], ["pages", {"size": 1}]),
        "exchanges": [
            {
                "request": get("/v1/cards", select="id", shape="scalar", limit="1"),
                "response": page([1], "same"),
            },
            {
                "request": get("/v1/cards", select="id", shape="scalar", limit="1", cursor="same"),
                "response": page([2], "same"),
            },
        ],
        "error": {"kind": "protocol"},
    },
]
