"""Check Python and the shared contract, optionally running client and backend tests."""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / "packages/typescript"
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from tools import check_architecture, check_registration  # noqa: E402


def source_errors():
    for check in (check_architecture.problems, check_registration.problems):
        try:
            yield from check()
        except SyntaxError as exc:
            yield f"{exc.filename}:{exc.lineno}: {exc.msg}"


def verify_policy(lint, types, npm):
    with TemporaryDirectory() as directory:
        root = Path(directory) / "source"
        client = root / "packages/typescript"
        client.mkdir(parents=True)
        for path in CLIENT.iterdir():
            if path.is_file():
                shutil.copyfile(path, client / path.name)
        for name in ("src", "test", "examples", "scripts"):
            shutil.copytree(CLIENT / name, client / name)
        shutil.copytree(ROOT / "packages/spec", root / "packages/spec")
        shutil.copytree(ROOT / "tests/snapshots", root / "tests/snapshots")
        shutil.copyfile(ROOT / "pyproject.toml", root / "pyproject.toml")
        for folder in ("tsunagi/shared", "lib/shared"):
            (root / folder).mkdir(parents=True)

        # The README test needs a repository. Keep the hook's Git index out of the copies.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "init", "--quiet", directory], env=env, check=True)
        # Capture each example separately. Only the real run writes a JUnit report.
        env["npm_config_node_options"] = "--test-reporter=spec --test-reporter-destination=stdout"

        def reject(command, cwd, path, source, diagnostic, policy):
            path.parent.mkdir(exist_ok=True)
            path.write_text(source, encoding="utf-8")
            result = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            path.unlink()
            if result.returncode != 1 or diagnostic not in result.stdout + result.stderr:
                output = f"{result.stdout}{result.stderr}\n" if result.returncode else ""
                sys.exit(
                    f"{output}Policy probe expected {diagnostic} and exit 1 on deliberately invalid "
                    f"code. {Path(command[0]).name} exited with {result.returncode}. "
                    f"Check {policy} and rerun python tools/check.py --client."
                )

        probe = root / "tsunagi/shared/probe.py"
        source = 'rights = ["read:cards" "read:notes"]\nname: str = 42\n'
        ruff = [*lint, "--output-format=json", str(probe)]
        reject(ruff, root, probe, source, "ISC004", "pyproject.toml [tool.ruff.lint]")
        reject(types, root, probe, source, "invalid-assignment", "pyproject.toml [tool.ty.rules]")

        # npm finds the installed tools in a parent folder of every copy.
        modules = Path(directory) / "node_modules"
        try:
            modules.symlink_to(CLIENT / "node_modules", target_is_directory=True)
        except OSError:  # Windows can refuse links.
            shutil.copytree(CLIENT / "node_modules", modules, symlinks=True)
        # Each mistake passes the earlier steps, so only the intended step can reject it.
        script = "the test script in packages/typescript/package.json"
        probes = (
            ("src/probe.ts", "export const a = 1", "Format issues", script),
            ("test/probe.ts", "export const a: string = 1;\n", "TS2322", f"{script} and tsconfig"),
            (
                "src/probe.ts",
                "void Promise.resolve(1);\n",
                "no-floating-promises",
                f"{script} and .oxlintrc.json",
            ),
            (
                "test/nested/probe.test.mjs",
                (
                    'import { test } from "node:test";\n\n'
                    'test("probe", () => {\n  throw new Error("failing-test-ran");\n});\n'
                ),
                "failing-test-ran",
                script,
            ),
        )

        def check_copy(name, source, diagnostic, policy):
            with TemporaryDirectory(dir=directory) as copy:
                shutil.copytree(root, copy, dirs_exist_ok=True)
                cwd = Path(copy) / "packages/typescript"
                reject([npm, "test"], cwd, cwd / name, source, diagnostic, policy)

        with ThreadPoolExecutor() as pool:
            jobs = [pool.submit(check_copy, *probe) for probe in probes]
            for job in jobs:  # Report failures in the original order.
                job.result()


def client_check(lint, types):
    npm = shutil.which("npm")
    if not npm or not shutil.which("node") or not (CLIENT / "node_modules").is_dir():
        sys.exit("Install Node and run npm ci in packages/typescript. See docs/development.md.")
    print("Building and testing the TypeScript client.", flush=True)
    with TemporaryDirectory() as directory:
        report = Path(directory) / "tests.xml"
        # npm gives this setting precedence over NODE_OPTIONS, which could filter tests.
        env = os.environ | {
            "npm_config_node_options": "--test-reporter=spec --test-reporter-destination=stdout "
            f'--test-reporter=junit --test-reporter-destination="{report.as_posix()}"'
        }
        # A shortened test script must never pass a stale build to the live test.
        for command in ([npm, "run", "clean"], [npm, "test"]):
            client = subprocess.run(command, cwd=CLIENT, env=env, check=False)
            if client.returncode:
                return client.returncode
        # Node exits 0 when no file matches. Test names are escaped, so this is a real element.
        if not report.is_file() or "<testcase " not in report.read_text(encoding="utf-8"):
            sys.exit(
                "npm test passed without running any client tests. Check the test script in "
                "packages/typescript/package.json and the names of the test files."
            )
        if not (CLIENT / "dist/index.js").is_file():
            sys.exit(
                "Missing client build. The live server test requires "
                "packages/typescript/dist/index.js."
            )
        print("Checking that deliberate mistakes fail.", flush=True)
        verify_policy(lint, types, npm)
    print("Policy examples passed.", flush=True)
    return 0


def backend_tests():
    print("Running backend and live client tests.", flush=True)
    env = os.environ.copy()
    env.pop("PYTEST_ADDOPTS", None)
    env.pop("TSUNAGI_UPDATE_OPENAPI", None)
    command = [sys.executable, "-m", "pytest", "-q", "-rsx"]
    # A pytest.ini or a filter saved in addopts must not narrow the full run.
    command += ["-c", "pyproject.toml", "-o", "addopts=--import-mode=importlib"]
    # Keep only the files of failed tests.
    command += ["-o", "tmp_path_retention_policy=failed"]
    if importlib.util.find_spec("xdist"):
        # More than 16 workers was slower on a machine with 32 threads.
        command += ["-p", "xdist", "-n", "auto", "--maxprocesses=16"]
    else:
        print("For a faster run: python -m pip install pytest-xdist", flush=True)
    return subprocess.run([*command, "tests"], cwd=ROOT, env=env, check=False).returncode


def ruff_files(root, lint, *, write):
    """Use the same existing files for lint, comma safety and formatting."""

    def discover(*options):
        output = subprocess.check_output([*lint, "--show-files", *options, "."], cwd=root)
        return {Path(os.fsdecode(line)).relative_to(root) for line in output.splitlines()}

    # The hook exports only the index. It has no .git directory and may contain .ignore.
    checkout = (root / ".git").exists()
    if write and not checkout:
        sys.exit("Use --write in a Git checkout so private files can be excluded.")

    candidates = discover("--no-respect-gitignore")
    if checkout:
        visible = discover()
        entries = subprocess.check_output(
            ["git", "ls-files", "-z", "-t", "--cached", "--others", "--exclude-standard"],
            cwd=root,
        )
        allowed = set()
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            tag, name = entry.split(b" ", 1)
            path = Path(os.fsdecode(name))
            # Git tags untracked files with '?'. These must be visible to both Git and Ruff.
            if tag != b"?" or path in visible:
                allowed.add(path)
        candidates &= allowed

    # Ruff follows file symlinks and expands arguments starting with @.
    paths = [f"./{path}" for path in sorted(candidates) if not (root / path).is_symlink()]
    if not paths:
        sys.exit("Ruff found no project files. Check the project configuration.")
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--client", action="store_true", help="Also verify policy, rebuild and test the client."
    )
    mode.add_argument(
        "--full",
        action="store_true",
        help="Also verify policy, rebuild and test the client, then run pytest.",
    )
    mode.add_argument(
        "--write", action="store_true", help="Format files after the other checks pass."
    )
    args = parser.parse_args()
    ruff = shutil.which("ruff")
    ty = shutil.which("ty")
    if not ruff or not ty:
        sys.exit("Activate the development environment with Ruff and ty. See docs/development.md.")
    if not (ROOT / "lib/shared").is_dir():
        sys.exit("Run `kiso vendor` to install the pinned web dependencies before checking types.")

    # Formatting can merge adjacent strings and hide a missing comma.
    config = ["--config", "pyproject.toml", "--no-cache", "--force-exclude"]
    lint = [ruff, "check", *config, "--quiet", "--no-fix", "--no-fix-only"]
    try:
        paths = ruff_files(ROOT, lint, write=args.write)
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        sys.exit(f"Cannot determine which files to check: {exc}")
    lint_result = subprocess.run([*lint, *paths], cwd=ROOT, check=False)
    errors = list(source_errors())
    if errors:
        print(*errors, sep="\n", file=sys.stderr)
    if lint_result.returncode or errors:
        return 1

    # Even a file-wide suppression must not let the formatter merge two permissions.
    commas = subprocess.run(
        [*lint, "--ignore-noqa", "--select", "ISC001,ISC004", *paths], cwd=ROOT, check=False
    )
    if commas.returncode == 1:
        sys.exit(
            "Remove the suppression. Separate distinct items with a comma or wrap "
            "one intentionally split string in parentheses."
        )
    if commas.returncode:
        return commas.returncode

    types = [
        ty,
        "check",
        "--python",
        sys.executable,
        "--error-on-warning",
        "--no-respect-ignore-files",
    ]
    # Reserve the success message for the end of the combined check.
    checked = subprocess.run(types, cwd=ROOT, stdout=subprocess.PIPE, check=False)
    if checked.returncode:
        sys.stderr.buffer.write(checked.stdout)
        return checked.returncode

    command = [ruff, "format", *config]
    if not args.write:
        command.append("--check")
    formatting = subprocess.run([*command, *paths], cwd=ROOT, check=False)
    if formatting.returncode == 1 and not args.write:
        sys.exit("Review the files above, then run python tools/check.py --write in your checkout.")
    if formatting.returncode:
        return formatting.returncode
    print(
        "Python style, shared types, architecture and registration passed.\n"
        "Shared client examples match the saved OpenAPI snapshot.",
        flush=True,
    )
    if not args.full:
        print(
            "The running API was not compared. Changed a route or schema? "
            "Run python -m pytest -q tests/test_openapi_snapshot.py",
            flush=True,
        )
    if args.client or args.full:
        result = client_check(lint, types)
        if result or args.client:
            return result
        return backend_tests()
    print(
        "Tests were not run. Use python tools/check.py --full for client and backend verification."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
