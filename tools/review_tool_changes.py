#!/usr/bin/env python3
"""
The local AI check of the tested tools' changed code: each changed piece
near what a tool sends (tools/check_clients.py) goes to a local model with
the tool's declaration for the actions it names, and the model sorts it:
no effect, a request or what it reads changed, a new action, Tsunagi API
calls, AnkiConnect v1 calls, or unsure. The model only sorts; a person (or /recheck-tool) reads
anything that isn't "no effect", and merges the pin bumps.

    python tools/review_tool_changes.py                 # every tool; prints the report
    python tools/review_tool_changes.py yomitan --again # one tool, asking the model again
    python tools/review_tool_changes.py --commit --post # what tools/tool_checks.sh runs

The model is any OpenAI-compatible chat API, such as Open WebUI's:
TSUNAGI_LLM_URL (its chat completions URL, such as
http://172.26.64.1:8080/api/chat/completions from WSL), TSUNAGI_LLM_MODEL,
TSUNAGI_LLM_KEY and TSUNAGI_LLM_CONTEXT (the model's context in tokens,
default 32768: a piece and its declaration are cut to fit, or left to a
person when they can't). TSUNAGI_LLM_EXTRA, a JSON object, is added to each
request: {"chat_template_kwargs": {"enable_thinking": false}} turns a Qwen
model's thinking off on llama.cpp or vLLM.

It doesn't interrupt you. With TSUNAGI_LLM_SWAP_URL (llama-swap), each
request first asks what's loaded. A loaded model (a variant, name:variant, is
its model's) is asked when it isn't busy. A model not loaded is asked for only
when nothing is loaded on its GPUs, so loading it swaps nothing out; the GPUs
come from llama-swap's model names ("GPU 2 · ...", "GPUs 0-1 · ...") and a
name without them counts as every GPU. With
TSUNAGI_LLM_SERVER_URL instead, the model's own server is asked. Busy is
llama.cpp's /slots generating (fewer than TSUNAGI_LLM_FREE_SLOTS idle, default
all; TSUNAGI_LLM_SLOTS_KEY if it has a key) or vLLM's /metrics showing a
request running or waiting. It checks again after each step of
TSUNAGI_LLM_WAIT (minutes, default 1,2,5,10,20,30); still busy after the last,
the run stops asking and the next run continues from the last piece sorted.
A llama.cpp slot's own context caps TSUNAGI_LLM_CONTEXT.

--commit moves the pin of each tool whose new code changed nothing it sends
(nothing marked, or every piece "no effect") on the current branch, which
must be tools-recheck, in one commit; --pr then pushes that branch (each run
rebuilds it from main, so by force) and opens its pull request, or updates
the one open, for the owner to merge. A run that moves no pin pushes nothing.
--post hands the report to the Tools
verdict workflow (.github/workflows/tools-verdict.yml), which posts it on the
open "A tested tool's code changed" issue as github-actions[bot]. A tool's
verdicts are kept per commit pair in ~/.cache/tsunagi/tool-checks.json, so
the same change is neither asked nor posted twice.
"""
import argparse
import ast
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from clients.support import clients  # noqa: E402

from tools.check_clients import check, needs_reading  # noqa: E402
from tools.scan_client import commit, scan  # noqa: E402

STATE = Path.home() / ".cache/tsunagi/tool-checks.json"
BRANCH = "tools-recheck"
ISSUE = "A tested tool's code changed"
MAX_PIECES = 40      # more than this is a rewrite: a person reads it
ANSWER_TOKENS = 1500
VERDICTS = {
    "no_effect": "no effect",
    "request_changed": "a request changed",
    "reads_changed": "what it reads changed",
    "new_action": "a new action",
    "tsunagi_api": "Tsunagi API calls",
    "ankiconnect_v1": "AnkiConnect v1 calls",
    "unsure": "unsure",
    "too_large": "too large for the model",
}
SYSTEM = """You check changes in the code of a tool that talks to Anki through AnkiConnect, the Anki add-on that answers JSON requests such as {"action": "addNote", "version": 6, "params": {...}} on http://127.0.0.1:8765. Tsunagi is an Anki add-on that answers the same requests, and has its own API with paths under /v1/. For each tool we keep a declaration: each action the tool sends, the exact shapes of the params it sends (str and int stand for any value of that type), and the parts of the answer it reads (such as "result[*].noteId" or "error").

You get one changed piece of the tool's code, as a unified diff (lines starting with - were removed, + added), and the declaration's entries for the actions involved. Decide what the change does to the tool's requests to Anki. Answer with one JSON object and nothing else:
{"verdict": "...", "actions": ["..."], "why": "..."}

verdict is one of:
- "no_effect": the requests the tool sends, their params, when it sends them and how it uses the answers stay the same (UI text, logging, settings screens, refactors that send the same requests, unrelated code). Other values in the same params, such as which word, entry or field text it sends, are no effect; so is sending the same request at other times, more often or less (a new guard, a retry, a setting that skips it).
- "request_changed": an action in the declaration is now sent with other params (a key added, dropped or of another type), or another envelope (version, key, headers).
- "reads_changed": the tool reads other parts of an answer, or handles an answer or an error differently.
- "new_action": the tool now sends an AnkiConnect action the declaration doesn't list.
- "tsunagi_api": the tool adds or changes requests to Tsunagi's own API (paths under /v1/).
- "ankiconnect_v1": the tool adds or changes requests to AnkiConnect's JSON-RPC API (POST /api/v1, dotted methods such as notes.create), which Tsunagi doesn't serve; say whether the tool falls back when it's missing.
- "unsure": this piece alone doesn't tell.
actions: the AnkiConnect actions the change concerns, possibly none. why: one or two sentences naming the lines that decided it."""


def tokens(text):
    """A cautious token count for code: about 3 characters a token."""
    return len(text) // 3 + 1


def declaration(name, module, actions):
    """The declaration's entries for these actions (all its action names when
    none are named), with how the tool sends, as text for the model."""
    source = (ROOT / "tests/clients" / name / "client.py").read_text(encoding="utf-8")
    entries = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "SENDS" for t in node.targets):
            for key, value in zip(node.value.keys, node.value.values):
                if isinstance(key, ast.Constant):
                    entries[key.value] = ast.get_source_segment(source, value)
    head = [f"How it sends: {module.CLIENT.get('uses', '')}", f"Envelope: {module.ENVELOPE}"]
    if module.CLIENT.get("notes"):
        head.append(f"Notes: {module.CLIENT['notes']}")
    named = [a for a in actions if a in entries]
    if not named:
        return "\n".join(head + [f"Actions it sends: {', '.join(sorted(entries))}"])
    unknown = sorted(set(actions) - set(entries))
    lines = head + [f'SENDS["{a}"] = {entries[a]}' for a in named]
    if unknown:
        lines.append(f"Not in its declaration: {', '.join(unknown)}")
    return "\n".join(lines)


def shrink(patch):
    """A piece's changed lines with one line around each, for a piece too big to send whole."""
    lines = patch.split("\n")
    keep = {j for i, line in enumerate(lines) if line[:1] in "+-" for j in (i - 1, i, i + 1)}
    out, last = [], -2
    for i in sorted(k for k in keep if 0 <= k < len(lines)):
        if i != last + 1:
            out.append("...")
        out.append(lines[i])
        last = i
    return "\n".join(out)


def parse(answer):
    """The model's verdict object: the last one in its answer, after any
    reasoning. Read as JSON from each "{", so braces inside its text (a
    template's {series}) are fine."""
    decoder, found = json.JSONDecoder(), None
    for start in (i for i, c in enumerate(answer) if c == "{"):
        try:
            v, _ = decoder.raw_decode(answer, start)
        except ValueError:
            continue
        if isinstance(v, dict) and v.get("verdict") in VERDICTS:
            found = {"verdict": v["verdict"], "actions": [a for a in v.get("actions") or [] if isinstance(a, str)],
                     "why": str(v.get("why", ""))}
    return found


def ask(messages):
    """One answer from the model."""
    body = json.dumps({"model": os.environ["TSUNAGI_LLM_MODEL"], "messages": messages, "temperature": 0,
                       "stream": False, **json.loads(os.environ.get("TSUNAGI_LLM_EXTRA") or "{}")}).encode()
    request = urllib.request.Request(os.environ["TSUNAGI_LLM_URL"], data=body,
                                     headers={"Content-Type": "application/json"})
    if os.environ.get("TSUNAGI_LLM_KEY"):
        request.add_header("Authorization", f"Bearer {os.environ['TSUNAGI_LLM_KEY']}")
    with urllib.request.urlopen(request, timeout=900) as response:
        message = json.load(response)["choices"][0]["message"]
    # A thinking model that answers inside its reasoning leaves the content empty.
    return (message.get("content") or "").strip() or message.get("reasoning_content") or ""


class Busy(Exception):
    """The model stayed in use through every wait."""


def fetch(url, key=None):
    """A GET's body, or None when nothing answers."""
    request = urllib.request.Request(url)
    if key:
        request.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.read().decode("utf-8", "replace")
    except OSError:
        return None


def server_load(base):
    """(busy, a slot's context) for one model server: llama.cpp's /slots, else
    vLLM's /metrics (context unknown); None when it says neither."""
    text = fetch(base + "/slots", os.environ.get("TSUNAGI_LLM_SLOTS_KEY"))
    try:
        found = json.loads(text) if text else None
    except ValueError:
        found = None
    if isinstance(found, list):
        idle = sum(not (s.get("is_processing") or s.get("state") == 1) for s in found)
        need = int(os.environ.get("TSUNAGI_LLM_FREE_SLOTS") or len(found))
        return idle < need, min((s["n_ctx"] for s in found if s.get("n_ctx")), default=None)
    text = fetch(base + "/metrics") or ""
    counts = re.findall(r"^vllm:num_requests_(?:running|waiting)(?:\{[^}]*\})? (\S+)$", text, re.M)
    return (sum(float(n) for n in counts) > 0, None) if counts else None


def gpus(name):
    """The GPUs a llama-swap model's name gives ("GPU 2 · ...", "GPUs 0-1 · ..."); None when it doesn't."""
    found = re.match(r"GPUs? ([\d,\- ]+?)\s*·", name or "")
    if not found:
        return None
    out = set()
    for part in found.group(1).replace(" ", "").split(","):
        first, _, last = part.partition("-")
        out.update(range(int(first), int(last or first) + 1))
    return out


def load():
    """(busy, a slot's context, why) for the model, or None when it can't be told."""
    swap = os.environ.get("TSUNAGI_LLM_SWAP_URL", "").rstrip("/")
    if not swap:
        server = os.environ.get("TSUNAGI_LLM_SERVER_URL", "").rstrip("/")
        found = server_load(server) if server else None
        return found and (*found, "the model is in use")
    try:
        running = {m["model"]: m for m in json.loads(fetch(swap + "/running") or "")["running"]}
        names = {m["id"]: m.get("name") for m in json.loads(fetch(swap + "/v1/models") or "")["data"]}
    except (ValueError, KeyError, TypeError):
        return None
    wanted = os.environ["TSUNAGI_LLM_MODEL"]
    model = wanted.split(":")[0]   # llama-swap's variants run on their model's server
    if model in running:
        if running[model].get("state") != "ready":
            return True, None, f"{model} is {running[model].get('state')}"
        found = server_load(f"{swap}/upstream/{model}")
        return found and (*found, f"{model} is in use")
    # Not loaded: only onto free GPUs, so loading it swaps nothing out.
    want = gpus(names.get(wanted) or names.get(model))
    taken = sorted(m for m, r in running.items()
                   if want is None or gpus(r.get("name")) is None or gpus(r.get("name")) & want)
    if taken:
        return True, None, f"{', '.join(taken)} {'is' if len(taken) == 1 else 'are'} loaded where {model} would go"
    return False, None, ""


def wait_for_model(sleep=time.sleep):
    """Wait while the model is busy, or its GPUs taken when it isn't loaded,
    checking again after each step of TSUNAGI_LLM_WAIT; then a slot's context,
    or None. Busy when it still is after the last; when nothing says, the
    model is asked anyway."""
    ladder = [float(m) for m in os.environ.get("TSUNAGI_LLM_WAIT", "1,2,5,10,20,30").split(",") if m.strip()]
    why = ""
    for minutes in [0.0] + ladder:
        if minutes:
            print(f"  {why}; checking again in {minutes:g} min", flush=True)
            sleep(minutes * 60)
        now = load()
        if now is None:
            return None
        busy, context, why = now
        if not busy:
            return context
    raise Busy(f"{why} after {sum(ladder):g} minutes")


def piece_key(piece):
    return hashlib.sha256(f"{piece['file']}\n{piece['at']}\n{piece['patch']}".encode()).hexdigest()[:16]


def review(name, module, packet, context, done, saved=lambda: None):
    """A verdict per changed piece: {file, at, marks, verdict, actions, why}.
    `done` holds the verdicts already given, by piece, and takes each new one
    as it comes, then `saved` is called: a run stopped by a busy model (Busy)
    or by hand loses none."""
    out = []
    for piece in packet["pieces"][:MAX_PIECES]:
        key = piece_key(piece)
        if key in done:
            out.append(done[key])
            continue
        slot = wait_for_model()
        context = min(context, slot) if slot else context
        # The actions it names, then those called near it: their declared requests go with it.
        named = [m for m in piece["marks"] if re.fullmatch(r"[a-z][A-Za-z]+", m)]   # not the other marks
        actions = named + [a for a in piece.get("near", ()) if a not in named]
        intro = (f"Tool: {name} ({module.CLIENT.get('about', '')}), {packet['repo']}\n\n"
                 f"Declaration:\n{declaration(name, module, actions)}\n\n"
                 f"Changed piece: {piece['file']} {piece['at']}\n")
        room = context - ANSWER_TOKENS - tokens(SYSTEM) - tokens(intro)
        patch = piece["patch"] if tokens(piece["patch"]) <= room else shrink(piece["patch"])
        base = {k: piece[k] for k in ("file", "at", "line", "side", "marks") if k in piece}
        if tokens(patch) > room:
            out.append(done.setdefault(key, {**base, "verdict": "too_large", "actions": actions,
                       "why": f"about {tokens(patch)} tokens of changed lines; the model has room for {room}"}))
            saved()
            continue
        messages = [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"{intro}```diff\n{patch}\n```"}]
        verdict, answer = None, ""
        for _ in range(2):
            answer = ask(messages)
            verdict = parse(answer)
            if verdict:
                break
            messages += [{"role": "assistant", "content": answer},
                         {"role": "user", "content": "Answer with the JSON object only."}]
        found = verdict or {"verdict": "unsure", "actions": actions, "why": "the model's answer had no verdict"}
        if found["verdict"] == "unsure":
            found = {**found, "answer": answer[-1500:]}   # kept to check how it was read
        out.append(done.setdefault(key, {**base, **found}))
        saved()
        print(f"  {piece['file']} {piece['at'][:30]}: {out[-1]['verdict']}", flush=True)
    return out


def bump(name, module, checkout, latest):
    """Move a tool's pin to the latest commit: its declaration's commit and date, and its sites."""
    path = ROOT / "tests/clients" / name / "client.py"
    text = path.read_text(encoding="utf-8")
    text = text.replace(f'"commit": "{module.CLIENT["commit"]}"', f'"commit": "{latest}"', 1)
    text = re.sub(r'"read": "\d{4}-\d{2}-\d{2}"', f'"read": "{datetime.date.today().isoformat()}"', text, count=1)
    path.write_text(text, encoding="utf-8")
    # The same files the check reads (its call sites' folder, for some tools): the sites it compares stay its own.
    sites, hints = scan(checkout, module.CLIENT.get("skip", ()))
    (ROOT / "tests/clients" / name / "sites.json").write_text(
        json.dumps({"commit": commit(checkout), "sites": sites, "hints": hints}, indent=1, sort_keys=True) + "\n",
        encoding="utf-8")


def link(r, v):
    """Where a piece's first changed line is, at the commit it's in."""
    if "line" not in v:
        return f"`{v['file']}`"
    commit = r["read"] if v["side"] == "read" else r["latest"]
    return f"[`{v['file']}:{v['line']}`]({r['repo']}/blob/{commit}/{v['file']}#L{v['line']})"


def report(results, model, committed):
    """The issue comment: each tool needing a person first, then the pins moved (or to move)."""
    lines = [f"**Local AI check** with `{model}`, not reviewed by a person "
             "(`tools/review_tool_changes.py`). Read anything that isn't *no effect*, or run `/recheck-tool`.", ""]
    moved = []
    for name, r in results.items():
        if "error" in r:
            lines.append(f"- **{name}**: couldn't check: {r['error']}")
            continue
        compare = f"{r['repo']}/compare/{r['read']}...{r['latest']}"
        if r["moved"]:
            moved.append(f"{name} ([{r['read']}...{r['latest']}]({compare})): {r['moved']}")
            continue
        counts = {}
        for v in r["verdicts"]:
            counts[v["verdict"]] = counts.get(v["verdict"], 0) + 1
        summary = ", ".join(f"{n} {VERDICTS[k]}" for k, n in counts.items())
        lines.append(f"- **{name}** ([{r['read']}...{r['latest']}]({compare})): {summary or 'no pieces read'}")
        if r["changed"]:
            lines.append(f"  - call sites: {', '.join(f'`{a}` ({s})' for a, s in r['changed'])}")
        if len(r["pieces"]) > MAX_PIECES:
            lines.append(f"  - {len(r['pieces'])} changed pieces; the first {MAX_PIECES} were read: a person reads the rest")
        for v in r["verdicts"]:
            if v["verdict"] != "no_effect":
                acts = f" ({', '.join(f'`{a}`' for a in v['actions'])})" if v["actions"] else ""
                lines.append(f"  - {link(r, v)}: **{VERDICTS[v['verdict']]}**{acts}. {v['why']}")
    if len(lines) == 2:
        lines.append("Nothing needs a person.")
    if moved:
        head = f"Pins moved on the local `{BRANCH}` branch, to merge:" if committed else "Pins that can move (`--commit`):"
        lines += ["", head] + [f"- {m}" for m in moved]
    return "\n".join(lines) + "\n"


def pull_request(title, body):
    """Push the branch and open its pull request, or update the one open; its link."""
    run = dict(cwd=ROOT, capture_output=True, text=True, check=True)
    subprocess.run(["git", "push", "-q", "-f", "origin", BRANCH], **run)
    found = subprocess.run(["gh", "pr", "list", "--head", BRANCH, "--state", "open", "--json", "url",
                            "--jq", ".[0].url"], **run).stdout.strip()
    if found:
        subprocess.run(["gh", "pr", "edit", found, "--title", title, "--body", body], **run)
        return found
    return subprocess.run(["gh", "pr", "create", "--base", "main", "--head", BRANCH, "--title", title,
                           "--body", body], **run).stdout.strip()


def open_issue():
    found = subprocess.run(["gh", "issue", "list", "--label", "weekly", "--state", "open", "--json", "number,title"],
                           cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return next((i["number"] for i in json.loads(found) if i["title"] == ISSUE), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1].replace("\n", " "))
    parser.add_argument("names", nargs="*", help="tools to check (tests/clients folder names); all when none")
    parser.add_argument("--again", action="store_true", help="ask the model again about changes already sorted")
    parser.add_argument("--commit", action="store_true", help=f"move unaffected tools' pins, on branch {BRANCH}")
    parser.add_argument("--post", action="store_true", help="post the report on the open issue, as the bot")
    parser.add_argument("--pr", action="store_true", help="with --commit: push the branch and open or update its PR")
    args = parser.parse_args()
    for var in ("TSUNAGI_LLM_URL", "TSUNAGI_LLM_MODEL"):
        if not os.environ.get(var):
            parser.error(f"{var} isn't set")
    context = int(os.environ.get("TSUNAGI_LLM_CONTEXT", "32768"))
    if args.pr and not args.commit:
        parser.error("--pr pushes the pins --commit moves")
    if args.commit:
        branch = subprocess.run(["git", "-C", str(ROOT), "branch", "--show-current"],
                                capture_output=True, text=True).stdout.strip()
        if branch != BRANCH:
            parser.error(f"--commit works on the {BRANCH} branch, not {branch or 'a detached HEAD'}")
    found = clients()
    unknown = sorted(set(args.names) - set(found))
    if unknown:
        parser.error(f"no such tool: {', '.join(unknown)}")
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}

    def save():
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, indent=1) + "\n", encoding="utf-8")
    results, busy = {}, None
    with tempfile.TemporaryDirectory() as scratch:
        for name in args.names or sorted(found):
            module = found[name]
            r = {"repo": module.CLIENT["repo"], "read": module.CLIENT["commit"], "moved": None,
                 **check(name, module, scratch)}
            if "error" in r:
                results[name] = r
                continue
            if r["latest"].startswith(r["read"]) or r["read"].startswith(r["latest"]):
                continue   # still at the commit read
            print(f"{name}: {r['read']} -> {r['latest']}", flush=True)
            kept = state.get(name, {})
            same = kept.get("read") == r["read"] and kept.get("latest") == r["latest"] and not args.again
            if not needs_reading(r):
                r["verdicts"] = []
            elif same and "verdicts" in kept:
                r["verdicts"] = kept["verdicts"]
            elif busy:
                continue   # the model is in use: the next run sorts it
            else:
                state[name] = {"read": r["read"], "latest": r["latest"], "done": kept.get("done", {}) if same else {}}
                try:
                    r["verdicts"] = review(name, module, r, context, state[name]["done"], save)
                except Busy as e:
                    busy = e
                    print(f"{name}: {e}; the next run continues from here", flush=True)
                    continue
            state[name] = {"read": r["read"], "latest": r["latest"], "verdicts": r["verdicts"]}
            calm = all(v["verdict"] == "no_effect" for v in r["verdicts"]) and len(r["pieces"]) <= MAX_PIECES
            if calm and not any(s in ("new", "gone") for _, s in r["changed"]):
                r["moved"] = "nothing it sends changed" if not r["verdicts"] else "the model found no effect"
                if args.commit:
                    bump(name, module, Path(scratch) / name, r["latest"])
            results[name] = r
    text = report(results, os.environ["TSUNAGI_LLM_MODEL"], args.commit) if results else "Every tool matches the code that was read.\n"
    if busy:
        text += f"\nStopped early: {busy}; the next run continues.\n"
    print("\n" + text)
    moved = sorted(n for n, r in results.items() if r["moved"])
    if args.commit and moved:
        subprocess.run([sys.executable, str(ROOT / "tools/compatible_clients.py")], cwd=ROOT, check=True)
        subprocess.run(["git", "-C", str(ROOT), "add", "tests/clients", "docs/compatible_clients.md"], check=True)
        message = (f"Tested tools (automatic): {', '.join(moved)} moved to {'its' if len(moved) == 1 else 'their'} "
                   "latest code\n\n"
                   + "\n".join(f"{n}: {results[n]['read']} -> {results[n]['latest']}, {results[n]['moved']}" for n in moved))
        subprocess.run(["git", "-C", str(ROOT), "commit", "-q", "-m", message], check=True)
        if args.pr:
            issue = open_issue()
            # Every tool the check found changed moves (a whole run, not stopped early): merging it closes the issue.
            whole = issue and not busy and not args.names and all(r["moved"] for r in results.values())
            url = pull_request(
                f"Tested tools: {len(moved)} tool{'s' if len(moved) > 1 else ''} moved to "
                f"{'its' if len(moved) == 1 else 'their'} latest code (automatic)",
                message.split("\n\n", 1)[1] + "\n\nFrom the local AI check (`tools/tool_checks.sh`, model "
                f"`{os.environ['TSUNAGI_LLM_MODEL']}`){f' on #{issue}' if issue else ''}. \"Nothing it sends "
                "changed\": the daily check found no changed code near what the tool sends. \"The model found no "
                "effect\": the model sorted each changed piece as changing neither a request's shape nor what's "
                "read of the answer." + (f"\n\nCloses #{issue}: it moves every tool the check found changed." if whole
                                         else ""))
            print(f"Pins: {url}")
            text += f"\nPull request with the pins: {url}\n"
    # Posted when the model read something or a tool couldn't be checked, and not twice.
    digest = hashlib.sha256(text.encode()).hexdigest()
    worth = any("error" in r or r["verdicts"] for r in results.values()) and not busy   # not half a report
    if args.post and worth and state.get("_posted") != digest:
        issue = open_issue()
        if issue is None:
            print("No open issue to post on; the report is above.")
        else:
            inputs = json.dumps({"issue": str(issue), "body": text[:60000]})
            subprocess.run(["gh", "workflow", "run", "tools-verdict.yml", "--json"], input=inputs, text=True,
                           cwd=ROOT, check=True)
            print(f"Handed to the Tools verdict workflow for #{issue}.")
            state["_posted"] = digest
    save()
    return 0


if __name__ == "__main__":
    sys.exit(main())
