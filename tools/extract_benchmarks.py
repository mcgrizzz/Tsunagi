"""
Add one benchmark run to website/data/benchmarks.json, the site's history of
runs, from the client-workload reports in dist/benchmarks/
(tools/benchmark_workloads.py): the versions measured, the collection's size,
and per workload and API, the
median, every timed trial, requests and bytes, and (from reports that log
them) the median trial's requests in order. Leaves out what the reports hold
about the profile: its name, result samples drawn from its notes, and the note
IDs in request paths.

    python tools/extract_benchmarks.py --date 2026-11-27 --tsunagi 0.7.8 --anki 26.09.4 --ankiconnect "AnkiWeb, 22 Nov 2026" \
        --conditions "Other add-ons off, Anki minimized (tools/bench_switch.py)"

An API whose own version didn't change can take its results from an earlier
run, `--reuse AnkiConnect=2026-11-28`, if nothing else a measurement depends
on changed either (`check_reuse`); the run then says so.
"""
import argparse
import json
import re
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.benchmark_workloads import TIMEOUT, WORKLOADS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "website/data/benchmarks.json"
# Report name -> the name the site shows.
IMPLEMENTATIONS = {"upstream": "AnkiConnect", "shim": "AnkiConnect Shim", "native": "Tsunagi API"}
IMPL = {label: impl for impl, label in IMPLEMENTATIONS.items()}
# What a workload's request count grows with: a key of the run's collection size.
SCALES = {w.name: w.scales_with for w in WORKLOADS}
# Which of the run's versions is the API's own.
OWN_VERSION = {"AnkiConnect": "ankiconnect", "AnkiConnect Shim": "tsunagi", "Tsunagi API": "tsunagi"}


def reports(impl: str, date: str) -> list:
    """The API's reports for a date (workloads-<impl>-<date>*.json), oldest first:
    a run stopped by a failure can be finished or retried in a later report."""
    paths = (ROOT / "dist/benchmarks").glob(f"workloads-{impl}-{date}*.json")
    found = sorted((json.loads(p.read_text(encoding="utf-8")) for p in paths), key=lambda r: r["started_at"])
    if not found:
        raise SystemExit(f"No {impl} report for {date} in dist/benchmarks")
    return found


def report_inputs(report: dict) -> dict:
    """What a report's times depend on besides the API, Anki and the collection."""
    return {"benchmark runner": report["source_sha256"], "machine": report["platform"],
            "runner's Python": report["python"]}


def check_reuse(run: dict, reuse: dict, by_label: dict) -> dict:
    """Where each reused API's reports are: the date it was measured, following a
    run that reused it in turn. Stops, naming what changed, unless the earlier
    run had the same Anki, conditions, API version and collection, and its
    reports the same runner and machine as this run's new ones. The collection
    is the run's, not the reused reports': since its October 2026 rewrite,
    AnkiConnect leaves set-due-date and reschedule entries out of the reviews
    it counts, so its reports show fewer reviews for the same collection."""
    old_runs = {r["measured"]: r for r in json.loads(OUT.read_text(encoding="utf-8"))["runs"]} if OUT.exists() else {}
    found_new = [r for label, found in by_label.items() if label not in reuse for r in found]
    new = [report_inputs(r) for r in found_new]
    if not new:
        raise SystemExit(f"Nothing was measured on {run['measured']}: reuse is for the APIs that didn't change")
    problems, measured = [], {}
    for label, date in reuse.items():
        old = old_runs.get(date)
        if old is None:
            raise SystemExit(f"{label}: no run measured on {date} in {OUT.relative_to(ROOT)}")
        measured[label] = old.get("reused", {}).get(label, date)
        problems += [f"{label}: {key} was {old.get(key)!r} on {date}, now {run[key]!r}"
                     for key in ("anki", "conditions", OWN_VERSION[label]) if old.get(key) != run[key]]
        if any(r.get("collection") != old.get("collection") for r in found_new):
            problems.append(f"{label}: the collection isn't the size it was on {date}")
        for then in map(report_inputs, reports(IMPL[label], measured[label])):
            problems += [f"{label}: the {key} isn't the one of this run's reports"
                         for key in then if any(then[key] != now[key] for now in new)]
    if problems:
        raise SystemExit("Can't reuse; measure it again:\n  " + "\n  ".join(dict.fromkeys(problems)))
    return measured


def extract(date: str, tsunagi: str, anki: str, ankiconnect: str, conditions: str, reuse: dict | None = None) -> dict:
    """One run: every report for the date, per API, or for a reused API
    (`reuse`, name -> run date) the reports it was measured in. A workload with
    no timed trial anywhere is kept as failed, with why; a later report's
    measurement replaces an earlier one's."""
    run = {"measured": date, "tsunagi": tsunagi, "anki": anki, "ankiconnect": ankiconnect, "conditions": conditions}
    reuse = reuse or {}
    by_label = {label: reports(impl, date) for impl, label in IMPLEMENTATIONS.items() if label not in reuse}
    if reuse:
        run["reused"] = check_reuse(run, reuse, by_label)
        by_label |= {label: reports(IMPL[label], measured) for label, measured in run["reused"].items()}
    workloads, size, limits = {}, None, []
    for label in IMPLEMENTATIONS.values():
        for report in by_label[label]:
            # Older reports have only the note count.
            size = report.get("collection") or size or {"notes": report.get("baseline_notes")}
            limits = report["limits"]
            for w in report["workloads"]:
                entry = workloads.setdefault(w["workload"], {"name": w["workload"], "results": {},
                                                             "scales_with": SCALES.get(w["workload"])})
                entry["source"] = w["source"]   # a re-run's description is the one its times go with
                timed = w["trials"][1:]   # the first run warms up; medians leave it out
                if not timed:
                    timeout = report["config"].get("timeout", TIMEOUT)
                    if "median_ms" not in entry["results"].get(label, {}):   # a later failure replaces an earlier one, never a time
                        entry["results"][label] = {"failed": failed(report.get("failure", ""), timeout)}
                    continue
                middle = sorted(timed, key=lambda t: t["elapsed_ms"])[len(timed) // 2]
                entry["results"][label] = {
                    "median_ms": round(w["median_ms"], 1),
                    "trials_ms": [round(t["elapsed_ms"], 1) for t in timed],
                    "requests": timed[0]["requests"],
                    "response_bytes": timed[0]["response_bytes"],
                }
                if "request_log" in middle:
                    entry["results"][label]["log"] = [
                        {"what": re.sub(r"/\d+", "/{id}", r["what"].split("?")[0]), "start_ms": round(r["start_ms"], 1),
                         "end_ms": round(r["end_ms"], 1), "bytes": r["bytes"]} for r in middle["request_log"]]
    return {**run, "collection": size, "limits": limits, "workloads": list(workloads.values())}


def failed(failure: str, timeout: float) -> str:
    """Why a run stopped, as the site says it."""
    if "'outcome': 'timeout'" in failure:
        return f"no answer within {timeout:g} s"
    return failure or "the run stopped before a timed trial"


def save(run: dict) -> None:
    """Add the run to the site's history, replacing one from the same date; newest first."""
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"runs": []}
    runs = [r for r in old.get("runs", [old] if "workloads" in old else []) if r["measured"] != run["measured"]]
    runs = sorted(runs + [run], key=lambda r: r["measured"], reverse=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"runs": runs}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--date", required=True)
    parser.add_argument("--tsunagi", required=True)
    parser.add_argument("--anki", required=True)
    parser.add_argument("--ankiconnect", required=True, help="which AnkiConnect build, as the site names it")
    parser.add_argument("--conditions", required=True,
                        help="the state Anki was measured in (other add-ons, window), as the site says it")
    parser.add_argument("--reuse", action="append", default=[], metavar="API=DATE",
                        help=f"take an API's results from the run of that date; API is one of {', '.join(IMPL)}")
    args = parser.parse_args()
    reuse = dict(r.split("=", 1) for r in args.reuse)
    if set(reuse) - set(IMPL):
        parser.error(f"--reuse names an API that isn't one of {', '.join(IMPL)}")
    save(extract(args.date, args.tsunagi, args.anki, args.ankiconnect, args.conditions, reuse))
