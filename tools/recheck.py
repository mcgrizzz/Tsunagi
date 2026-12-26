#!/usr/bin/env python3
"""
Has Claude bring held tools' declarations up to date, and opens the pull
request. tools/recheck_held.sh runs it.

    python tools/recheck.py HELD OUT LEFT NAME...

The tools' code is anyone's, so whatever read it isn't trusted either. Claude
runs in tools/jail.py with file tools only: no shell, no GitHub sign-in, no home
folder, and no CLAUDE.md, of ours or theirs. This script takes back only the
declarations and catalog entries of the tools it handed over. They're Python, so
the tests that import them run in the jail too, without a network. Then it
commits, pushes and opens the pull request itself.
"""

import argparse
import ast
import builtins
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from clients.support import clients  # noqa: E402

from tools import jail  # noqa: E402
from tools.check_clients import call_sites, changes, diff, scope, site_lines  # noqa: E402
from tools.tool_outcomes import load, pin, plain  # noqa: E402

TOKEN = "CLAUDE_CODE_OAUTH_TOKEN"
ROUNDS = 3
BIGGEST = 1_000_000
LONGEST = 5000
BODY = 50_000
BUILT_IN = {"bool", "dict", "float", "int", "list", "str", "tuple"}
# What the declarations are made of. No attribute, so nothing leads out of a value.
DATA = (
    *(ast.Module, ast.Expr, ast.Assign, ast.ImportFrom, ast.alias, ast.Constant, ast.Name),
    *(ast.Load, ast.Store, ast.Dict, ast.List, ast.Tuple, ast.Starred, ast.JoinedStr),
    *(ast.FormattedValue, ast.ListComp, ast.GeneratorExp, ast.comprehension, ast.IfExp),
    *(ast.Compare, ast.Is, ast.FunctionDef, ast.arguments, ast.arg, ast.Return, ast.Call),
)
TESTS = ("tests/test_clients.py", "tests/test_check_clients.py")


class Stopped(Exception):
    """Why no pull request was opened, for the owner."""


def git(*args, at, timeout=600, **kw):
    command = ["git", *map(str, args)]
    ran = subprocess.run(
        command,
        cwd=at,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        errors="replace",
        timeout=timeout,
        **kw,
    )
    return ran.stdout.strip()


def whole(clone, short):
    """The whole hash of the one commit that starts so. Given a short hash, git takes a tag or
    branch of that name first, and a tool's owner can make one that points elsewhere."""
    found = git("rev-parse", f"--disambiguate={short}", at=clone).split()
    commits = [sha for sha in found if git("cat-file", "-t", sha, at=clone) == "commit"]
    if len(commits) != 1:
        raise Stopped(f"{len(commits)} of its commits start with {short}")
    return commits[0]


def export(repo, ref, where):
    """The files of `ref`, without its git folder: what's in there could have git run a command."""
    where.mkdir(parents=True)
    with tempfile.TemporaryFile() as tar:
        subprocess.run(["git", "archive", ref], cwd=repo, check=True, stdout=tar)
        tar.seek(0)
        subprocess.run(["tar", "-x", "-C", str(where)], check=True, stdin=tar)


def fetch_tool(name, t, module, where):
    """The tool's code at both commits and what changed between them, as plain files."""
    where.mkdir(parents=True)
    saved = json.loads((ROOT / "tests/clients" / name / "sites.json").read_text(encoding="utf-8"))
    skip = module.CLIENT.get("skip", ())
    declared = module.CLIENT.get("files", ())
    only = scope(saved["sites"], declared)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    with tempfile.TemporaryDirectory() as scratch:
        clone = Path(scratch) / name
        # A link in a tool's code could point at a file here.
        plain = "-c core.symlinks=false -c gc.auto=0 --filter=blob:none --no-checkout".split()
        git("clone", "--quiet", *plain, module.CLIENT["repo"], clone, at=scratch, env=env)
        read, latest = whole(clone, t["read"]), whole(clone, t["latest"])
        paths = ["--", only or "."]
        if only:
            git("config", "core.sparseCheckout", "true", at=clone)
            (clone / ".git/info/sparse-checkout").write_text(f"/{only}/\n")
        for side, sha in (("read", read), ("latest", latest)):
            (where / side).mkdir()
            # A whole commit's files are fetched at once, and one by one with a path. Without an
            # index, git writes the files the first commit had too.
            (clone / ".git/index").unlink(missing_ok=True)
            tree = f"--work-tree={where / side}"
            git(tree, "checkout", "-qf", "--detach", sha, at=clone, env=env)
        log = ["log", "--name-only", "--no-renames", "--format=%n%h %ad %s", "--date=short"]
        (where / "log.txt").write_text(git(*log, f"{read}..{latest}", *paths, at=clone))
        (where / "changes.diff").write_text(diff(clone, read, latest, only, skip=skip))
        sites, hints = call_sites(where / "latest", saved["sites"], declared, skip)
        near = (site_lines(saved["sites"]), site_lines(sites))
        pieces = changes(clone, read, only, near, skip)
        (where / "pieces.json").write_text(json.dumps(pieces, indent=1))
    for path in where.rglob("*"):
        if path.is_file() and path.parent != where and path.stat().st_size > BIGGEST:
            path.unlink()
    return {"commit": t["latest"], "sites": sites, "hints": hints}


def ask(box, home, prompt, session, budget):
    claude = Path(shutil.which("claude") or Path.home() / ".local/bin/claude").resolve()
    command = [claude, "-p", prompt, "--safe-mode", "--strict-mcp-config"]
    command += ["--tools", "Read,Edit,Write,Glob,Grep", "--permission-mode", "dontAsk"]
    command += ["--allowedTools", "Edit,Write", "--disallowedTools", "Read(//proc/**)"]
    command += ["--model", os.environ.get("TSUNAGI_RECHECK_MODEL", "sonnet")]
    command += ["--max-budget-usd", f"{budget:.2f}", "--output-format", "json"]
    if session:
        command += ["--resume", session]
    ran = jail.run(
        command,
        cwd=box,
        read=[claude, box],
        write=[home, box / "tests/clients", box / "dist/out"],
        env={
            "HOME": str(home),
            TOKEN: os.environ.get(TOKEN, ""),
            "DISABLE_AUTOUPDATER": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        },
        net=True,
        timeout=3600,
        stdout=subprocess.PIPE,
    )
    try:
        result = json.loads(ran.stdout)
    except ValueError:
        print(plain(ran.stdout))
        raise Stopped(f"Claude stopped without a result (exit {ran.returncode})") from None
    if ran.returncode or result.get("is_error") or result.get("subtype") != "success":
        raise Stopped(f"Claude stopped early ({result.get('subtype')}, exit {ran.returncode})")
    return result


def taken(box, path):
    """A file Claude may have changed, or None. Only a plain file, in place, of a plain size."""
    file = box / path
    if not file.is_file() or file.resolve() != file or file.stat().st_size > BIGGEST:
        return None
    return file.read_text(encoding="utf-8", errors="replace")


def written(box, name, t, sites):
    path = f"tests/clients/{name}/client.py"
    text = (taken(box, path) or "").replace(
        f'"commit": "{t["read"]}"', f'"commit": "{t["latest"]}"', 1
    )
    today = datetime.date.today().isoformat()
    text = re.sub(r'"read": "\d{4}-\d{2}-\d{2}"', f'"read": "{today}"', text, count=1)
    files = {
        path: text,
        f"tests/clients/{name}/sites.json": json.dumps(sites, indent=1, sort_keys=True) + "\n",
    }
    catalog = taken(box, f"tests/clients/catalog/{name}.py")
    if catalog is not None:
        files[f"tests/clients/catalog/{name}.py"] = catalog
    return files


def not_data(source):
    """What in a declaration could do more than hold data, or None. A declaration is imported here
    once merged, and makes the public page, so one of these can't open, import or call anything."""
    try:
        # As bytes, like an import: a coding line can make code of what reads as a comment here.
        tree = ast.parse(source.encode())
        client = [n for n in tree.body if isinstance(n, ast.Assign) and names(n) == ["CLIENT"]]
        keys = [ast.literal_eval(k) for k in client[0].value.keys]
        ast.literal_eval(client[0].value)
    except (SyntaxError, ValueError, TypeError, AttributeError, IndexError, RecursionError):
        return "it needs one CLIENT = {...} of plain values"
    if len(keys) != len(set(keys)):
        return "CLIENT names a key twice"
    made = [name for node in tree.body for name in names(node)]
    if len(made) != len(set(made)):
        return "a name is given twice"
    known, unpacked = set(made), set()
    for node in ast.walk(tree):
        at = f"line {getattr(node, 'lineno', '?')}: "
        if not isinstance(node, DATA):
            return f"{at}{type(node).__name__} isn't allowed in a declaration"
        if isinstance(node, ast.ImportFrom) and (node.module, node.level) != ("clients.support", 0):
            return f"{at}only clients.support can be imported"
        if isinstance(node, ast.alias) and (node.name not in ("NOTE", "PATH") or node.asname):
            return f"{at}only NOTE and PATH can be imported"
        if isinstance(node, ast.Call) and not isinstance(node.func, ast.Name):
            return f"{at}only a function by its name can be called"
        if isinstance(node, ast.Starred):
            unpacked.add(node.value)
        if isinstance(node, ast.Call) and node.func.id in BUILT_IN:
            unpacked.update(node.args)
        # Read twice, a generator is empty the second time, and hides what's in it from a test.
        if isinstance(node, ast.GeneratorExp) and node not in unpacked:
            return f"{at}a generator has to be unpacked, or be a list"
        if isinstance(node, (ast.FunctionDef, ast.comprehension)):
            inner = node.args if isinstance(node, ast.FunctionDef) else node.target
            known |= {n.arg for n in ast.walk(inner) if isinstance(n, ast.arg)}
            known |= {n.id for n in ast.walk(inner) if isinstance(n, ast.Name)}
    # One function's argument could be called open, and make open() elsewhere look known.
    if hidden := sorted(n for n in known if hasattr(builtins, n) or n.startswith("__")):
        return f"it can't give {', '.join(hidden)} another meaning"
    unknown = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - known - BUILT_IN
    return f"it can't use {', '.join(sorted(unknown))}" if unknown else None


def names(node):
    """The names a top-level statement gives."""
    if isinstance(node, ast.Assign):
        return [n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name)]
    if isinstance(node, ast.ImportFrom):
        return [a.asname or a.name for a in node.names]
    return [node.name] if isinstance(node, ast.FunctionDef) else []


def put(files, where):
    for path, text in files.items():
        (where / path).parent.mkdir(parents=True, exist_ok=True)
        (where / path).write_text(text, encoding="utf-8")


def checked(repo, base, files, where, lib):
    """What fails with these files on `base`, or None, and the page made from them."""
    shutil.rmtree(where, ignore_errors=True)
    export(repo, base, where)
    put(files, where)
    venv = Path(os.environ.get("TSUNAGI_VENVS") or Path.home() / ".venvs/tsunagi") / "anki2611"
    python, kiso = venv / "bin/python", Path(os.environ["KISO_SRC"]).resolve()
    tools = [Path(found).resolve() for t in ("ruff", "ty") if (found := shutil.which(t))]
    (where / "lib").symlink_to(lib)
    env = {
        "PATH": f"{venv}/bin:/usr/bin:/bin",
        "PYTHONPATH": str(kiso),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    if tools:
        env["PATH"] = ":".join([f"{venv}/bin", *{str(t.parent) for t in tools}, "/usr/bin:/bin"])
    read = [venv, python.resolve().parents[1], kiso, lib, *tools]
    page = None
    # Each imports these files, which could change what the next one reads. So the page's step can
    # write only next to it, the page is taken right after, and nothing is read after the tests.
    for command, write in (
        (["tools/compatible_clients.py"], [where / "docs"]),
        (["tools/check.py"], []),
        (["-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS], [where]),
    ):
        ran = jail.run(
            [python, *command],
            cwd=where,
            read=[where, *(p for p in read if p.exists())],
            write=write,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if ran.returncode:
            return f"python {' '.join(command)} failed:\n\n{plain(ran.stdout[-12000:])}", None
        page = page or taken(where, "docs/compatible_clients.md")
        if not page:
            return "python tools/compatible_clients.py made no page", None
    return None, page


def fenced(text, longest=LONGEST):
    """Claude's words, shown but never acted on: no mention, closing keyword, link or image."""
    text = plain(text[:longest]).replace("\t", " ") + (
        "\n(cut here)" if len(text) > longest else ""
    )
    lines = [w for line in text.splitlines() for w in textwrap.wrap(line, 100) or [""]]
    return "```text\n" + "\n".join(lines).replace("```", "'''").strip() + "\n```"


def commit(repo, base, branch, files, message):
    tree = repo / "dist/recheck"
    git("checkout", "-q", "-B", branch, base, at=tree)
    put(files, tree)
    git("add", "--", *files, at=tree)
    git("commit", "-q", "-m", message, at=tree)
    return tree


def changed(repo, base, files):
    return [p for p, text in files.items() if text.strip() != before(repo, base, p)]


def before(repo, base, path):
    there = git("ls-tree", "--name-only", base, "--", path, at=repo)
    return git("show", f"{base}:{path}", at=repo) if there else None


def recheck(repo, held, names, stamp, work, kept):
    """Claude's last result. Each tool it left out goes in `kept`, with why, once its work is saved."""
    base = git("rev-parse", "origin/main", at=repo)
    lib = repo / "dist/recheck/lib"
    box, home = work / "claude", work / "home"
    home.mkdir(parents=True)
    export(repo, base, box)
    (box / "dist/out").mkdir(parents=True)
    tools = {name: held["tools"][name] for name in names}
    (box / "dist/held.json").write_text(json.dumps({"report": held["report"], "tools": tools}))
    found = clients()
    sites = {n: fetch_tool(n, t, found[n], box / "dist/tools" / n) for n, t in tools.items()}

    prompt = (ROOT / "tools/recheck_prompt.md").read_text(encoding="utf-8")
    prompt, session = prompt.format(names=", ".join(names)), None
    budget = float(os.environ.get("TSUNAGI_RECHECK_BUDGET", "5"))
    for _round in range(ROUNDS):
        result = ask(box, home, prompt, session, budget)
        session = result.get("session_id")
        budget -= result.get("total_cost_usd", 0)
        try:
            said = json.loads(taken(box, "dist/out/left.json") or "{}")
            left = {n: str(said[n]) for n in names if said.get(n)}
        except (ValueError, TypeError, AttributeError):
            left, wrong = {}, "dist/out/left.json isn't a JSON object of sentences."
        else:
            wrong = None
        files = {n: written(box, n, t, sites[n]) for n, t in tools.items()}
        going = {p: text for n in names if n not in left for p, text in files[n].items()}
        for name in (n for n in names if n not in left):
            source = files[name][f"tests/clients/{name}/client.py"]
            if why := not_data(source):
                wrong = f"tests/clients/{name}/client.py can only hold data: {why}."
            elif pin(source) != tools[name]["latest"]:
                wrong = f'Put CLIENT["commit"] of {name} back to "{tools[name]["read"]}".'
            elif not plain(taken(box, f"dist/out/{name}.md") or "").strip():
                wrong = f"dist/out/{name}.md is missing or empty: say what you found in {name}, or leave it out."
        if not wrong and going:
            wrong, page = checked(repo, base, going, work / "check", lib)
        if not wrong or budget <= 0:
            break
        print(f"Back to Claude:\n{wrong}\n")
        prompt = (
            f"The pull request can't be opened yet. Fix this, or leave the tool out:\n\n{wrong}"
        )
    notes = {n: taken(box, f"dist/out/{n}.md") or "" for n in names}
    secret = os.environ.get(TOKEN)
    if secret and any(secret in t for t in [*notes.values(), *left.values(), *going.values()]):
        raise Stopped(
            "Claude's sign-in is in what it wrote: make a new one with claude setup-token"
        )
    if wrong:
        raise Stopped("its pull request's checks still failed")

    issue = f" (#{held['issue']})" if held.get("issue") else ""
    for name in left:
        branch = f"recheck-{stamp}-{name}"
        message = f"Tested tools: {name} at {tools[name]['latest']}, not finished{issue}"
        commit(repo, base, branch, files[name], message)
        kept[name] = (
            f"{left[name].rstrip('. ')[:350]}. The work so far is on the local branch {branch}"
        )
    if going:
        inside = [n for n in names if n not in left]
        title = "Tested tools: " + ", ".join(f"{n} re-read at {tools[n]['latest']}" for n in inside)
        if len(title) > 200:
            title = f"Tested tools: {len(inside)} re-read at their latest code"
        going["docs/compatible_clients.md"] = page
        tree = commit(repo, base, f"recheck-{stamp}", going, title + issue)
        room = min(LONGEST, BODY // len(inside))
        body = [f"### {n}\n\n{fenced(notes[n], room)}" for n in inside]
        body.append(
            "Written by the unattended recheck (`tools/recheck.py`) after reading the tools' code; the "
            "project's check and the client tests passed in its sandbox."
        )
        if any(path.startswith("tests/clients/catalog/") for path in changed(repo, base, going)):
            body.append(
                "**It changes `tests/clients/catalog/`, which is Python that can do anything.** It could "
                "have faked those passes, and it runs on your computer once merged. Read it as code."
            )
        body += [f"Part of #{held['issue']}."] if held.get("issue") else []
        git("push", "--quiet", "--set-upstream", "origin", f"recheck-{stamp}", at=tree)
        subprocess.run(
            ["gh", "pr", "create", "--base", "main", "--head", f"recheck-{stamp}"]
            + ["--title", title + issue, "--body-file", "-"],
            cwd=tree,
            check=True,
            input="\n\n".join(body),
            text=True,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("held", type=Path)
    parser.add_argument("out", type=Path, help="where Claude's result goes")
    parser.add_argument("left", type=Path, help="where its reasons for the tools it left out go")
    parser.add_argument("names", nargs="+")
    args = parser.parse_args()
    repo = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir", at=ROOT)).parent
    work = repo / "dist/recheck_box"
    shutil.rmtree(work, ignore_errors=True)
    left = {}
    try:
        result = recheck(repo, load(args.held), args.names, args.out.stem, work, left)
    except Stopped as e:
        result = {"wrong": str(e)}
    except (OSError, ValueError, subprocess.SubprocessError):
        traceback.print_exc()  # the reason is posted on a public issue, so it only points here
        result = {"wrong": "the recheck broke (its log says how)"}
    finally:
        shutil.rmtree(work, ignore_errors=True)  # nobody's git or editor should open what's in it
    args.left.write_text(json.dumps(left), encoding="utf-8")
    args.out.write_text(json.dumps(result), encoding="utf-8")
    print(plain(result.get("result") or result.get("wrong") or "(no report)"))
    return 1 if result.get("wrong") else 0


if __name__ == "__main__":
    sys.exit(main())
