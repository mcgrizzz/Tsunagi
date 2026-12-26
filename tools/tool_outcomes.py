#!/usr/bin/env python3
"""
What became of each tested tool whose code changed, decided from what's there:
main, the open pull requests and the issue, not from what a run says it did.
tools/recheck_held.sh and the daily check (.github/workflows/tools.yml) run it.

Each tool is in one state:
    clear      the scan found no change near what it sends: an automated check, no review
    current    main has the revision that was read
    proposed   an open pull request has it
    waiting    for the owner, with the reason
    failed     with the command that tries again

    python tools/tool_outcomes.py start HELD             # the tools to hand to Claude, noted as tried
    python tools/tool_outcomes.py settle HELD --run OUT --status N --left LEFT
    python tools/tool_outcomes.py unanswered REPORT ISSUE  # for the daily check

HELD is what tools/review_tool_changes.py --held wrote. A pull request counts
when it's open, from this repository, and its tests/clients/<name>/client.py
names another commit than main's. That file is read as text, never imported.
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
import time
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
TRIED = Path.home() / ".cache/tsunagi/tool-rechecks.json"
PINS = "tools-recheck"
TRIES = 2
BOT = ("github-actions", "app/github-actions")
OUTCOMES = "tools-outcomes"
UNANSWERED = "tools-unanswered"
LONGEST = 60000
# A daily run came due since, and had two hours: GitHub starts the daily check at any time of day.
OVERDUE = datetime.timedelta(hours=26)


def gh(*args, **kw):
    try:
        return subprocess.run(
            ["gh", *args], cwd=ROOT, capture_output=True, text=True, check=True, **kw
        ).stdout
    except subprocess.CalledProcessError as e:
        if "404" not in e.stderr:
            print(e.stderr.strip(), file=sys.stderr)
        raise


def same(a, b):
    """Whether two commit hashes, short or whole, are the same commit's."""
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def pin(source):
    """CLIENT["commit"] in a declaration's source, or None."""
    try:
        tree = ast.parse(source)
        for node in tree.body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) == "CLIENT":
                return next(
                    v.value
                    for k, v in zip(node.value.keys, node.value.values, strict=True)
                    if k.value == "commit"
                )
    except (SyntaxError, AttributeError, StopIteration):
        pass
    return None


def pin_at(ref, name):
    try:
        return pin(
            gh(
                "api",
                f"repos/{{owner}}/{{repo}}/contents/tests/clients/{name}/client.py?ref={quote(ref)}",
                "-H",
                "Accept: application/vnd.github.raw+json",
            )
        )
    except subprocess.CalledProcessError as e:
        if "404" in e.stderr:
            return None
        raise


def pulls(state="open"):
    """{tool: [{url, number, draft, conflicts, branch, commit}]} for this repository's pull requests that move
    the tool's pin. `closed` gives those closed without merging."""
    fields = "number,url,isDraft,headRefName,headRefOid,isCrossRepository,mergeable,files"
    search = ["--search", "is:unmerged"] if state == "closed" else []
    found, main = {}, {}
    for pr in json.loads(
        gh("pr", "list", "--state", state, *search, "--limit", "100", "--json", fields)
    ):
        if pr["isCrossRepository"]:
            continue
        # A branch just pushed is there before its pull request shows it; a closed one's may be gone.
        ref = pr["headRefName"] if state == "open" else pr["headRefOid"]
        for f in pr["files"]:
            path = re.fullmatch(r"tests/clients/([^/]+)/client\.py", f["path"])
            if not path:
                continue
            name = path[1]
            if name not in main:
                main[name] = pin_at("main", name)
            commit = pin_at(ref, name)
            if commit and not same(commit, main[name]):
                found.setdefault(name, []).append(
                    {
                        "url": pr["url"],
                        "number": pr["number"],
                        "draft": pr["isDraft"],
                        "conflicts": pr["mergeable"] == "CONFLICTING",
                        "branch": pr["headRefName"],
                        "commit": commit,
                    }
                )
    return found


def tried(name, t):
    kept = load(TRIED).get(name, {})
    return kept if same(kept.get("latest"), t.get("latest")) else {}


def load(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def note(name, **kept):
    tries = load(TRIED)
    tries[name] = kept
    TRIED.parent.mkdir(parents=True, exist_ok=True)
    TRIED.with_suffix(".new").write_text(json.dumps(tries, indent=1) + "\n", encoding="utf-8")
    TRIED.with_suffix(".new").replace(TRIED)


def outcome(name, t, main, opened, closed):
    """(state, why) of a tool of HELD's: {read, latest, held, moved, error}."""
    again = f"`tools/tool_checks.sh {name}`"
    if t.get("error"):
        return "failed", f"couldn't check it: {t['error']}. Try again: {again}"
    latest = t["latest"]
    if same(main, latest):
        return "current", f"main is at `{latest}`"
    for pr in opened:
        if same(pr["commit"], latest):
            return "proposed", f"`{latest}` is in {'draft ' * pr['draft']}#{pr['number']}"
    if t.get("scanned"):
        return "clear", f"reviewed at `{t['read']}`, automated check through `{latest}`"
    if t.get("joins"):
        return (
            "waiting",
            f"the model found no effect; it joins the weekly pull request {t['joins']}",
        )
    if not t.get("held"):
        return "failed", f"its pin moved, but no open pull request has it. Try again: {again}"
    ours = [pr for pr in opened if pr["branch"] != PINS]
    if ours:
        pr = ours[0]
        return "waiting", (
            f"#{pr['number']} moves it to `{pr['commit']}` and its code is at `{latest}` now. "
            "Merge or close that one; the next run reads the rest"
        )
    for pr in closed:
        if pr["branch"] != PINS and same(pr["commit"], latest):
            return "waiting", (
                f"#{pr['number']} was closed without merging. It's read again when its code "
                f"changes, or with {again}"
            )
    last = tried(name, t)
    if last.get("left"):
        return "waiting", last["left"]
    if os.environ.get("TSUNAGI_RECHECK") == "0" and not last:
        return "waiting", f"Claude's rechecks are off. Read it with `/recheck-tool {name}`"
    why = last.get("why") or "the recheck didn't finish"
    more = "The next run tries once more, or" if last.get("tries", 0) < TRIES else "Try again:"
    return "failed", f"{why}. {more} {again}"


def outcomes(held, opened):
    closed, found = None, {}
    for name, t in sorted(held["tools"].items()):
        if t.get("held") and closed is None:
            closed = pulls("closed")
        main = None if t.get("error") else pin_at("main", name)
        found[name] = outcome(name, t, main, opened.get(name, []), (closed or {}).get(name, []))
    return found


def start(held):
    """The held tools nothing covers yet, noted as tried before Claude starts, so a run that dies
    counts. One named on the command line is tried again; one in an open pull request never is."""
    if os.environ.get("TSUNAGI_RECHECK") == "0":
        return []
    opened, names = pulls(), []
    for name, (state, _why) in outcomes(held, opened).items():
        t = held["tools"][name]
        if not t.get("held") or state in ("current", "proposed"):
            continue
        if any(pr["branch"] != PINS for pr in opened.get(name, ())):
            continue
        tries = tried(name, t).get("tries", 0)
        if (state == "waiting" or tries >= TRIES) and name not in held.get("asked", ()):
            continue
        note(name, latest=t["latest"], tries=tries + 1)
        names.append(name)
    return names


def ended(run, status):
    """How Claude's run went wrong, or None. A result file that parses isn't a finished run."""
    d = load(run) if run else {}
    if not d:
        return f"Claude stopped without a result (exit {status})"
    if d.get("wrong"):
        return d["wrong"]
    if status or d.get("is_error") or d.get("subtype") != "success":
        return f"Claude stopped early ({d.get('subtype') or 'no result'}, exit {status})"
    return None


def marker(kind, value):
    return f"<!-- {kind}: {json.dumps(value, sort_keys=True)} -->"


def marked(kind, body):
    found = re.search(rf"<!-- {kind}: (.*?) -->", body or "")
    try:
        return json.loads(found[1]) if found else None
    except ValueError:
        return None


def posts(issue):
    """The bot's own words on the issue, oldest first: anyone can comment on it."""
    d = json.loads(gh("issue", "view", str(issue), "--json", "author,body,createdAt,comments"))
    return [
        (when(p["createdAt"]), p["body"])
        for p in [d, *d["comments"]]
        if (p.get("author") or {}).get("login") in BOT
    ]


def when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


def post(issue, body):
    """Through the Tools verdict workflow, so it's the bot's comment and not the owner's."""
    gh(
        "workflow",
        "run",
        "tools-verdict.yml",
        "--json",
        input=json.dumps({"issue": str(issue), "body": body}),
    )


def quoted(text, longest=500):
    """A model's words as inline code: no link, image or mention of theirs works in a comment."""
    words = " ".join(plain(str(text)).split())[:longest]
    return "`" + words.replace("`", "'") + "`"


def plain(text):
    """Without the control characters that could drive a terminal."""
    return "".join(c for c in text if c.isprintable() or c in "\n\t")


def settle(held, run=None, status=0, left=None):
    wrong = ended(run, status) if run else "Claude never started"
    reasons = load(left) if left else {}
    for name in held.get("started", ()):
        last = tried(name, held["tools"][name])
        if reasons.get(name):
            last["left"] = quoted(reasons[name])
        else:
            last["why"] = wrong or "Claude gave neither a pull request nor a reason"
        note(name, **last)
    found = outcomes(held, pulls())
    if any(s == "failed" and held["tools"][n].get("moved") for n, (s, _why) in found.items()):
        time.sleep(20)  # GitHub lists a pull request's files a little after a push
        found = outcomes(held, pulls())
    text = held["report"].rstrip() + "\n"
    if found:
        text += "\n**Where each changed tool is now**\n\n"
        text += "".join(f"- **{name}**: {state}. {why}.\n" for name, (state, why) in found.items())
    print(text)
    if held.get("post") and found:
        tell(held, found, text)
    return 1 if any(state == "failed" for state, _why in found.values()) else 0


def tell(held, found, text):
    issue = held.get("issue")
    if not issue:
        print("No open issue to post on; the report is above.")
        return
    mark = {
        name: [state, held["tools"][name].get("latest"), digest(why)]
        for name, (state, why) in found.items()
    }
    said = [m for _when, body in posts(issue) if (m := marked(OUTCOMES, body))]
    if said and said[-1] == mark:
        print(f"#{issue} already says this.")
        return
    # The models' words are in it: they can't notify anyone, or pass for the marker read back above.
    quiet = text[:LONGEST].replace("<!--", "&lt;!--").replace("@", "@\u200b")
    post(issue, quiet + "\n" + marker(OUTCOMES, mark))
    print(f"Handed to the Tools verdict workflow for #{issue}.")


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def reported(text):
    """{tool: its line} in the daily check's report."""
    return {m[1]: m[0] for m in re.finditer(r"^(\w+): (?:\w+ -> |couldn't check ).+$", text, re.M)}


def answers(name, since, latest, body):
    """Whether this post says what the tool waits for: said since, or of the same revision."""
    state, revision = (marked(OUTCOMES, body) or {}).get(name, ["", None])[:2]
    return state in ("waiting", "failed") and (since or same(revision, latest))


def unanswered(report, issue, now=None):
    """The daily check's comment on tools it reported over a day ago, still changed, with
    no pull request and no answer from the local check since. Empty when there are none, or when
    it already said so of this same change."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    said = posts(issue)
    late = {}
    opened = None
    for name, line in reported(report).items():
        times = [
            at for at, body in said if "tools-report:" in body and reported(body).get(name) == line
        ]
        if not times or now - min(times) < OVERDUE:
            continue
        latest = re.search(r"-> (\w+)", line)
        if any(answers(name, at > min(times), latest and latest[1], body) for at, body in said):
            continue
        if any((marked(UNANSWERED, body) or {}).get(name) == digest(line) for _at, body in said):
            continue
        opened = pulls() if opened is None else opened
        if name not in opened:
            late[name] = digest(line)
    if not late:
        return ""
    names = " ".join(late)
    return (
        f"Reported over a day ago, with no pull request or answer since: {', '.join(late)}. The check on "
        f"the owner's computer didn't run or didn't finish. Try again: `tools/tool_checks.sh {names}`, "
        f"or `/recheck-tool {names}`.\n\n{marker(UNANSWERED, late)}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1].replace("\n", " "))
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("start", "settle"):
        commands.add_parser(name).add_argument("held", type=Path)
    settling = commands.choices["settle"]
    settling.add_argument("--run", type=Path, help="Claude's result file")
    settling.add_argument("--status", type=int, default=0, help="Claude's exit code")
    settling.add_argument("--left", type=Path, help="its reasons for the tools it left out")
    late = commands.add_parser("unanswered")
    late.add_argument("report", type=Path)
    late.add_argument("issue")
    args = parser.parse_args()
    if args.command == "unanswered":
        print(unanswered(args.report.read_text(encoding="utf-8"), args.issue), end="")
        return 0
    held = json.loads(args.held.read_text(encoding="utf-8"))
    if args.command == "settle":
        return settle(held, args.run, args.status, args.left)
    held["started"] = start(held)
    args.held.write_text(json.dumps(held, indent=1) + "\n", encoding="utf-8")
    print(" ".join(held["started"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
