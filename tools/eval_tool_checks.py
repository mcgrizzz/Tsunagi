#!/usr/bin/env python3
"""
How well a model sorts the tested tools' changed code: each pin a person
moved by hand (a commit that changed a declaration's "commit", not one of
the local AI check's own, titled "(automatic)") is a case. The check is run
again on that pair of commits, with the declaration and call sites as they
were before, and the model sorts its pieces as tools/review_tool_changes.py
would. The case's answer is what the person changed: the declaration's
actions (SENDS), envelope, undeclared actions ("untested") or the files
read ("files") that differ after the commit. A pin the check would have moved where the declaration
changed is a miss; one it would have held where nothing changed is a false
alarm, costing a person a read.

    python tools/eval_tool_checks.py --list                   # the cases and their answers, no model
    python tools/eval_tool_checks.py                          # every case, with llm.env's model
    python tools/eval_tool_checks.py yanki --model qwen4-35b-a3b --context 131072

The model's settings are review_tool_changes.py's (TSUNAGI_LLM_*), and it
waits the same way: it never loads a model over one that's loaded on its
GPUs, so load the model to try first. Verdicts are kept per model, context
and prompt (review_tool_changes.py's SYSTEM, TOOLS, declaration, review, ask and look) in
~/.cache/tsunagi/tool-check-eval.json; --again asks again.
Tools' code is only read, never run.
"""

import argparse
import ast
import hashlib
import importlib.util
import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from tools.check_clients import check, needs_reading  # noqa: E402
from tools.review_tool_changes import (  # noqa: E402
    ANSWERS,
    SYSTEM,
    TOOLS,
    VERDICTS,
    Busy,
    ask,
    declaration,
    describe,
    look,
    movable,
    review,
)

CACHE = Path.home() / ".cache/tsunagi/tool-check-eval.json"


def git(*args):
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=True
    ).stdout


def shown(commit, path):
    """A file as it was at a commit; None when it wasn't there."""
    found = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{commit}:{path}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return found.stdout if found.returncode == 0 else None


def parts(source):
    """A declaration's pin, and each of its SENDS entries, its ENVELOPE, its
    undeclared actions and the files read as a comparable dump (comments and
    layout left out)."""
    pin, entries = None, {}
    for node in ast.parse(source).body:
        if not isinstance(node, ast.Assign):
            continue
        names = {getattr(t, "id", None) for t in node.targets}
        if "CLIENT" in names:
            for key, value in zip(node.value.keys, node.value.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "commit":
                    pin = value.value
                elif isinstance(key, ast.Constant) and key.value in ("untested", "files"):
                    entries[f"({key.value})"] = ast.dump(value)
        elif "SENDS" in names:
            for key, value in zip(node.value.keys, node.value.values, strict=True):
                entries[key.value if isinstance(key, ast.Constant) else f"**{ast.dump(value)}"] = (
                    ast.dump(value)
                )
        elif "ENVELOPE" in names:
            entries["(envelope)"] = ast.dump(node.value)
    return pin, entries


def cases(ref="origin/main"):
    """[{tool, commit (Tsunagi's), title, read, latest, expected}] from a branch's history, oldest first."""
    out = []
    log = git(
        "log",
        "--no-merges",
        "--reverse",
        "--format=%H%x00%s",
        ref,
        "--",
        "tests/clients/*/client.py",
    )
    for row in log.splitlines():
        commit, title = row.split("\0")
        if "(automatic)" in title:
            continue
        for path in git(
            "diff-tree",
            "--no-commit-id",
            "--name-only",
            "-r",
            commit,
            "--",
            "tests/clients/*/client.py",
        ).split():
            before, after = shown(f"{commit}^", path), shown(commit, path)
            if not before or not after:
                continue  # a tool added or removed
            (read, old), (latest, new) = parts(before), parts(after)
            if not read or not latest or read == latest:
                continue
            changed = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
            out.append(
                {
                    "tool": Path(path).parent.name,
                    "commit": commit[:7],
                    "title": title,
                    "read": read,
                    "latest": latest,
                    "expected": changed,
                }
            )
    return out


def declaration_then(case, scratch):
    """The tool's declaration module and call sites as they were before the case's commit."""
    folder = Path(scratch) / "declarations" / case["commit"] / case["tool"]
    folder.mkdir(parents=True)
    path = folder / "client.py"
    path.write_text(
        shown(f"{case['commit']}^", f"tests/clients/{case['tool']}/client.py"), encoding="utf-8"
    )
    spec = importlib.util.spec_from_file_location(f"client_{case['tool']}_{case['commit']}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, json.loads(
        shown(f"{case['commit']}^", f"tests/clients/{case['tool']}/sites.json")
    )


def run(case, module, saved, scratch, context, done):
    """The check's outcome on a case: {pieces, changed, verdicts, moved} or {error}."""
    work = Path(scratch) / "checkouts" / case["commit"]
    work.mkdir(parents=True, exist_ok=True)
    r = check(case["tool"], module, work, saved=saved, at=case["latest"])
    if "error" in r:
        return r
    r["verdicts"] = (
        review(
            case["tool"],
            module,
            {"repo": module.CLIENT["repo"], **r},
            context,
            done,
            log=ANSWERS,
            checkout=work / case["tool"],
        )
        if needs_reading(r)
        else []
    )
    r["moved"] = movable(r, module)
    return r


def score(case, r):
    """ok, missed or false alarm."""
    if r["moved"]:
        return "MISSED" if case["expected"] else "ok"
    return "ok" if case["expected"] else "false alarm"


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1].replace("\n", " "))
    parser.add_argument(
        "tools", nargs="*", help="only these tools' cases (tests/clients folder names)"
    )
    parser.add_argument(
        "--list", action="store_true", help="list the cases and their answers; ask no model"
    )
    parser.add_argument("--model", help="the model to try (TSUNAGI_LLM_MODEL by default)")
    parser.add_argument(
        "--context", type=int, help="its context in tokens (TSUNAGI_LLM_CONTEXT by default)"
    )
    parser.add_argument(
        "--again", action="store_true", help="ask again about pieces already sorted"
    )
    parser.add_argument(
        "--ref", default="origin/main", help="the branch whose rechecks are the cases"
    )
    args = parser.parse_args()
    found = [c for c in cases(args.ref) if not args.tools or c["tool"] in args.tools]
    if args.list:
        for c in found:
            print(
                f"{c['tool']}: {c['read']} -> {c['latest']} ({c['commit']} {c['title']})\n"
                f"  declaration changed: {', '.join(c['expected']) or 'nothing'}"
            )
        return 0
    if args.model:
        os.environ["TSUNAGI_LLM_MODEL"] = args.model
    for var in ("TSUNAGI_LLM_URL", "TSUNAGI_LLM_MODEL"):
        if not os.environ.get(var):
            parser.error(f"{var} isn't set")
    context = args.context or int(os.environ.get("TSUNAGI_LLM_CONTEXT", "32768"))
    model = os.environ["TSUNAGI_LLM_MODEL"]
    entry, loaded = describe()
    print(
        f"Model: {model}"
        + (f' ("{entry}")' if entry else "")
        + (f", {loaded}" if loaded else "")
        + f"; context {context} tokens; {len(found)} cases",
        flush=True,
    )
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    # What the model is shown and how it's asked: its instructions, each piece's message, its tools.
    prompt = hashlib.sha256(
        "".join(
            [SYSTEM, json.dumps(TOOLS), *map(inspect.getsource, (declaration, review, ask, look))]
        ).encode()
    ).hexdigest()[:8]
    kept = cache.setdefault(f"{model}@{context}@{prompt}", {})

    def save():
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache, indent=1) + "\n", encoding="utf-8")

    rows, started = [], time.monotonic()
    with tempfile.TemporaryDirectory() as scratch:
        for case in found:
            key = f"{case['tool']}:{case['read']}..{case['latest']}"
            print(f"{key} ({case['commit']})", flush=True)
            if args.again:
                kept[key] = {}
            try:
                module, saved = declaration_then(case, scratch)
                r = run(case, module, saved, scratch, context, kept.setdefault(key, {}))
            except Busy as e:
                print(f"Stopped: {e}")
                break
            except Exception as e:  # an old declaration that no longer loads, a repo gone
                r = {"error": f"{type(e).__name__}: {e}"}
            finally:
                save()
            rows.append((case, r))
    print()
    tally = {}
    for case, r in rows:
        if "error" in r:
            print(
                f"- {case['tool']} {case['read']}..{case['latest']}: couldn't check: {r['error']}"
            )
            continue
        result = score(case, r)
        tally[result] = tally.get(result, 0) + 1
        counts = {}
        for v in r["verdicts"]:
            counts[VERDICTS[v["verdict"]]] = counts.get(VERDICTS[v["verdict"]], 0) + 1
        sorted_as = ", ".join(f"{n} {k}" for k, n in counts.items()) or "no piece for the model"
        flagged = sorted(
            {a for v in r["verdicts"] if v["verdict"] != "no_effect" for a in v["actions"]}
        )
        print(
            f"- **{result}** {case['tool']} {case['read']}..{case['latest']}: "
            f"{'pin moved' if r['moved'] else 'held for a person'}; {sorted_as}"
            + (
                f"; call sites: {', '.join(f'{a} ({s})' for a, s in r['changed'])}"
                if r["changed"]
                else ""
            )
            + f"\n  declaration changed: {', '.join(case['expected']) or 'nothing'}"
            + (f"; the model named: {', '.join(flagged)}" if flagged else "")
        )
    print(
        f"\n{model} at {context} tokens: "
        + ", ".join(f"{n} {k}" for k, n in sorted(tally.items()))
        + f" ({time.monotonic() - started:.0f} s)"
    )
    return 1 if tally.get("MISSED") else 0


if __name__ == "__main__":
    sys.exit(main())
