import io
import json
import os
import re
import subprocess
import textwrap
from types import SimpleNamespace

import pytest

from tools import build_site
from tools import check_clients as cc
from tools import eval_tool_checks as ev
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


@pytest.fixture(autouse=True)
def no_model_settings(monkeypatch):
    for var in [v for v in os.environ if v.startswith("TSUNAGI_LLM_")]:
        monkeypatch.delenv(var)


def test_a_diff_splits_into_pieces_per_file():
    pieces = cc.hunks(DIFF)
    assert [(f, len(lines)) for f, _, lines in pieces] == [
        ("src/anki.js", 4),
        ("src/audio.js", 2),
        ("src/sync.ts", 2),
        ("src/old.py", 1),
        ("src/rpc.dart", 2),
    ]
    assert pieces[0][1].startswith("@@ -10,3 +10,4 @@")


def test_pieces_are_marked_by_what_they_name_and_how_close_to_a_call_site():
    pattern = named_pattern()
    sites = (
        {"src/anki.js": [(12, "addNote")]},
        {"src/anki.js": [(13, "addNote")]},
    )
    marked = {f: cc.marks(f, at, lines, sites, pattern) for f, at, lines in cc.hunks(DIFF)}
    assert marked["src/anki.js"] == ["request envelope", cc.NEAR]
    # 'suspended' is a common word: away from Anki code it's an audio context's state.
    assert marked["src/audio.js"] == []
    assert marked["src/sync.ts"] == ["cardsModTime", "port 8765"]
    assert marked["src/old.py"] == ["Tsunagi"]
    assert marked["src/rpc.dart"] == ["AnkiConnect v1"]
    far = ["-    const label = 'Saved';", "+    const label = 'Saved to AnkiConnect';"]
    assert cc.marks("src/anki.js", "@@ -500,1 +501,1 @@", far, sites, pattern) == []
    assert cc.marks("src/anki.js", "@@ -50,1 +51,1 @@", far, sites, pattern) == [
        "AnkiConnect",
        cc.NEAR,
    ]
    assert cc.marks("src/anki.js", "@@ -11,1 +12,1 @@", far, sites, pattern) == [
        "AnkiConnect",
        cc.NEAR,
    ]
    assert cc.nearby("src/anki.js", "@@ -50,1 +51,1 @@", far, sites) == {"addNote"}
    assert cc.nearby("src/anki.js", "@@ -500,1 +501,1 @@", far, sites) == set()
    comment = ["-    // Send the note.", "+    // Send the note, then its media.", "+"]
    assert cc.marks("src/anki.js", "@@ -11,1 +12,2 @@", comment, sites, pattern) == []


def test_a_request_built_away_from_its_call_is_marked():
    pattern, sites = named_pattern(), ({}, {})
    helper = [
        "-    return post({action, version: 5, params});",
        "+    return post({action, version: 6, params, key});",
    ]
    assert cc.marks("src/helper.ts", "@@ -1 +1 @@", helper, sites, pattern) == ["request envelope"]
    note = ["+        options: { allowDuplicate: true, duplicateScope: 'deck' },"]
    assert cc.marks("src/note.ts", "@@ -0,0 +1 @@", note, sites, pattern) == ["request keys"]


def test_a_long_piece_keeps_what_was_marked():
    lines = [f"+    x{i} = {i}" for i in range(856)]
    lines[775] = '+    templates.append(anki.invoke("modelTemplates", modelName=model))'
    cut = cc.excerpt(lines, named_pattern())
    assert lines[775] in cut and lines[767] in cut and lines[783] in cut and lines[400] not in cut
    assert cut[0] == "... 767 lines" and cut[-1] == "... 72 lines"
    assert cc.excerpt(lines[:10], named_pattern()) == lines[:10]


def test_a_change_in_another_encoding_is_read(tmp_path):
    def git(*args):
        subprocess.run(
            ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", *args],
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (tmp_path / "anki.dart").write_bytes(b"// 20\xb0C\n")
    git("add", ".")
    git("commit", "-q", "-m", "read")
    (tmp_path / "anki.dart").write_bytes(b"// 21\xb0C\nawait invoke('cardsModTime', cards);\n")
    git("commit", "-q", "-am", "latest")
    found = cc.changes(tmp_path, "HEAD~1", None, ({}, {}))
    assert [(p["file"], p["marks"]) for p in found] == [("anki.dart", ["cardsModTime"])]
    assert "+// 21\ufffdC" in found[0]["patch"]


def test_a_tools_links_and_tags_dont_choose_what_is_read(monkeypatch, tmp_path):
    repo, private = tmp_path / "repo", tmp_path / "private.js"
    private.write_text('invoke("addNote"); // private')
    repo.mkdir()

    def git(*args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        command = ["git", *who, *args]
        return subprocess.run(command, cwd=repo, check=True, capture_output=True, text=True).stdout

    git("init", "-q")
    git("config", "uploadpack.allowAnySHA1InWant", "true")
    (repo / "名前.js").write_text('invoke("deckNames");\n')
    git("add", ".")
    git("commit", "-qm", "read")
    read = git("rev-parse", "HEAD").strip()
    (repo / "名前.js").write_text('invoke("deckNames", {all: true});\n')
    (repo / "link.js").symlink_to(private)
    git("add", ".")
    git("commit", "-qm", "latest")
    latest = git("rev-parse", "HEAD").strip()
    module = SimpleNamespace(CLIENT={"repo": repo.as_uri(), "shared_repo": True})
    saved = {"commit": read[:7], "sites": {}}
    monkeypatch.setattr(cc, "github", lambda repo, path="": {"sha": read})
    r = cc.check("made_up", module, tmp_path / "scratch", saved)
    assert not (tmp_path / "scratch/made_up/link.js").is_symlink()
    assert [p["file"] for p in r["pieces"]] == ["名前.js"]
    monkeypatch.setattr(cc, "github", lambda repo, path="": {"sha": latest})
    assert "error" in cc.check("made_up", module, tmp_path / "again", saved)


def two_versions(repo, name, line, attributes=""):
    def git(*args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", *who, *args], cwd=repo, check=True, capture_output=True)

    git("init", "-q")
    (repo / ".gitattributes").write_text(attributes)
    for word in ("one", "two"):
        (repo / name).write_bytes(line.format(word=word).encode())
        git("add", ".")
        git("commit", "-qm", word)


@pytest.mark.parametrize("name", ["with space.js", 'quo"te.js', "back\\slash.js", "名前.js"])
def test_a_change_is_near_its_call_site_whatever_the_file_is_called(tmp_path, name):
    two_versions(tmp_path, name, "const word = '{word}';\n")
    sites = {name: [(1, "addNote")]}
    found = cc.changes(tmp_path, "HEAD~1", None, (sites, sites))
    assert [(p["file"], p["near"]) for p in found] == [(name, ["addNote"])]


@pytest.mark.parametrize("name", ["a\tb.js", "a\rb.js", "a\nb.js", "a\udcffb.js"])
def test_a_file_whose_name_cant_be_shown_stops_the_check(tmp_path, name):
    two_versions(tmp_path, name, "const word = '{word}';\n")
    with pytest.raises(cc.OddName):
        cc.changes(tmp_path, "HEAD~1", None, ({}, {}))


@pytest.mark.parametrize(
    "line, attributes",
    [
        ("allowDuplicate = '{word}'\n", "*.js binary\n"),
        ("// \0\nallowDuplicate = '{word}'\n", ""),
        ("let a; // {word}\u2028allowDuplicate = '{word}'\n", ""),
        ("let a; // {word}\rallowDuplicate = '{word}'\r", ""),
    ],
)
def test_code_cant_hide_a_change_from_the_scan(tmp_path, line, attributes):
    two_versions(tmp_path, "a.js", line, attributes)
    found = cc.changes(tmp_path, "HEAD~1", None, ({}, {}))
    assert [p["marks"] for p in found] == [["request keys"]]


def test_a_declared_file_outside_the_call_sites_folder_is_compared_too():
    sites = {"addNote": [{"at": "src/anki/a.js:1"}, {"at": "src/anki/b.js:1"}]}
    assert cc.scope(sites, ["src/anki/a.js"]) == "src/anki"
    assert cc.scope(sites, ["src/anki/a.js", "src/settings.js"]) is None


def test_another_function_with_an_actions_name_isnt_a_call_site(tmp_path):
    for path in ("src/anki/a.js", "src/other.js"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("it.loadProfile(1);\n")
    saved = {"loadProfile": [{"at": "src/anki/a.js:1"}]}
    sites, _hints = cc.call_sites(tmp_path, saved)
    assert [s["at"] for s in sites["loadProfile"]] == ["src/anki/a.js:1"]
    sites, _hints = cc.call_sites(tmp_path, saved, ["src/other.js"])
    assert [s["at"] for s in sites["loadProfile"]] == ["src/anki/a.js:1", "src/other.js:1"]


@pytest.mark.parametrize("end", ["\r", "\u2028", "\f"])
def test_line_ends_git_doesnt_know_dont_move_a_change_away_from_its_call_site(tmp_path, end):
    before = f"// {end * 55}\n"
    two_versions(tmp_path, "a.js", before + "const all = '{word}';\n\ninvoke('deckNames', all);\n")
    sites, _hints = cc.scan(tmp_path)
    assert sites["deckNames"][0]["at"] == "a.js:4"
    near = cc.site_lines(sites)
    assert [p["near"] for p in cc.changes(tmp_path, "HEAD~1", None, (near, near))] == [
        ["deckNames"]
    ]


def test_a_file_name_cant_take_a_changed_tool_out_of_the_daily_report(tmp_path):
    changed = {"read": "a1", "latest": "b2", "changed": [], "pieces": [1]}
    same = {"read": "a1", "latest": "a1", "changed": [], "marked": []}
    lines = [
        cc.line("changed", {**changed, "marked": ["x: a1 -> b2: no change"]}, ""),
        cc.line("same", same, ""),
        cc.line("elsewhere", {**same, "latest": "b2"}, ""),
    ]
    (tmp_path / "tools.txt").write_text("\n".join(lines) + "\n")
    workflow = (cc.ROOT / ".github/workflows/tools.yml").read_text(encoding="utf-8")
    command = re.search(r"report=\$\((grep .*)\)", workflow)[1]
    ran = subprocess.run(
        ["bash", "-c", command],
        env={**os.environ, "RUNNER_TEMP": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )
    assert ran.stdout.splitlines() == lines[:1]


@pytest.mark.parametrize("listed, outputs", [("", ""), ("7", "num=7\n")])
def test_only_an_issue_that_was_there_is_asked_who_answered(tmp_path, listed, outputs):
    workflow = (cc.ROOT / ".github/workflows/tools.yml").read_text(encoding="utf-8")
    steps = {part.splitlines()[0]: part for part in workflow.split("      - name: ")[1:]}
    script = textwrap.dedent(steps["Open or update the issue"].split("        run: |\n")[1])
    gh = tmp_path / "gh"
    gh.write_text(f'#!/bin/sh\n[ "$1 $2" = "issue list" ] && echo "{listed}"; exit 0\n')
    gh.chmod(0o755)
    (tmp_path / "tools.txt").write_text("easydict: a1 -> b2: 1 action changed\n")
    (tmp_path / "output").touch()
    subprocess.run(
        ["bash", "-e", "-c", script],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_OUTPUT": str(tmp_path / "output"),
            "RUN_URL": "",
        },
        check=True,
    )
    assert (tmp_path / "output").read_text() == outputs
    assert "if: steps.issue.outputs.num\n" in steps["Say which reported tools nobody answered for"]


@pytest.mark.parametrize(
    "answer",
    ['{"verdict": ["no_effect"]}', '{"verdict": {}}', "{" * 9, '{"a":' * 100_000, "-"],
)
def test_an_answer_of_another_shape_is_no_verdict(answer):
    assert rv.parse(answer) is None


def test_actions_of_another_shape_are_no_actions():
    assert rv.parse('{"verdict": "unsure", "actions": 5}')["actions"] == []


@pytest.mark.parametrize("arguments", ["[]", "[" * 100_000, '{"path": "a.js", "from_line": 1e999}'])
def test_a_lookup_of_another_shape_is_answered(tmp_path, arguments):
    (tmp_path / "a.js").write_text("a")
    read = {"name": "read", "arguments": arguments}
    assert rv.look(tmp_path, {"function": read}).startswith("Couldn't")


@pytest.mark.parametrize("pattern", ["a{99999999999999999999}", "(" * 5000 + ")" * 5000, "("])
def test_a_pattern_python_cant_read_is_searched_for_as_text(tmp_path, pattern):
    (tmp_path / "a.js").write_text(pattern)
    search = {"name": "search", "arguments": json.dumps({"pattern": pattern})}
    assert rv.look(tmp_path, {"function": search}).startswith("a.js:1: ")


def test_a_search_that_would_never_end_is_stopped(monkeypatch, tmp_path):
    (tmp_path / "a.js").write_text("a" * 60 + "!")
    monkeypatch.setattr(rv, "SEARCH_SECONDS", 1)
    search = {"name": "search", "arguments": json.dumps({"pattern": "(a+)+$"})}
    assert "took too long" in rv.look(tmp_path, {"function": search})


def test_a_files_name_is_only_ever_a_name():
    r = {"repo": "https://github.com/a/b", "read": "aaa", "latest": "bbb"}
    v = {"file": "x`](u) ![](v).js", "line": 1, "side": "latest"}
    place = "https://github.com/a/b/blob/bbb/x%60%5D%28u%29%20%21%5B%5D%28v%29.js#L1"
    assert rv.link(r, v) == f"[`x'](u) ![](v).js:1`]({place})"


def test_a_tool_gone_closed_source_isnt_compared_and_says_what_was_checked(monkeypatch, tmp_path):
    module = SimpleNamespace(
        CLIENT={"repo": "https://github.com/a/b", "commit": "a1", "closed": "2026-04-20"}
    )
    monkeypatch.setattr(cc, "stars", lambda repo: 5)
    monkeypatch.setattr(cc.subprocess, "run", lambda *a, **k: pytest.fail("it was cloned"))
    r = {"read": "a1", **cc.check("gone", module, tmp_path)}
    assert not cc.needs_reading(r) and r["stars"] == 5
    said = build_site.compared(
        module.CLIENT, {"checked": "2026-12-30", "tools": {"gone": r}}, "gone"
    )
    assert said == {"state": "closed", "date": None, "says": "reviewed at a1"}
    assert build_site.works(module.CLIENT) == "Works in its last open-source code (20 Apr 2026)"
    assert build_site.works({}) == "Works"


def test_a_tool_can_leave_out_other_tools_code():
    skip = rv.clients()["game_sentence_miner"].CLIENT["skip"]
    assert cc.skipped("GSM_Overlay/hachidori/anki-media.js", skip)
    assert not cc.skipped("GameSentenceMiner/anki.py", skip) and not cc.skipped(
        "GSM_Overlay/hachidori/anki-media.js"
    )


def test_the_pins_go_to_one_pull_request(monkeypatch):
    calls, open_pr = [], [""]

    def run(cmd, **kw):
        calls.append(cmd[:3])
        out = open_pr[0] if cmd[:3] == ["gh", "pr", "list"] else "https://github.com/o/r/pull/9"
        return SimpleNamespace(stdout=out + "\n")

    monkeypatch.setattr(rv.subprocess, "run", run)
    assert rv.pull_request("t", "b") == "https://github.com/o/r/pull/9"
    assert calls == [["git", "push", "-q"], ["gh", "pr", "list"], ["gh", "pr", "create"]]
    calls.clear()
    open_pr[0] = "https://github.com/o/r/pull/7"
    assert rv.pull_request("t", "b") == "https://github.com/o/r/pull/7"
    assert calls == [["git", "push", "-q"], ["gh", "pr", "list"], ["gh", "pr", "edit"]]


def test_the_model_answer_is_read_after_any_reasoning():
    answer = 'Thinking {"verdict": "maybe"} ... {"verdict": "reads_changed", "actions": ["notesInfo"], "why": "x"}'
    assert rv.parse(answer) == {"verdict": "reads_changed", "actions": ["notesInfo"], "why": "x"}
    assert rv.parse("no JSON here") is None
    assert rv.parse('{"verdict": "fine"}') is None
    answer = '{"verdict": "no_effect", "actions": [], "why": "Only the value for \'{series}\' and \'{volume}\' changes."}'
    assert rv.parse(answer)["verdict"] == "no_effect" and "{series}" in rv.parse(answer)["why"]


def test_a_big_piece_keeps_its_changed_lines():
    patch = "\n".join([" a", " b", " c", "-old", "+new", " d", " e", " f"])
    assert rv.shrink(patch) == "...\n c\n-old\n+new\n d"


def test_the_declaration_sent_is_the_named_actions():
    module = rv.clients()["anki_mcp_server"]
    text = rv.declaration(module, ["createDeck", "guiFancy"])
    assert 'SENDS["createDeck"] = ([{"deck": str}], ("result", "error"))' in text
    assert (
        "Named near the diff but not declared: guiFancy" in text and 'SENDS["addNote"]' not in text
    )
    assert "none; the actions it declares: addNote, addTags" in rv.declaration(module, [])
    heads = [line.split(":")[0] for line in text.split("\n") if not line.startswith("SENDS")]
    assert heads == [
        "How it sends",
        "Envelope",
        "Notes",
        "Known undeclared actions",
        "Declared entries near the diff",
        "Named near the diff but not declared",
    ]
    assert "Known undeclared actions: none" in text
    hoshi = rv.clients()["hoshi_reader_android"]
    text = rv.declaration(hoshi, ["addNote", "sync"])
    assert (
        "Known undeclared actions: guiBrowse, sync" in text
        and "Named near the diff but not declared: none" in text
    )


def test_each_piece_gets_a_verdict_within_the_context(monkeypatch, tmp_path):
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "qwen")
    module = rv.clients()["anki_mcp_server"]
    asked = []
    monkeypatch.setattr(
        rv,
        "ask",
        lambda messages, tools=None: (
            asked.append(messages)
            or {
                "content": '{"verdict": "no_effect", "actions": [], "why": "UI text"}'
                if len(asked) == 1
                else "hm"
            }
        ),
    )
    packet = {
        "repo": "https://github.com/ankimcp/anki-mcp-server",
        "pieces": [
            {"file": "a.ts", "at": "@@ -1 +1 @@", "marks": ["createDeck"], "patch": "-x\n+y"},
            {"file": "b.ts", "at": "@@ -1 +1 @@", "marks": [cc.NEAR], "patch": "-x\n+y"},
            {"file": "c.ts", "at": "@@ -1 +1 @@", "marks": [cc.NEAR], "patch": "+" + "z" * 200_000},
        ],
    }
    log = tmp_path / "answers.jsonl"
    out = rv.review("anki_mcp_server", module, packet, context=32768, done={}, log=log)
    assert [v["verdict"] for v in out] == ["no_effect", "unsure", "too_large"]
    logged = [json.loads(line) for line in log.read_text().splitlines()]
    assert [x["verdict"] for x in logged] == ["no_effect", "unsure"] and logged[0]["messages"][0][
        "content"
    ] == rv.SYSTEM
    assert 'SENDS["createDeck"]' in asked[0][1]["content"]
    assert len(asked) == 3
    assert out[1]["answer"] == "hm" and "answer" not in out[0]


def test_the_model_can_read_and_search_the_tools_code(monkeypatch, tmp_path):
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "qwen")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/anki.ts").write_text("const a = 1;\ninvoke('addNote', {note});\n")
    (tmp_path / "secret.txt").write_text("outside")
    checkout = tmp_path / "src"

    def call(name, **args):
        return {
            "id": name,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)},
        }

    replies = [
        {
            "content": "",
            "tool_calls": [
                call("search", pattern="addNote"),
                call("read", path="anki.ts", from_line=2),
            ],
        },
        {"content": "", "tool_calls": [call("read", path="../secret.txt")]},
        {"content": '{"verdict": "no_effect", "actions": [], "why": "-"}'},
    ]
    asked = []
    monkeypatch.setattr(
        rv, "ask", lambda messages, tools=None: asked.append(tools) or replies[len(asked) - 1]
    )
    monkeypatch.setattr(rv, "LOOKUPS", 3)
    packet = {
        "repo": "r",
        "pieces": [
            {"file": "anki.ts", "at": "@@ -1 +1 @@", "marks": ["addNote"], "patch": "-x\n+y"}
        ],
    }
    log = tmp_path / "answers.jsonl"
    out = rv.review(
        "anki_mcp_server",
        rv.clients()["anki_mcp_server"],
        packet,
        32768,
        {},
        log=log,
        checkout=checkout,
    )
    assert out[0]["verdict"] == "no_effect" and asked == [
        rv.TOOLS,
        rv.TOOLS,
        None,
    ]
    messages = json.loads(log.read_text())["messages"]
    assert messages[-1] == {"role": "user", "content": rv.ENOUGH}
    looked = [m["content"] for m in messages if m["role"] == "tool"]
    assert looked == [
        "anki.ts:2: invoke('addNote', {note});",
        "2: invoke('addNote', {note});",
        "That path is outside the repository.",
    ]


def test_the_report_puts_what_needs_a_person_first():
    results = {
        "jl": {"error": "the clone took over 10 minutes"},
        "yomitan": {
            "repo": "https://github.com/yomidevs/yomitan",
            "read": "aaa",
            "latest": "bbb",
            "moved": None,
            "changed": [],
            "pieces": [{}],
            "verdicts": [
                {
                    "file": "a.js",
                    "at": "@@ -10,3 +12,5 @@",
                    "line": 12,
                    "side": "latest",
                    "marks": [],
                    "verdict": "new_action",
                    "actions": ["guiBrowse"],
                    "why": "It opens the Browser.",
                }
            ],
        },
        "jiten": {
            "repo": "https://github.com/Sirush/Jiten",
            "read": "ccc",
            "latest": "ddd",
            "moved": "the model found no effect",
            "changed": [],
            "pieces": [],
            "verdicts": [],
        },
    }
    text = rv.report(results, "qwen", committed=True)
    assert text.startswith("**Local AI check** with `qwen`, not reviewed by a person")
    assert "- **jl**: couldn't check: the clone took over 10 minutes" in text
    assert (
        "[`a.js:12`](https://github.com/yomidevs/yomitan/blob/bbb/a.js#L12): **a new action** (`guiBrowse`). "
        "`It opens the Browser.`"
    ) in text
    gone = {
        "file": "b.js",
        "at": "@@ -40,6 +39,0 @@",
        "line": 40,
        "side": "read",
        "verdict": "reads_changed",
    }
    assert (
        rv.link(results["yomitan"], gone)
        == "[`b.js:40`](https://github.com/yomidevs/yomitan/blob/aaa/b.js#L40)"
    )
    assert text.index("For the weekly pull request") < text.index("jiten (")


def slots(*busy, n_ctx=8192):
    return json.dumps([{"id": i, "n_ctx": n_ctx, "is_processing": b} for i, b in enumerate(busy)])


def test_a_busy_model_is_waited_for_on_a_ladder(monkeypatch):
    monkeypatch.setenv("TSUNAGI_LLM_SERVER_URL", "http://llm")
    monkeypatch.setenv("TSUNAGI_LLM_WAIT", "1,2,5")
    answers = iter([slots(True, False), slots(False, True), slots(False, False)])
    monkeypatch.setattr(
        rv, "fetch", lambda url, key=None: next(answers) if url.endswith("/slots") else None
    )
    slept = []
    assert rv.wait_for_model(sleep=slept.append) == 8192
    assert slept == [60, 120]
    monkeypatch.setattr(
        rv, "fetch", lambda url, key=None: slots(True, False, False, False, n_ctx=4096)
    )
    with pytest.raises(rv.Busy, match="the model is in use after 8 minutes"):
        rv.wait_for_model(sleep=slept.append)
    monkeypatch.setenv("TSUNAGI_LLM_FREE_SLOTS", "3")
    assert rv.wait_for_model(sleep=slept.append) == 4096
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: None)
    assert rv.wait_for_model(sleep=slept.append) is None


def test_through_llama_swap_a_model_is_loaded_only_onto_free_gpus(monkeypatch):
    monkeypatch.setenv("TSUNAGI_LLM_SWAP_URL", "http://swap/")
    running = [
        {"model": "qwen38", "state": "ready", "name": "GPU 3 · Qwen3.8 27B, always on"},
        {"model": "tts", "state": "ready", "name": "GPU 3 · TTS"},
    ]
    pages = {
        "http://swap/running": json.dumps({"running": running}),
        "http://swap/v1/models": json.dumps(
            {
                "data": [
                    {"id": "qwen38", "name": "GPU 3 · Qwen3.8 27B, always on"},
                    {"id": "qwen38:code", "name": "GPU 3 · Qwen3.8 27B, always on"},
                    {"id": "qwen38-code", "name": "GPU 2 · Qwen3.8 27B dedicated"},
                    {"id": "deepseek", "name": "GPUs 0-1 · DeepSeek on vLLM"},
                    {"id": "glm", "name": "GPUs 0-1 · GLM"},
                    {"id": "big", "name": "GPUs 0-3 · Something huge"},
                    {"id": "mystery", "name": "No GPUs named"},
                ]
            }
        ),
        "http://swap/upstream/qwen38/slots": slots(True, False),
    }
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: pages.get(url))

    def load(model):
        monkeypatch.setenv("TSUNAGI_LLM_MODEL", model)
        return rv.load()

    assert load("qwen38-code") == (False, None, "")
    assert load("deepseek") == (False, None, "")
    assert load("big") == (True, None, "qwen38, tts are loaded where big would go")
    assert load("mystery")[0] is True
    pages["http://swap/running"] = json.dumps(
        {"running": running + [{"model": "glm", "state": "ready", "name": "GPUs 0-1 · GLM"}]}
    )
    assert load("deepseek") == (True, None, "glm is loaded where deepseek would go")
    assert load("qwen38:code") == (True, 8192, "qwen38 is in use")
    pages["http://swap/upstream/qwen38/slots"] = slots(False, False)
    assert load("qwen38:code") == (False, 8192, "qwen38 is in use")
    pages["http://swap/upstream/glm/metrics"] = (
        '# HELP x\nvllm:num_requests_running{model_name="glm"} 1.0\nvllm:num_requests_waiting{model_name="glm"} 0.0\n'
    )
    assert load("glm") == (True, None, "glm is in use")
    pages["http://swap/running"] = json.dumps(
        {"running": [{"model": "glm", "state": "starting", "name": "GPUs 0-1 · GLM"}]}
    )
    assert load("glm") == (True, None, "glm is starting")


def test_the_run_names_the_model_as_llama_swap_does(monkeypatch):
    monkeypatch.setenv("TSUNAGI_LLM_SWAP_URL", "http://swap")
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "qwen38-code")
    pages = {
        "http://swap/running": json.dumps({"running": []}),
        "http://swap/v1/models": json.dumps(
            {"data": [{"id": "qwen38-code", "name": "GPU 2 · Qwen3.8 27B"}]}
        ),
    }
    monkeypatch.setattr(rv, "fetch", lambda url, key=None: pages.get(url))
    assert rv.describe() == ("GPU 2 · Qwen3.8 27B", "not loaded")
    pages["http://swap/running"] = json.dumps(
        {"running": [{"model": "qwen38-code", "state": "ready"}]}
    )
    assert rv.describe() == ("GPU 2 · Qwen3.8 27B", "ready")
    assert rv.report({}, "qwen38-code", True, "GPU 2 · Qwen3.8 27B").startswith(
        "**Local AI check** with `qwen38-code` (GPU 2 · Qwen3.8 27B), not reviewed"
    )
    monkeypatch.delenv("TSUNAGI_LLM_SWAP_URL")
    assert rv.describe() == (None, None)


def test_an_evaluation_case_is_what_the_person_changed_in_the_declaration():
    before = """CLIENT = {"name": "X", "commit": "aaa"}
ENVELOPE = {"version": 6}
SENDS = {
    "addNote": ([{"note": NOTE}], ("result",)),   # line 12
    "version": ([{}], ("result",)),
}"""
    after = """CLIENT = {"name": "X", "commit": "bbb", "untested": ["guiBrowse"], "files": ["a.ts"]}
ENVELOPE = {"version": 6}
SENDS = {
    "addNote": ([{"note": NOTE}], ("result",)),   # line 14: a comment isn't a change
    "version": ([{}], ("result", "error")),
    "sync": ([{}], ("error",)),
}"""
    (read, old), (latest, new) = ev.parts(before), ev.parts(after)
    assert (read, latest) == ("aaa", "bbb")
    assert sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k)) == [
        "(files)",
        "(untested)",
        "sync",
        "version",
    ]
    assert ev.score({"expected": ["sync"]}, {"moved": True}) == "MISSED"
    assert ev.score({"expected": []}, {"moved": False}) == "false alarm"
    assert ev.score({"expected": []}, {"moved": True}) == "ok"


def test_a_pin_moves_unless_an_action_it_sends_may_have_come_or_gone():
    module = SimpleNamespace(SENDS={"deckNames": ()}, CLIENT={"untested": ["guiBrowse"]})
    quiet = {"verdicts": [{"verdict": "no_effect"}], "pieces": [{}], "changed": []}
    assert rv.movable(quiet, module)
    assert not rv.movable({**quiet, "verdicts": [{"verdict": "unsure"}]}, module)
    assert not rv.movable({**quiet, "pieces": [{}] * (rv.MAX_PIECES + 1)}, module)
    assert rv.movable({**quiet, "changed": [["suspended", "gone"]]}, module)
    assert not rv.movable({**quiet, "changed": [["deckNames", "gone"]]}, module)
    assert not rv.movable({**quiet, "changed": [["findCards", "new"]]}, module)
    assert rv.movable(
        {**quiet, "changed": [["deckNames", "new"], ["guiBrowse", "changed"]]}, module
    )
    assert not rv.movable({**quiet, "changed": [["guiBrowse", "gone"]]}, module)
    assert not rv.movable({**quiet, "files_gone": ["common/anki/anki.ts"]}, module)
    there = ["src/tools/a.ts", "src/toolsets.ts", "src/client.ts"]
    assert cc.gone(["src/client.ts", "src/tools/", "src/tools"], there) == []
    assert cc.gone(["common/anki/anki.ts", "src/tool/"], there) == [
        "common/anki/anki.ts",
        "src/tool/",
    ]


def test_a_model_name_gives_its_gpus():
    assert rv.gpus("GPU 3 · Qwen") == {3} and rv.gpus("GPUs 0-1 · DeepSeek") == {0, 1}
    assert rv.gpus("GPUs 0-2 · DeepSeek IQ3") == {0, 1, 2} and rv.gpus("Whisper") is None


def test_a_run_stopped_by_a_busy_model_resumes_where_it_stopped(monkeypatch):
    module = rv.clients()["anki_mcp_server"]
    pieces = [
        {"file": f"{n}.ts", "at": "@@ -1 +1 @@", "marks": [cc.NEAR], "patch": f"-{n}\n+{n}!"}
        for n in "abc"
    ]
    packet = {"repo": "https://github.com/ankimcp/anki-mcp-server", "pieces": pieces}
    asked, free = [], iter([None, Exception])

    def wait():
        if next(free) is Exception:
            raise rv.Busy("the model was in use for 68 minutes")

    monkeypatch.setattr(rv, "wait_for_model", wait)
    monkeypatch.setattr(
        rv,
        "ask",
        lambda m, tools=None: (
            asked.append(m) or {"content": '{"verdict": "no_effect", "actions": [], "why": "-"}'}
        ),
    )
    done, saves = {}, []
    with pytest.raises(rv.Busy):
        rv.review(
            "anki_mcp_server",
            module,
            packet,
            context=32768,
            done=done,
            saved=lambda: saves.append(len(done)),
        )
    assert len(done) == 1 and len(asked) == 1 and saves == [1]
    monkeypatch.setattr(rv, "wait_for_model", lambda: None)
    out = rv.review("anki_mcp_server", module, packet, context=32768, done=done)
    assert [v["file"] for v in out] == ["a.ts", "b.ts", "c.ts"] and len(asked) == 3


def test_tools_a_stopped_run_left_unsorted_are_handed_over_and_named(monkeypatch, tmp_path):
    names = ["anki_editor", "fushi", "megulit", "subminer"]
    found = {n: rv.clients()[n] for n in names}
    packet = {"latest": "fffffff", "changed": [], "marked": ["a.ts"], "pieces": []}
    pulls = []

    def run(*args, **kw):
        return SimpleNamespace(stdout=rv.BRANCH + "\n")

    def stopped(name, *args):
        if name == "anki_editor":
            return [{"verdict": "no_effect"}]
        raise rv.Busy("nano is loaded where qwen would go after 68 minutes")

    monkeypatch.setenv("TSUNAGI_LLM_URL", "http://model")
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "qwen")
    monkeypatch.setattr(rv, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(rv, "clients", lambda: found)
    monkeypatch.setattr(rv, "check", lambda name, module, scratch: {**packet, "name": name})
    monkeypatch.setattr(rv, "review", stopped)
    monkeypatch.setattr(rv, "bump", lambda *a: None)
    monkeypatch.setattr(rv, "weekly_due", lambda: None)
    monkeypatch.setattr(rv, "open_issue", lambda: 128)
    recheck = {"url": "https://github.com/o/r/pull/9", "branch": "recheck-1", "commit": "fffffff"}
    monkeypatch.setattr(rv, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(rv, "pulls", lambda: {"subminer": [recheck]})
    monkeypatch.setattr(rv, "pull_request", lambda title, body: pulls.append(body) or "url")
    monkeypatch.setattr(rv.subprocess, "run", run)
    held = tmp_path / "held.json"
    monkeypatch.setattr("sys.argv", ["x", "--commit", "--pr", "--post", "--held", str(held)])
    assert rv.main() == 0

    handed = json.loads(held.read_text(encoding="utf-8"))
    assert handed["issue"] == 128
    assert {n: (t["held"], t["sorted"]) for n, t in handed["tools"].items()} == {
        "anki_editor": (False, True),
        "fushi": (True, False),
        "megulit": (True, False),
        "subminer": (True, True),
    }
    assert "doesn't close #128.** Not in it: fushi, megulit, subminer." in pulls[0]
    assert "nano is loaded where qwen would go" in pulls[0] and "Closes #" not in pulls[0]
    report = handed["report"]
    assert handed["post"] and "**Not sorted**: fushi, megulit. nano is loaded" in report
    assert "Nothing needs a person" not in report
    assert "**subminer**: already in https://github.com/o/r/pull/9" in report


def test_the_pins_own_pull_request_holds_no_tool():
    opened = {
        "fushi": [{"url": "u1", "branch": "recheck-fushi"}],
        "jiten": [{"url": "u2", "branch": rv.BRANCH}],
    }
    assert rv.open_rechecks(opened) == {"fushi": "u1"}


def test_a_model_that_does_not_answer_stops_the_run(monkeypatch):
    def refuse(*args, **kw):
        raise ConnectionRefusedError("refused")

    monkeypatch.setenv("TSUNAGI_LLM_URL", "http://model")
    monkeypatch.setenv("TSUNAGI_LLM_MODEL", "qwen")
    monkeypatch.setattr(rv.urllib.request, "urlopen", refuse)
    with pytest.raises(rv.Busy, match=r"qwen didn't answer \(refused\)"):
        rv.ask([])
    monkeypatch.setattr(rv.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(b"<html>"))
    with pytest.raises(rv.Busy, match="qwen didn't answer"):
        rv.ask([])
