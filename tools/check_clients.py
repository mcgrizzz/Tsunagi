#!/usr/bin/env python3
"""
Compare each tested tool's latest code with the commit its declaration was
read at (tests/clients/<name>/sites.json): which actions' call sites changed,
appeared or went since, and which changed code is near what it sends to Anki
(`marks`): code naming an action, port 8765, AnkiConnect's v1 API, Tsunagi,
one of AnkiConnect's request keys (deckName, duplicateScope...) or building a
request envelope (action and version), anywhere; and code within NEARBY lines
of a call site (then or now), so a request built beside its call shows too.
Comment-only changes don't count; indentation does (Python). The daily check (.github/workflows/tools.yml) runs
it; a change is a report for the owner, who decides whether to recheck the
tool (tools/scan_client.py, tools/review_tool_changes.py, /recheck-tool).

    python tools/check_clients.py                # every tool
    python tools/check_clients.py yomitan jl     # some
    python tools/check_clients.py --save website/data/tools-check.json
    python tools/check_clients.py --packets DIR  # each changed tool's marked code, as JSON

Each tool's default branch and the commit read are fetched shallow into a
temporary folder and only read as text, never run. A tool whose call sites
all sit two or more folders deep in one place (a monorepo, such as
raycast/extensions) gets only that folder. Exits 1 when any tool changed
near its Anki code or couldn't be cloned; a tool whose code changed only
elsewhere says "nothing it sends changed".

It also records each tool's GitHub stars, which the site sorts tools by
(none for a tool whose CLIENT says shared_repo: its repo's stars aren't the tool's). GH_TOKEN or
GITHUB_TOKEN, when set, raises GitHub's limit of 60 requests an hour.
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from clients.support import clients  # noqa: E402

from tools.scan_client import (  # noqa: E402
    COMMON,
    commit,
    compare,
    named_pattern,
    scan,
    skipped,
)

# Changed code that mentions these is near what a tool sends, whatever file it's in.
MARKERS = {
    "port 8765": re.compile(r"8765"),
    "AnkiConnect": re.compile(r"anki[-_ ]?connect", re.I),
    "Tsunagi": re.compile(r"tsunagi", re.I),
    # AnkiConnect's JSON-RPC API (2026-10): its path and its discovery call.
    "AnkiConnect v1": re.compile(r"""["'`/]api/v1\b|api\.describe"""),
    # Request keys no other API uses: a note or its options built away from the call.
    "request keys": re.compile(
        r"\b(deckName|modelName|duplicateScope|duplicateScopeOptions|allowDuplicate"
        r"|checkChildren|checkAllModels|deleteExisting)\b"
    ),
}
# A request envelope (a helper's {action, version, params}), the action named or not.
ENVELOPE = (
    re.compile(r"""\baction["'`]?\s*[:=,]"""),
    re.compile(r"""\bversion["'`]?\s*[:=]\s*\d"""),
)
WEAK = {"AnkiConnect"}  # the word alone: UI text, docs, package descriptions
NEAR = "near a call site"
NEARBY = 40  # lines from a call site that count as its code: a request built before it
HUNK_LINES = 300  # a packet keeps this many lines of one changed piece
AROUND = 8  # lines kept around each marked line of a longer piece
# A changed line that's only a comment (most languages the tools use) or blank.
COMMENT = re.compile(r"\s*(//|#|/\*|\*|--|<!--|;)|\s*$")


def folder(sites):
    """The one folder, two or more deep, that holds every call site; None for the whole repo."""
    paths = [
        site["at"].rpartition(":")[0].split("/")[:-1] for found in sites.values() for site in found
    ]
    common = os.path.commonprefix(paths) if paths else []
    return "/".join(common) if len(common) >= 2 else None


def github(repo, path=""):
    """GitHub's answer about a repo (path under it); None when it isn't on GitHub or GitHub doesn't answer."""
    if not repo.startswith("https://github.com/"):
        return None
    request = urllib.request.Request(
        "https://api.github.com/repos/" + repo.removeprefix("https://github.com/") + path,
        headers={"Accept": "application/vnd.github+json"},
    )
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def stars(repo):
    """The repo's GitHub stars; None when GitHub doesn't say."""
    return (github(repo) or {}).get("stargazers_count")


def hunks(diff):
    """Each changed piece of a unified diff: (file, its @@ line, its lines)."""
    out, old, file = [], None, None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            old = file = None
        elif line.startswith("--- ") and file is None and old is None:
            old = line[4:].removeprefix("a/")
        elif line.startswith("+++ ") and file is None:
            file = old if line[4:] == "/dev/null" else line[4:].removeprefix("b/")
        elif line.startswith("@@") and file:
            out.append((file, line, []))
        elif out and file and line[:1] in " +-\\":
            out[-1][2].append(line)
    return out


def code(lines, sign="+-"):
    """A piece's changed lines that are code: not blank, not only a comment."""
    return [line[1:] for line in lines if line[:1] in sign and not COMMENT.match(line[1:])]


def numbers(at, lines):
    """The line numbers a piece changes, in the old file and in the new."""
    found = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", at)
    old, new, olds, news = int(found[1]), int(found[2]), set(), set()
    for line in lines:
        if line[:1] == "-":
            olds.add(old)
            old += 1
        elif line[:1] == "+":
            news.add(new)
            new += 1
        elif line[:1] == " ":
            old, new = old + 1, new + 1
    return olds, news


def nearby(file, at, lines, sites):
    """The actions whose call sites are within NEARBY lines of a piece's changes, then or now."""
    return {
        action
        for side, at_side in zip(numbers(at, lines), sites, strict=True)
        for line, action in at_side.get(file, ())
        if any(abs(n - line) <= NEARBY for n in side)
    }


def marks(file, at, lines, sites, pattern):
    """What makes a changed piece near what the tool sends: the actions its
    code names and the markers it mentions, anywhere; and, within NEARBY
    lines of a call site (`sites`: (line, action) by file, in the commit read
    and in the latest), anything, the word AnkiConnect or a common word
    such as sync included. Empty when it's none of these."""
    changed = "\n".join(code(lines))
    if not changed:
        return []
    found = {label for label, marker in MARKERS.items() if marker.search(changed)}
    if all(part.search(changed) for part in ENVELOPE):
        found.add("request envelope")
    close = bool(nearby(file, at, lines, sites))
    for groups in pattern.findall(changed):
        action = next(a for a in groups if a)
        if action not in COMMON or close or found - WEAK:  # a common word counts only in Anki code
            found.add(action)
    if not close and not found - WEAK:
        return []
    return sorted(found) + ([NEAR] if close else [])


def changes(checkout, read, only, sites, skip=()):
    """The changed pieces since the commit read that are near what the tool
    sends, from the files the scan reads: [{file, at, line, side, marks, near
    (the actions called within NEARBY lines), patch}]."""
    run = dict(capture_output=True, text=True, timeout=600)
    where = ["--", only or "."]
    names = subprocess.run(
        ["git", "-C", str(checkout), "diff", "--name-only", "--no-renames", read, "HEAD"] + where,
        check=True,
        **run,
    ).stdout.split("\n")
    kept = [n for n in names if n and not skipped(n, skip)]
    pattern, pieces = named_pattern(), []
    for start in range(0, len(kept), 200):  # keeps the command line short
        diff = subprocess.run(
            [
                "git",
                "-C",
                str(checkout),
                "diff",
                "--no-color",
                "--no-ext-diff",
                "--no-renames",
                "--ignore-blank-lines",
                "-U10",
                read,
                "HEAD",
                "--",
            ]
            + kept[start : start + 200],
            check=True,
            **run,
            errors="replace",
        ).stdout  # Not all code is UTF-8.
        pieces += hunks(diff)
    out = []
    for file, at, lines in pieces:
        found = marks(file, at, lines, sites, pattern)
        if not found:
            continue
        olds, news = numbers(at, lines)
        # Its first changed line: in the latest commit, or in the commit read when it only removes.
        first = (
            {"line": min(news), "side": "latest"} if news else {"line": min(olds), "side": "read"}
        )
        out.append(
            {
                "file": file,
                "at": at,
                **first,
                "marks": found,
                "near": sorted(nearby(file, at, lines, sites)),
                "patch": "\n".join(excerpt(lines, pattern)),
            }
        )
    return out


def excerpt(lines, pattern):
    """A long piece cut to HUNK_LINES: the lines around each line that names
    an action or mentions a marker, in order, "..." where lines are left out;
    its first lines when nothing is marked line by line."""
    if len(lines) <= HUNK_LINES:
        return lines
    hit = [
        i
        for i, line in enumerate(lines)
        if line[:1] in "+-"
        and not COMMENT.match(line[1:])
        and (
            pattern.search(line)
            or any(m.search(line) for m in MARKERS.values())
            or all(part.search(line) for part in ENVELOPE)
        )
    ]
    keep = sorted(
        {j for i in hit for j in range(i - AROUND, i + AROUND + 1) if 0 <= j < len(lines)}
    )[:HUNK_LINES]
    if not keep:
        return lines[:HUNK_LINES] + [f"... {len(lines) - HUNK_LINES} more lines"]
    out, last = [], -1
    for i in keep:
        if i != last + 1:
            out.append(f"... {i - last - 1} lines")
        out.append(lines[i])
        last = i
    if last < len(lines) - 1:
        out.append(f"... {len(lines) - 1 - last} lines")
    return out


def site_lines(sites):
    """Call sites by file: (line, action)."""
    out = {}
    for action, found in sites.items():
        for site in found:
            file, _, line = site["at"].rpartition(":")
            out.setdefault(file, []).append((int(line), action))
    return out


def check(name, module, scratch, saved=None, at=None):
    """{"latest": commit, "changed": [[action, state], ...], "marked": [file, ...],
    "pieces": [{file, at, marks, patch}, ...], "files_gone": [the declaration's
    files and folders not at the latest commit]} or {"error": why}. The
    checkout stays in `scratch`/`name` for the caller. `saved` (the call
    sites read, sites.json's) and `at` (a commit in place of the latest)
    replay an earlier check (tools/eval_tool_checks.py)."""
    saved = saved or json.loads(
        (ROOT / "tests/clients" / name / "sites.json").read_text(encoding="utf-8")
    )
    checkout = Path(scratch) / name
    only = folder(saved["sites"])
    clone = ["git", "clone", "--quiet", "--depth", "1", "--filter=blob:none"]
    run = dict(
        capture_output=True, text=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=600
    )
    try:
        command = clone + (["--sparse"] if only else []) + [module.CLIENT["repo"], str(checkout)]
        cloned = subprocess.run(command, check=False, **run)
        if cloned.returncode == 0 and only:
            # Cone mode on every git (older ones default to patterns): the folder, and the files in its
            # parent folders, the same files on the runner as on a computer with an older git.
            for step in (["init", "--cone"], ["set", only]):
                cloned = subprocess.run(
                    ["git", "-C", str(checkout), "sparse-checkout", *step], check=False, **run
                )
                if cloned.returncode != 0:
                    break
    except subprocess.TimeoutExpired:
        return {"error": "the clone took over 10 minutes"}
    if cloned.returncode != 0:
        return {"error": (cloned.stderr.strip().splitlines() or ["git clone failed"])[-1]}
    if at:
        sha = (github(module.CLIENT["repo"], f"/commits/{at}") or {}).get("sha")
        if not sha:
            return {"error": f"GitHub doesn't know the commit {at}"}
        try:
            for step in (
                ["fetch", "--quiet", "--depth", "1", "--filter=blob:none", "origin", sha],
                ["checkout", "--quiet", sha],
            ):
                subprocess.run(["git", "-C", str(checkout), *step], check=True, **run)
        except subprocess.CalledProcessError as e:
            return {"error": (e.stderr.strip().splitlines() or ["git failed"])[-1]}
    skip = module.CLIENT.get("skip", ())
    sites, _hints = scan(checkout, skip)
    read = (github(module.CLIENT["repo"], f"/commits/{saved['commit']}") or {}).get("sha")
    if not read:
        return {"error": f"GitHub doesn't know the commit read, {saved['commit']}"}
    try:
        subprocess.run(
            [
                "git",
                "-C",
                str(checkout),
                "fetch",
                "--quiet",
                "--depth",
                "1",
                "--filter=blob:none",
                "origin",
                read,
            ],
            check=True,
            **run,
        )
        pieces = changes(
            checkout, read, only, (site_lines(saved["sites"]), site_lines(sites)), skip
        )
        files = module.CLIENT.get("files", [])
        there = (
            subprocess.run(
                ["git", "-C", str(checkout), "ls-tree", "-r", "--name-only", "HEAD", "--", *files],
                check=True,
                **run,
            ).stdout.splitlines()
            if files
            else []
        )
    except subprocess.CalledProcessError as e:
        return {"error": (e.stderr.strip().splitlines() or ["git failed"])[-1]}
    except subprocess.TimeoutExpired:
        return {"error": "reading the changes took over 10 minutes"}
    return {
        "latest": commit(checkout),
        "changed": [[action, state] for action, state, _ in compare(saved["sites"], sites)],
        "marked": sorted({p["file"] for p in pieces}),
        "pieces": pieces,
        "files_gone": gone(files, there),
        "stars": None if module.CLIENT.get("shared_repo") else stars(module.CLIENT["repo"]),
    }


def gone(files, there):
    """The declaration's files and folders ("src/tools/") with no file `there`."""
    return sorted(
        f for f in files if not any(t == f or t.startswith(f.rstrip("/") + "/") for t in there)
    )


def needs_reading(r):
    """Whether a checked tool changed near what it sends, or couldn't be checked."""
    return "error" in r or bool(r["changed"] or r["marked"])


def line(name, r, repo):
    """One tool's result, as printed and reported."""
    if "error" in r:
        return f"{name}: couldn't check {repo}: {r['error']}"
    head = f"{name}: {r['read']} -> {r['latest']}: "
    if not needs_reading(r):
        same = r["latest"].startswith(r["read"]) or r["read"].startswith(r["latest"])
        return head + ("no change" if same else "nothing it sends changed")
    parts = []
    if r["changed"]:
        n = len(r["changed"])
        parts.append(
            f"{n} action{'s' if n > 1 else ''} changed: "
            + ", ".join(f"{a} ({s})" for a, s in r["changed"])
        )
    if r["marked"]:
        parts.append(
            f"{len(r['pieces'])} changed piece{'s' if len(r['pieces']) > 1 else ''} near its Anki code in "
            + ", ".join(r["marked"][:5])
            + (f" and {len(r['marked']) - 5} more" if len(r["marked"]) > 5 else "")
        )
    return head + "; ".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1].replace("\n", " "))
    parser.add_argument(
        "names", nargs="*", help="tools to check (tests/clients folder names); all when none"
    )
    parser.add_argument("--save", type=Path, help="also write the result as JSON here")
    parser.add_argument(
        "--packets",
        type=Path,
        help="write each tool that needs reading as DIR/<name>.json: "
        "its marked code, for tools/review_tool_changes.py",
    )
    args = parser.parse_args()
    found = clients()
    unknown = sorted(set(args.names) - set(found))
    if unknown:
        parser.error(f"no such tool: {', '.join(unknown)}")
    result = {"checked": datetime.date.today().isoformat(), "tools": {}}
    with tempfile.TemporaryDirectory() as scratch:
        for name in args.names or sorted(found):
            module = found[name]
            r = {"read": module.CLIENT["commit"], **check(name, module, scratch)}
            print(line(name, r, module.CLIENT["repo"]))
            if args.packets and "error" not in r and needs_reading(r):
                args.packets.mkdir(parents=True, exist_ok=True)
                (args.packets / f"{name}.json").write_text(
                    json.dumps({"name": name, "repo": module.CLIENT["repo"], **r}, indent=1) + "\n",
                    encoding="utf-8",
                )
            r.pop("pieces", None)
            result["tools"][name] = r
    if args.save:
        args.save.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 1 if any(needs_reading(r) for r in result["tools"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
