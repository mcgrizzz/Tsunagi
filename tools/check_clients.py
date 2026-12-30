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
near its Anki code, lost a file its declaration names or couldn't be cloned;
a tool whose code changed only elsewhere says "nothing it sends changed".

It also records each tool's GitHub stars, which the site sorts tools by
(none for a tool whose CLIENT says shared_repo: its repo's stars aren't the tool's). GH_TOKEN or
GITHUB_TOKEN, when set, raises GitHub's limit of 60 requests an hour.
"""

import argparse
import ast
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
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

MARKERS = {
    "port 8765": re.compile(r"8765"),
    "AnkiConnect": re.compile(r"anki[-_ ]?connect", re.I),
    "Tsunagi": re.compile(r"tsunagi", re.I),
    # AnkiConnect's JSON-RPC API (2026-10): its path and its discovery call.
    "AnkiConnect v1": re.compile(r"""["'`/]api/v1\b|api\.describe"""),
    "request keys": re.compile(
        r"\b(deckName|modelName|duplicateScope|duplicateScopeOptions|allowDuplicate"
        r"|checkChildren|checkAllModels|deleteExisting)\b"
    ),
}
ENVELOPE = (
    re.compile(r"""\baction["'`]?\s*[:=,]"""),
    re.compile(r"""\bversion["'`]?\s*[:=]\s*\d"""),
)
WEAK = {"AnkiConnect"}
NEAR = "near a call site"
NEARBY = 40
HUNK_LINES = 300
AROUND = 8
COMMENT = re.compile(r"\s*(//|#|/\*|\*|--|<!--|;)|\s*$")


def folder(sites):
    paths = [
        site["at"].rpartition(":")[0].split("/")[:-1] for found in sites.values() for site in found
    ]
    common = os.path.commonprefix(paths) if paths else []
    return "/".join(common) if len(common) >= 2 else None


def scope(sites, declared):
    """The folder to compare, or None for the whole repository, as when a declared file is outside."""
    only = folder(sites)
    return only if only and all(f.startswith(f"{only}/") for f in declared) else None


def call_sites(checkout, saved, declared=(), skip=()):
    """scan() of the newer code, in the declared files and where the saved call sites are: elsewhere
    in the repository, a function of another kind can have an action's name."""
    sites, hints = scan(checkout, skip)
    only = folder(saved)
    if only:
        where = [f"{only}/", *(f"{d.rstrip('/')}{end}" for d in declared for end in ("/", ":"))]
        inside = {
            a: [s for s in found if s["at"].startswith(tuple(where))] for a, found in sites.items()
        }
        sites = {action: found for action, found in inside.items() if found}
    return sites, hints


def github(repo, path=""):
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


def whole(repo, short):
    """The whole hash of a commit, or None. GitHub, like git, takes a tag of that name first."""
    sha = (github(repo, f"/commits/{short}") or {}).get("sha") or ""
    return sha if sha.startswith(short) else None


def stars(repo):
    return (github(repo) or {}).get("stargazers_count")


def named(line):
    """The path on a diff's ---/+++ line. Git ends one that has a space with a tab, and quotes one
    that has a quote or a backslash."""
    path = line[4:].removesuffix("\t")
    if path.startswith('"'):
        path = ast.literal_eval(path)
    return path[2:] if path.startswith(("a/", "b/")) else path


def hunks(diff):
    out, old, file = [], None, None
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            old = file = None
        elif line.startswith("--- ") and file is None and old is None:
            old = named(line)
        elif line.startswith("+++ ") and file is None:
            file = old if line[4:] == "/dev/null" else named(line)
        elif line.startswith("@@") and file:
            out.append((file, line, []))
        elif line and out and file and line[0] in " +-\\":
            out[-1][2].append(line.removesuffix("\r"))
    return out


def code(lines, sign="+-"):
    # JavaScript, for one, also ends a line, and so a comment, at characters git doesn't.
    parts = (part for line in lines if line[:1] in sign for part in line[1:].splitlines())
    return [part for part in parts if not COMMENT.match(part)]


def numbers(at, lines):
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
    return {
        action
        for side, at_side in zip(numbers(at, lines), sites, strict=True)
        for line, action in at_side.get(file, ())
        if any(abs(n - line) <= NEARBY for n in side)
    }


def marks(file, at, lines, sites, pattern):
    changed = "\n".join(code(lines))
    if not changed:
        return []
    found = {label for label, marker in MARKERS.items() if marker.search(changed)}
    if all(part.search(changed) for part in ENVELOPE):
        found.add("request envelope")
    close = bool(nearby(file, at, lines, sites))
    for groups in pattern.findall(changed):
        action = next(a for a in groups if a)
        if action not in COMMON or close or found - WEAK:
            found.add(action)
    if not close and not found - WEAK:
        return []
    return sorted(found) + ([NEAR] if close else [])


class OddName(ValueError):
    pass


def diff(checkout, read, latest, only, *options, skip=()):
    """What changed between two commits in the files the scan reads, as git shows it."""
    # Not text=True, which makes a line's end of a carriage return.
    run = dict(cwd=checkout, capture_output=True, timeout=600)
    command = ["git", "--literal-pathspecs", "-c", "core.quotePath=false", "diff", "--no-renames"]
    names = subprocess.run(
        [*command, "--name-only", "-z", read, latest, "--", only or "."], check=True, **run
    ).stdout
    kept = [n for n in os.fsdecode(names).split("\0") if n and not skipped(n, skip)]
    if any(unicodedata.category(c) in ("Cc", "Cs") for n in kept for c in n):
        raise OddName("a changed file's name has a control character, or isn't UTF-8")
    # A tool's .gitattributes can call its code binary, which leaves it out of a diff.
    command += ["--text", "--no-textconv", "--no-ext-diff", "--no-color", *options]
    out = ""
    for start in range(0, len(kept), 200):
        batch = [*command, read, latest, "--", *kept[start : start + 200]]
        out += subprocess.run(batch, check=True, **run).stdout.decode("utf-8", "replace")
    return out


def changes(checkout, read, only, sites, skip=()):
    pattern, out = named_pattern(), []
    text = diff(checkout, read, "HEAD", only, "--ignore-blank-lines", "-U10", skip=skip)
    for file, at, lines in hunks(text):
        found = marks(file, at, lines, sites, pattern)
        if not found:
            continue
        olds, news = numbers(at, lines)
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
    if len(lines) <= HUNK_LINES:
        return lines
    hit = [
        i
        for i, line in enumerate(lines)
        if any(
            pattern.search(part)
            or any(m.search(part) for m in MARKERS.values())
            or all(key.search(part) for key in ENVELOPE)
            for part in code([line])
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
    out = {}
    for action, found in sites.items():
        for site in found:
            file, _, line = site["at"].rpartition(":")
            out.setdefault(file, []).append((int(line), action))
    return out


def check(name, module, scratch, saved=None, at=None):
    if module.CLIENT.get("closed"):
        return {
            "latest": module.CLIENT["commit"],
            "changed": [],
            "marked": [],
            "pieces": [],
            "files_gone": [],
            "stars": stars(module.CLIENT["repo"]),
        }
    saved = saved or json.loads(
        (ROOT / "tests/clients" / name / "sites.json").read_text(encoding="utf-8")
    )
    checkout = Path(scratch) / name
    declared = module.CLIENT.get("files", [])
    only = scope(saved["sites"], declared)
    clone = ["git", "clone", "--quiet", "--depth", "1", "--filter=blob:none"]
    # A link in a tool's code could point at a file here, which the local model would then read.
    clone += ["-c", "core.symlinks=false"]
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
        sha = whole(module.CLIENT["repo"], at)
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
    sites, _hints = call_sites(checkout, saved["sites"], declared, skip)
    read = whole(module.CLIENT["repo"], saved["commit"])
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
        there = (
            subprocess.run(
                ["git", "-C", str(checkout), "ls-tree", "-r", "--name-only", "HEAD", "--"]
                + declared,
                check=True,
                **run,
            ).stdout.splitlines()
            if declared
            else []
        )
    except subprocess.CalledProcessError as e:
        return {"error": (e.stderr.strip().splitlines() or ["git failed"])[-1]}
    except subprocess.TimeoutExpired:
        return {"error": "reading the changes took over 10 minutes"}
    except OddName as e:
        return {"error": str(e)}
    return {
        "latest": commit(checkout),
        "changed": [[action, state] for action, state, _ in compare(saved["sites"], sites)],
        "marked": sorted({p["file"] for p in pieces}),
        "pieces": pieces,
        "files_gone": gone(declared, there),
        "stars": None if module.CLIENT.get("shared_repo") else stars(module.CLIENT["repo"]),
    }


def gone(files, there):
    return sorted(
        f for f in files if not any(t == f or t.startswith(f.rstrip("/") + "/") for t in there)
    )


def needs_reading(r):
    """Whether the scan alone can't clear it. A tool this is False for changed nowhere near what it
    sends, as far as the scan sees (docs/development.md lists what it can't): not a review."""
    return "error" in r or bool(r["changed"] or r["marked"] or r.get("files_gone"))


def line(name, r, repo):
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
    if r.get("files_gone"):
        parts.append(f"declared files gone: {', '.join(r['files_gone'])}")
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
