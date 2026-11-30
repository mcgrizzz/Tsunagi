"""The tested tools' checks find changed code near what a tool sends, and the
local AI check reads one piece at a time within the model's context. No
network and no model: tools/check_clients.py and tools/review_tool_changes.py."""
import json

import pytest

from tools import check_clients as cc
from tools import review_tool_changes as rv
from tools.scan_client import named_pattern

DIFF = """diff --git a/src/anki.js b/src/anki.js
index 1..2 100644
--- a/src/anki.js
+++ b/src/anki.js
@@ -10,3 +10,4 @@ class Anki {
     send(action, params) {
-        return this._post({action, version: 6, params});
+        return this._post({action, version: 6, params, key: this._key});
     }
diff --git a/src/audio.js b/src/audio.js
index 3..4 100644
--- a/src/audio.js
+++ b/src/audio.js
@@ -80,2 +80,3 @@ export class Audio {
-        if (ctx.state === 'suspended') { await ctx.resume(); }
+        if (ctx.state === 'suspended') { ctx.close(); }
diff --git a/src/sync.ts b/src/sync.ts
new file mode 100644
--- /dev/null
+++ b/src/sync.ts
@@ -0,0 +1,2 @@
+const url = "http://127.0.0.1:8765";
+await invoke("cardsModTime", {cards});
diff --git a/src/old.py b/src/old.py
deleted file mode 100644
--- a/src/old.py
+++ /dev/null
@@ -1 +0,0 @@
-requests.post(TSUNAGI + "/v1/notes", json=note)
diff --git a/src/rpc.dart b/src/rpc.dart
--- a/src/rpc.dart
+++ b/src/rpc.dart
@@ -1 +1,2 @@
 final rpc = Uri.parse(base);
+final v1 = rpc.resolve('/api/v1');
"""


def test_a_diff_splits_into_pieces_per_file():
    pieces = cc.hunks(DIFF)
    assert [(f, len(lines)) for f, _, lines in pieces] == [
        ("src/anki.js", 4), ("src/audio.js", 2), ("src/sync.ts", 2), ("src/old.py", 1),
        ("src/rpc.dart", 2)]
    assert pieces[0][1].startswith("@@ -10,3 +10,4 @@")


def test_pieces_are_marked_by_what_they_name_and_where_they_are():
    pattern = named_pattern()
    marked = {f: cc.marks(f, lines, {"src/anki.js"}, pattern) for f, _, lines in cc.hunks(DIFF)}
    # A request helper changed away from any call site: its file talks to Anki.
    assert marked["src/anki.js"] == [cc.NEAR]
    # 'suspended' is a common word: outside Anki code it's an audio context's state.
    assert marked["src/audio.js"] == []
    assert marked["src/sync.ts"] == ["cardsModTime", "port 8765"]
    assert marked["src/old.py"] == ["Tsunagi"]
    # AnkiConnect's JSON-RPC API, which Tsunagi doesn't serve.
    assert marked["src/rpc.dart"] == ["AnkiConnect v1"]


def test_the_model_answer_is_read_after_any_reasoning():
    answer = 'Thinking {"verdict": "maybe"} ... {"verdict": "reads_changed", "actions": ["notesInfo"], "why": "x"}'
    assert rv.parse(answer) == {"verdict": "reads_changed", "actions": ["notesInfo"], "why": "x"}
    assert rv.parse("no JSON here") is None
    assert rv.parse('{"verdict": "fine"}') is None


def test_a_big_piece_keeps_its_changed_lines():
    patch = "\n".join([" a", " b", " c", "-old", "+new", " d", " e", " f"])
    assert rv.shrink(patch) == "...\n c\n-old\n+new\n d"


def test_the_declaration_sent_is_the_named_actions():
    module = rv.clients()["anki_mcp_server"]
    text = rv.declaration("anki_mcp_server", module, ["createDeck", "guiFancy"])
    assert 'SENDS["createDeck"] = ([{"deck": str}], ("result", "error"))' in text
    assert "Not in its declaration: guiFancy" in text and 'SENDS["addNote"]' not in text
    assert "Actions it sends: addNote, addTags" in rv.declaration("anki_mcp_server", module, [])


def test_each_piece_gets_a_verdict_within_the_context(monkeypatch):
    module = rv.clients()["anki_mcp_server"]
    asked = []
    monkeypatch.setattr(rv, "ask", lambda messages: asked.append(messages) or
                        ('{"verdict": "no_effect", "actions": [], "why": "UI text"}' if len(asked) == 1 else "hm"))
    packet = {"repo": "https://github.com/ankimcp/anki-mcp-server", "pieces": [
        {"file": "a.ts", "at": "@@ -1 +1 @@", "marks": ["createDeck"], "patch": "-x\n+y"},
        {"file": "b.ts", "at": "@@ -1 +1 @@", "marks": [cc.NEAR], "patch": "-x\n+y"},
        {"file": "c.ts", "at": "@@ -1 +1 @@", "marks": [cc.NEAR], "patch": "+" + "z" * 200_000}]}
    out = rv.review("anki_mcp_server", module, packet, context=32768, done={})
    assert [v["verdict"] for v in out] == ["no_effect", "unsure", "too_large"]
    assert 'SENDS["createDeck"]' in asked[0][1]["content"]
    assert len(asked) == 3   # the second piece asked once more for JSON; the third never sent


def test_the_report_puts_what_needs_a_person_first():
    results = {
        "jl": {"error": "the clone took over 10 minutes"},
        "yomitan": {"repo": "https://github.com/yomidevs/yomitan", "read": "aaa", "latest": "bbb", "moved": None,
                    "changed": [], "pieces": [{}], "verdicts": [
                        {"file": "a.js", "at": "@@", "marks": [], "verdict": "new_action", "actions": ["guiBrowse"],
                         "why": "It opens the Browser."}]},
        "jiten": {"repo": "https://github.com/Sirush/Jiten", "read": "ccc", "latest": "ddd",
                  "moved": "nothing it sends changed", "changed": [], "pieces": [], "verdicts": []}}
    text = rv.report(results, "qwen", committed=True)
    assert text.startswith("**Local AI check** with `qwen`, not reviewed by a person")
    assert "- **jl**: couldn't check: the clone took over 10 minutes" in text
    assert "**a new action** (`guiBrowse`). It opens the Browser." in text
    assert text.index("Pins moved") < text.index("jiten (")


def slots(*busy, n_ctx=8192):
    return json.dumps([{"id": i, "n_ctx": n_ctx, "is_processing": b} for i, b in enumerate(busy)])


def test_a_busy_model_is_waited_for_on_a_ladder(monkeypatch):
    monkeypatch.setenv("TSUNAGI_LLM_SERVER_URL", "http://llm")
    monkeypatch.setenv("TSUNAGI_LLM_WAIT", "1,2,5")
    answers = iter([slots(True, False), slots(False, True), slots(False, False)])
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: next(answers) if url.endswith("/slots") else None)
    slept = []
    assert rv.wait_for_model(sleep=slept.append) == 8192   # a slot's share of the context
    assert slept == [60, 120]
    # Something else always using one of four slots: enough that three are idle.
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: slots(True, False, False, False, n_ctx=4096))
    with pytest.raises(rv.Busy, match="in use for 8 minutes"):
        rv.wait_for_model(sleep=slept.append)
    monkeypatch.setenv("TSUNAGI_LLM_FREE_SLOTS", "3")
    assert rv.wait_for_model(sleep=slept.append) == 4096
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: None)   # nothing to read: ask anyway
    assert rv.wait_for_model(sleep=slept.append) is None


def test_through_llama_swap_a_model_is_loaded_only_when_nothing_is_busy(monkeypatch):
    monkeypatch.setenv("TSUNAGI_LLM_SWAP_URL", "http://swap/")
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "deepseek-v4-flash")
    pages = {"http://swap/running": json.dumps({"running": [{"model": "qwen38", "state": "ready"},
                                                            {"model": "tts", "state": "ready"}]}),
             "http://swap/upstream/qwen38/slots": slots(True, False)}
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: pages.get(url))
    assert rv.load() == (True, None)   # qwen38 is generating: loading DeepSeek could swap it out
    pages["http://swap/upstream/qwen38/slots"] = slots(False, False)
    assert rv.load() == (False, None)  # nothing busy (the TTS server says nothing either way)
    # Loaded, on vLLM: its own requests decide, a variant counting as its model.
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "qwen38:code")
    assert rv.load() == (False, 8192)
    pages["http://swap/running"] = json.dumps({"running": [{"model": "deepseek-v4-flash", "state": "ready"}]})
    pages["http://swap/upstream/deepseek-v4-flash/metrics"] = (
        '# HELP x\nvllm:num_requests_running{model_name="ds"} 1.0\nvllm:num_requests_waiting{model_name="ds"} 0.0\n')
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "deepseek-v4-flash")
    assert rv.load() == (True, None)
    pages["http://swap/running"] = json.dumps({"running": [{"model": "qwen38", "state": "starting"}]})
    assert rv.load() == (True, None)   # a model still loading


def test_a_run_stopped_by_a_busy_model_resumes_where_it_stopped(monkeypatch):
    module = rv.clients()["anki_mcp_server"]
    pieces = [{"file": f"{n}.ts", "at": "@@ -1 +1 @@", "marks": [cc.NEAR], "patch": f"-{n}\n+{n}!"} for n in "abc"]
    packet = {"repo": "https://github.com/ankimcp/anki-mcp-server", "pieces": pieces}
    asked, free = [], iter([None, Exception])
    def wait():
        if next(free) is Exception:
            raise rv.Busy("the model was in use for 68 minutes")
    monkeypatch.setattr(rv, "wait_for_model", wait)
    monkeypatch.setattr(rv, "ask", lambda m: asked.append(m) or '{"verdict": "no_effect", "actions": [], "why": "-"}')
    done = {}
    with pytest.raises(rv.Busy):
        rv.review("anki_mcp_server", module, packet, context=32768, done=done)
    assert len(done) == 1 and len(asked) == 1
    monkeypatch.setattr(rv, "wait_for_model", lambda: None)
    out = rv.review("anki_mcp_server", module, packet, context=32768, done=done)
    assert [v["file"] for v in out] == ["a.ts", "b.ts", "c.ts"] and len(asked) == 3   # a.ts not asked again
