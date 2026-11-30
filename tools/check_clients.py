#!/usr/bin/env python3
"""
Compare each tested tool's latest code with the commit its declaration was
read at (tests/clients/<name>/sites.json): which actions' call sites changed,
appeared or went since, and which changed code is near what it sends to Anki
(`marks`): code naming an action, port 8765, AnkiConnect, its v1 API or Tsunagi, or any
change in a file that talks to Anki, so a request helper changed away from
its call sites shows too. The daily check (.github/workflows/tools.yml) runs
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
MARKERS = {"port 8765": re.compile(r"8765"), "AnkiConnect": re.compile(r"anki[-_ ]?connect", re.I),
           "Tsunagi": re.compile(r"tsunagi", re.I),
           # AnkiConnect's JSON-RPC API (2026-10): its path and its discovery call.
           "AnkiConnect v1": re.compile(r"""["'`/]api/v1\b|api\.describe""")}
NEAR = "in a file that talks to Anki"
HUNK_LINES = 300   # a packet keeps this many lines of one changed piece


def folder(sites):
    """The one folder, two or more deep, that holds every call site; None for the whole repo."""
    paths = [site["at"].rpartition(":")[0].split("/")[:-1] for found in sites.values() for site in found]
    common = os.path.commonprefix(paths) if paths else []
    return "/".join(common) if len(common) >= 2 else None


def github(repo, path=""):
    """GitHub's answer about a repo (path under it); None when it isn't on GitHub or GitHub doesn't answer."""
    if not repo.startswith("https://github.com/"):
        return None
    request = urllib.request.Request("https://api.github.com/repos/" + repo.removeprefix("https://github.com/") + path,
                                     headers={"Accept": "application/vnd.github+json"})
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


def marks(file, lines, talks, pattern):
    """What makes a changed piece near what the tool sends: the actions its
    changed lines name, the markers they mention, and whether its file
    already talks to Anki (`talks`: files with call sites, then or now)."""
    changed = "\n".join(line[1:] for line in lines if line[:1] in "+-")
    found = {label for label, marker in MARKERS.items() if marker.search(changed)}
    near = file in talks
    for groups in pattern.findall(changed):
        action = next(a for a in groups if a)
        if action not in COMMON or near or found:   # a common word counts only in Anki code
            found.add(action)
    return sorted(found) + ([NEAR] if near else [])


def changes(checkout, read, only, talks):
    """The changed pieces since the commit read that are near what the tool
    sends, from the files the scan reads: [{file, at, marks, patch}]."""
    run = dict(capture_output=True, text=True, check=True, timeout=600)
    where = ["--", only or "."]
    names = subprocess.run(["git", "-C", str(checkout), "diff", "--name-only", "--no-renames", read, "HEAD"] + where,
                           **run).stdout.split("\n")
    kept = [n for n in names if n and not skipped(n)]
    pattern, out = named_pattern(), []
    for start in range(0, len(kept), 200):   # keeps the command line short
        diff = subprocess.run(["git", "-C", str(checkout), "diff", "--no-color", "--no-ext-diff", "--no-renames",
                               "-U3", read, "HEAD", "--"] + kept[start:start + 200], **run).stdout
        for file, at, lines in hunks(diff):
            found = marks(file, lines, talks, pattern)
            if found:
                cut = lines[:HUNK_LINES] + ([f"... {len(lines) - HUNK_LINES} more lines"] if len(lines) > HUNK_LINES else [])
                out.append({"file": file, "at": at, "marks": found, "patch": "\n".join(cut)})
    return out


def check(name, module, scratch):
    """{"latest": commit, "changed": [[action, state], ...], "marked": [file, ...],
    "pieces": [{file, at, marks, patch}, ...]} or {"error": why}. The
    checkout stays in `scratch`/`name` for the caller."""
    saved = json.loads((ROOT / "tests/clients" / name / "sites.json").read_text(encoding="utf-8"))
    checkout = Path(scratch) / name
    only = folder(saved["sites"])
    clone = ["git", "clone", "--quiet", "--depth", "1", "--filter=blob:none"]
    run = dict(capture_output=True, text=True, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=600)
    try:
        cloned = subprocess.run(clone + (["--sparse"] if only else []) + [module.CLIENT["repo"], str(checkout)], **run)
        if cloned.returncode == 0 and only:
            cloned = subprocess.run(["git", "-C", str(checkout), "sparse-checkout", "set", only], **run)
    except subprocess.TimeoutExpired:
        return {"error": "the clone took over 10 minutes"}
    if cloned.returncode != 0:
        return {"error": (cloned.stderr.strip().splitlines() or ["git clone failed"])[-1]}
    sites, _hints = scan(checkout)
    read = (github(module.CLIENT["repo"], f"/commits/{saved['commit']}") or {}).get("sha")
    if not read:
        return {"error": f"GitHub doesn't know the commit read, {saved['commit']}"}
    try:
        subprocess.run(["git", "-C", str(checkout), "fetch", "--quiet", "--depth", "1", "--filter=blob:none",
                        "origin", read], check=True, **run)
        talks = {s["at"].rpartition(":")[0] for found in (saved["sites"], sites) for f in found.values() for s in f}
        pieces = changes(checkout, read, only, talks)
    except subprocess.CalledProcessError as e:
        return {"error": (e.stderr.strip().splitlines() or ["git failed"])[-1]}
    except subprocess.TimeoutExpired:
        return {"error": "reading the changes took over 10 minutes"}
    return {"latest": commit(checkout), "changed": [[action, state] for action, state, _ in compare(saved["sites"], sites)],
            "marked": sorted({p["file"] for p in pieces}), "pieces": pieces,
            "stars": None if module.CLIENT.get("shared_repo") else stars(module.CLIENT["repo"])}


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
        parts.append(f"{n} action{'s' if n > 1 else ''} changed: " + ", ".join(f"{a} ({s})" for a, s in r["changed"]))
    if r["marked"]:
        parts.append(f"{len(r['pieces'])} changed piece{'s' if len(r['pieces']) > 1 else ''} near its Anki code in "
                     + ", ".join(r["marked"][:5]) + (f" and {len(r['marked']) - 5} more" if len(r["marked"]) > 5 else ""))
    return head + "; ".join(parts)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1].replace("\n", " "))
    parser.add_argument("names", nargs="*", help="tools to check (tests/clients folder names); all when none")
    parser.add_argument("--save", type=Path, help="also write the result as JSON here")
    parser.add_argument("--packets", type=Path, help="write each tool that needs reading as DIR/<name>.json: "
                        "its marked code, for tools/review_tool_changes.py")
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
                (args.packets / f"{name}.json").write_text(json.dumps(
                    {"name": name, "repo": module.CLIENT["repo"], **r}, indent=1) + "\n", encoding="utf-8")
            r.pop("pieces", None)
            result["tools"][name] = r
    if args.save:
        args.save.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return 1 if any(needs_reading(r) for r in result["tools"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
