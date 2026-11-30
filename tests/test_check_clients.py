"""The tested tools' checks find changed code near what a tool sends, and the
local AI check reads one piece at a time within the model's context. No
network and no model: tools/check_clients.py and tools/review_tool_changes.py."""
import json
from types import SimpleNamespace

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


def test_pieces_are_marked_by_what_they_name_and_how_close_to_a_call_site():
    pattern = named_pattern()
    sites = ({"src/anki.js": [(12, "addNote")]}, {"src/anki.js": [(13, "addNote")]})   # in the commit read, and now
    marked = {f: cc.marks(f, at, lines, sites, pattern) for f, at, lines in cc.hunks(DIFF)}
    # A request helper's envelope, beside a call site.
    assert marked["src/anki.js"] == ["request envelope", cc.NEAR]
    # 'suspended' is a common word: away from Anki code it's an audio context's state.
    assert marked["src/audio.js"] == []
    assert marked["src/sync.ts"] == ["cardsModTime", "port 8765"]
    assert marked["src/old.py"] == ["Tsunagi"]
    # AnkiConnect's JSON-RPC API, which Tsunagi doesn't serve.
    assert marked["src/rpc.dart"] == ["AnkiConnect v1"]
    far = ["-    const label = 'Saved';", "+    const label = 'Saved to AnkiConnect';"]
    assert cc.marks("src/anki.js", "@@ -500,1 +501,1 @@", far, sites, pattern) == []   # UI text far away
    assert cc.marks("src/anki.js", "@@ -50,1 +51,1 @@", far, sites, pattern) == ["AnkiConnect", cc.NEAR]   # 40 lines
    assert cc.marks("src/anki.js", "@@ -11,1 +12,1 @@", far, sites, pattern) == ["AnkiConnect", cc.NEAR]
    # The actions called near a piece go to the model with it.
    assert cc.nearby("src/anki.js", "@@ -50,1 +51,1 @@", far, sites) == {"addNote"}
    assert cc.nearby("src/anki.js", "@@ -500,1 +501,1 @@", far, sites) == set()
    comment = ["-    // Send the note.", "+    // Send the note, then its media.", "+"]
    assert cc.marks("src/anki.js", "@@ -11,1 +12,2 @@", comment, sites, pattern) == []


def test_a_request_built_away_from_its_call_is_marked():
    pattern, sites = named_pattern(), ({}, {})
    # A helper's envelope, the action a variable.
    helper = ["-    return post({action, version: 5, params});", "+    return post({action, version: 6, params, key});"]
    assert cc.marks("src/helper.ts", "@@ -1 +1 @@", helper, sites, pattern) == ["request envelope"]
    # A note's options built in another file.
    note = ["+        options: { allowDuplicate: true, duplicateScope: 'deck' },"]
    assert cc.marks("src/note.ts", "@@ -0,0 +1 @@", note, sites, pattern) == ["request keys"]


def test_a_long_piece_keeps_what_was_marked():
    # Game Sentence Miner's new session_review.py: 856 lines, modelTemplates at line 776.
    lines = [f"+    x{i} = {i}" for i in range(856)]
    lines[775] = '+    templates.append(anki.invoke("modelTemplates", modelName=model))'
    cut = cc.excerpt(lines, named_pattern())
    assert lines[775] in cut and lines[767] in cut and lines[783] in cut and lines[400] not in cut
    assert cut[0] == "... 767 lines" and cut[-1] == "... 72 lines"
    assert cc.excerpt(lines[:10], named_pattern()) == lines[:10]


def test_a_tool_can_leave_out_other_tools_code():
    # Game Sentence Miner bundles Hachidori and Yomitan, each a tested tool of its own.
    skip = rv.clients()["game_sentence_miner"].CLIENT["skip"]
    assert cc.skipped("GSM_Overlay/hachidori/anki-media.js", skip)
    assert not cc.skipped("GameSentenceMiner/anki.py", skip) and not cc.skipped("GSM_Overlay/hachidori/anki-media.js")


def test_the_pins_go_to_one_pull_request(monkeypatch):
    calls, open_pr = [], [""]
    def run(cmd, **kw):
        calls.append(cmd[:3])
        out = open_pr[0] if cmd[:3] == ["gh", "pr", "list"] else "https://github.com/o/r/pull/9"
        return SimpleNamespace(stdout=out + "\n")
    monkeypatch.setattr(rv.subprocess, "run", run)
    assert rv.pull_request("t", "b") == "https://github.com/o/r/pull/9"
    assert calls == [["git", "push", "-q"], ["gh", "pr", "list"], ["gh", "pr", "create"]]
    calls.clear(); open_pr[0] = "https://github.com/o/r/pull/7"   # a later run updates the one open
    assert rv.pull_request("t", "b") == "https://github.com/o/r/pull/7"
    assert calls == [["git", "push", "-q"], ["gh", "pr", "list"], ["gh", "pr", "edit"]]


def test_the_model_answer_is_read_after_any_reasoning():
    answer = 'Thinking {"verdict": "maybe"} ... {"verdict": "reads_changed", "actions": ["notesInfo"], "why": "x"}'
    assert rv.parse(answer) == {"verdict": "reads_changed", "actions": ["notesInfo"], "why": "x"}
    assert rv.parse("no JSON here") is None
    assert rv.parse('{"verdict": "fine"}') is None
    # Braces in its text: qwen38-27b-code on mokuro-reader's {series} and {volume} tags, 2026-11-30.
    answer = '{"verdict": "no_effect", "actions": [], "why": "Only the value for \'{series}\' and \'{volume}\' changes."}'
    assert rv.parse(answer)["verdict"] == "no_effect" and "{series}" in rv.parse(answer)["why"]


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
    assert out[1]["answer"] == "hm" and "answer" not in out[0]   # the raw answer kept when unsure


def test_the_report_puts_what_needs_a_person_first():
    results = {
        "jl": {"error": "the clone took over 10 minutes"},
        "yomitan": {"repo": "https://github.com/yomidevs/yomitan", "read": "aaa", "latest": "bbb", "moved": None,
                    "changed": [], "pieces": [{}], "verdicts": [
                        {"file": "a.js", "at": "@@ -10,3 +12,5 @@", "line": 12, "side": "latest", "marks": [], "verdict": "new_action", "actions": ["guiBrowse"],
                         "why": "It opens the Browser."}]},
        "jiten": {"repo": "https://github.com/Sirush/Jiten", "read": "ccc", "latest": "ddd",
                  "moved": "nothing it sends changed", "changed": [], "pieces": [], "verdicts": []}}
    text = rv.report(results, "qwen", committed=True)
    assert text.startswith("**Local AI check** with `qwen`, not reviewed by a person")
    assert "- **jl**: couldn't check: the clone took over 10 minutes" in text
    assert ("[`a.js:12`](https://github.com/yomidevs/yomitan/blob/bbb/a.js#L12): **a new action** (`guiBrowse`). "
            "It opens the Browser.") in text
    gone = {"file": "b.js", "at": "@@ -40,6 +39,0 @@", "line": 40, "side": "read", "verdict": "reads_changed"}
    assert rv.link(results["yomitan"], gone) == "[`b.js:40`](https://github.com/yomidevs/yomitan/blob/aaa/b.js#L40)"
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
    with pytest.raises(rv.Busy, match="the model is in use after 8 minutes"):
        rv.wait_for_model(sleep=slept.append)
    monkeypatch.setenv("TSUNAGI_LLM_FREE_SLOTS", "3")
    assert rv.wait_for_model(sleep=slept.append) == 4096
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: None)   # nothing to read: ask anyway
    assert rv.wait_for_model(sleep=slept.append) is None


def test_through_llama_swap_a_model_is_loaded_only_onto_free_gpus(monkeypatch):
    monkeypatch.setenv("TSUNAGI_LLM_SWAP_URL", "http://swap/")
    running = [{"model": "qwen38", "state": "ready", "name": "GPU 3 · Qwen3.8 27B, always on"},
               {"model": "tts", "state": "ready", "name": "GPU 3 · TTS"}]
    pages = {"http://swap/running": json.dumps({"running": running}),
             "http://swap/v1/models": json.dumps({"data": [
                 {"id": "qwen38", "name": "GPU 3 · Qwen3.8 27B, always on"},
                 {"id": "qwen38:code", "name": "GPU 3 · Qwen3.8 27B, always on"},
                 {"id": "qwen38-code", "name": "GPU 2 · Qwen3.8 27B dedicated"},
                 {"id": "deepseek", "name": "GPUs 0-1 · DeepSeek on vLLM"},
                 {"id": "glm", "name": "GPUs 0-1 · GLM"},
                 {"id": "big", "name": "GPUs 0-3 · Something huge"},
                 {"id": "mystery", "name": "No GPUs named"}]}),
             "http://swap/upstream/qwen38/slots": slots(True, False)}
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: pages.get(url))
    def load(model):
        monkeypatch.setenv("TSUNAGI_LLM_MODEL", model)
        return rv.load()
    # Not loaded, its GPUs free: loaded, though qwen38 on GPU 3 is generating.
    assert load("qwen38-code") == (False, None, "")
    assert load("deepseek") == (False, None, "")
    # Its GPUs taken, busy or not: loading it would swap them out.
    assert load("big") == (True, None, "qwen38, tts are loaded where big would go")
    assert load("mystery")[0] is True
    pages["http://swap/running"] = json.dumps({"running": running + [{"model": "glm", "state": "ready",
                                                                      "name": "GPUs 0-1 · GLM"}]})
    assert load("deepseek") == (True, None, "glm is loaded where deepseek would go")
    # Loaded: only its own slots count, a variant being its model's.
    assert load("qwen38:code") == (True, 8192, "qwen38 is in use")
    pages["http://swap/upstream/qwen38/slots"] = slots(False, False)
    assert load("qwen38:code") == (False, 8192, "qwen38 is in use")
    # Loaded on vLLM: its running and waiting requests.
    pages["http://swap/upstream/glm/metrics"] = (
        '# HELP x\nvllm:num_requests_running{model_name="glm"} 1.0\nvllm:num_requests_waiting{model_name="glm"} 0.0\n')
    assert load("glm") == (True, None, "glm is in use")
    pages["http://swap/running"] = json.dumps({"running": [{"model": "glm", "state": "starting", "name": "GPUs 0-1 · GLM"}]})
    assert load("glm") == (True, None, "glm is starting")


def test_a_model_name_gives_its_gpus():
    assert rv.gpus("GPU 3 · Qwen") == {3} and rv.gpus("GPUs 0-1 · DeepSeek") == {0, 1}
    assert rv.gpus("GPUs 0-2 · DeepSeek IQ3") == {0, 1, 2} and rv.gpus("Whisper") is None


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
    done, saves = {}, []
    with pytest.raises(rv.Busy):
        rv.review("anki_mcp_server", module, packet, context=32768, done=done, saved=lambda: saves.append(len(done)))
    assert len(done) == 1 and len(asked) == 1 and saves == [1]   # saved as it came
    monkeypatch.setattr(rv, "wait_for_model", lambda: None)
    out = rv.review("anki_mcp_server", module, packet, context=32768, done=done)
    assert [v["file"] for v in out] == ["a.ts", "b.ts", "c.ts"] and len(asked) == 3   # a.ts not asked again
