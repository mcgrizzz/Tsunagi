"""The site without scripts: what a search engine's or an assistant's fetcher reads."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RELEASE = {
    "tag": "v9.9.9",
    "date": "2026-01-01",
    "url": "https://example.com",
    "summary": "A release.",
    "sections": [{"name": "Changes", "items": [{"title": "One thing", "text": "It changed."}]}],
}


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"tools/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    build_site, out = _load("build_site"), tmp_path_factory.mktemp("site") / "site"
    build_site.releases = lambda: [RELEASE]
    build_site.build(out)
    return out


def test_every_marker_is_filled(site):
    for page in site.glob("*.html"):
        text = page.read_text(encoding="utf-8")
        assert "<!--static:" not in text, page.name
        assert text.count('rel="canonical"') == 1, page.name


def test_the_pages_hold_their_data_without_scripts(site):
    def page(name):
        return (site / f"{name}.html").read_text(encoding="utf-8")

    def data(name):
        return json.loads((site / f"data/{name}.json").read_text(encoding="utf-8"))

    parity, tools, benchmarks = page("parity"), page("tools"), page("benchmarks")
    for action in data("parity")["actions"]:
        assert f"<td>{action['name']}</td>" in parity
        assert not action["route"] or action["route"] in parity
    for tool in data("tools")["tools"]:
        assert f'id="tool-{tool["id"]}"' in tools
    for workload in data("benchmarks")["runs"][0]["workloads"]:
        assert workload["name"] in benchmarks
    assert "One thing" in page("roadmap") and "Read-only" in page("index")


def test_the_reference_lists_every_operation(tmp_path):
    snapshot = ROOT / "tests/snapshots/openapi.json"
    _load("build_api_reference").build(snapshot, "9.9.9", tmp_path)
    text = (tmp_path / "index.html").read_text(encoding="utf-8")
    for path, operations in json.loads(snapshot.read_text(encoding="utf-8"))["paths"].items():
        for method in operations:
            assert f"<code>{method.upper()} {path}</code>" in text
