"""Build the public API reference: the local reference page, read-only, over a
release's API description. The site workflow (.github/workflows/site.yml)
publishes it to GitHub Pages under /reference/; run it yourself to look at the
result:

    python tools/build_api_reference.py --version 0.6.0 --out site
    python -m http.server -d site

The page is Scalar with the settings the add-on serves at http://127.0.0.1:7777/
(tsunagi/http/playground.py), except that it can't send requests: a page on
another website can't reach your Anki, and Tsunagi refuses websites you haven't
allowed. The description's introduction says so and where to send them instead.
"""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import site_static

ROOT = Path(__file__).resolve().parents[1]
LOCAL_LINKS = "[Swagger](/docs) · [ReDoc](/redoc) · [OpenAPI JSON](/openapi.json)"


def playground():
    """tsunagi/http/playground.py alone: it's plain strings, and importing the
    tsunagi package would need Anki."""
    spec = importlib.util.spec_from_file_location("playground", ROOT / "tsunagi/http/playground.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(snapshot: Path, version: str, out: Path) -> None:
    schema = json.loads(snapshot.read_text(encoding="utf-8"))
    description = schema["info"]["description"]
    if LOCAL_LINKS not in description:
        raise SystemExit("The API description's local links changed; update LOCAL_LINKS.")
    schema["info"]["version"] = version
    # The examples' address: Tsunagi's default. The local page uses its own.
    schema["servers"] = [
        {"url": "http://127.0.0.1:7777", "description": "Tsunagi on this computer"}
    ]
    schema["info"]["description"] = (
        f"> **Tsunagi {version}, read-only.** To send requests, install Tsunagi and open "
        "<http://127.0.0.1:7777/> while Anki runs: the same reference, sending real requests "
        "to your collection.\n\n"
        + description.replace(
            LOCAL_LINKS,
            "[OpenAPI JSON](openapi.json) · "
            "[Tsunagi on GitHub](https://github.com/mcgrizzz/Tsunagi)",
        )
    )

    html = playground().PLAYGROUND_HTML
    site_bar_style = (
        "body { margin: 0; } #loading { padding: 24px; font: 16px system-ui; }\n"
        "    #plain { max-width: 70ch; padding: 0 24px 48px; font: 16px/1.55 system-ui; overflow-wrap: anywhere; } #plain pre { overflow-x: auto; }\n"
        "    :root { color-scheme: light dark; } :root[data-theme='light'] { color-scheme: light; } :root[data-theme='dark'] { color-scheme: dark; }\n"
        "    .tsunagi-bar { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; "
        "padding: 8px 16px; font: 14px/1.4 system-ui, -apple-system, sans-serif; "
        "border-bottom: 1px solid #dde3ec; background: #f3f5f8; color: #59647a; }\n"
        "    .tsunagi-bar a { color: inherit; text-decoration: none; white-space: nowrap; }\n"
        "    .tsunagi-bar a:hover { color: #24478f; text-decoration: underline; }\n"
        "    .tsunagi-bar .brand { font-weight: 600; color: #172033; }\n"
        "    .tsunagi-bar [aria-current] { font-weight: 600; color: #172033; white-space: nowrap; }\n"
        "    @media (prefers-color-scheme: dark) { :root:not([data-theme='light']) .tsunagi-bar { "
        "background: #0f1420; border-color: #283246; color: #9aa5ba; } "
        ":root:not([data-theme='light']) .tsunagi-bar .brand, :root:not([data-theme='light']) .tsunagi-bar [aria-current] { color: #e5e9f2; } "
        ":root:not([data-theme='light']) .tsunagi-bar a:hover { color: #8eaef0; } }\n"
        "    :root[data-theme='dark'] .tsunagi-bar { background: #0f1420; border-color: #283246; color: #9aa5ba; }\n"
        "    :root[data-theme='dark'] .tsunagi-bar .brand, :root[data-theme='dark'] .tsunagi-bar [aria-current] { color: #e5e9f2; }\n"
        "    :root[data-theme='dark'] .tsunagi-bar a:hover { color: #8eaef0; }"
    )
    site_bar_html = (
        '  <nav class="tsunagi-bar" aria-label="Main">'
        '<a class="brand" href="../">← <span lang="ja">繋ぎ</span> Tsunagi</a>'
        '<a href="../parity.html">AnkiConnect parity</a>'
        '<a href="../tools.html">Tested tools</a>'
        '<a href="../benchmarks.html">Benchmarks</a>'
        '<a href="../roadmap.html">Roadmap &amp; releases</a>'
        '<span aria-current="page">API reference</span>'
        '<a href="https://github.com/mcgrizzz/Tsunagi">GitHub</a>'
        "</nav>\n"
        '  <div id="loading">'
    )
    theme_init = (
        '<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,'
        "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
        "%3Crect width='32' height='32' rx='7' fill='%2324478f'/%3E"
        "%3Ctext x='16' y='23' text-anchor='middle' font-size='20' fill='%23fff' font-family='sans-serif'%3E繋%3C/text%3E"
        '%3C/svg%3E">\n'
        "  <script>try{var t=localStorage.getItem('tsunagi-theme');if(t)document.documentElement.dataset.theme=t;}catch(e){}</script>\n"
        f"  <title>Tsunagi {version} API reference</title>"
    )
    replacements = {
        "url: '/openapi.json',": "url: 'openapi.json',",
        "baseServerURL: window.location.origin,": "baseServerURL: 'http://127.0.0.1:7777',\n"
        "        hideTestRequestButton: true,\n"
        "        darkMode: (document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark',",
        '<a href="/docs">Swagger</a> · <a href="/redoc">ReDoc</a> · <a href="/openapi.json">OpenAPI JSON</a>': '<a href="openapi.json">OpenAPI JSON</a>',
        "<title>Tsunagi API reference</title>": theme_init,
        "body { margin: 0; } #loading { padding: 24px; font: 16px system-ui; }": site_bar_style,
        '  <div id="loading">': site_bar_html,
        '  <div id="app"></div>': f'  <main id="plain">\n{site_static.reference(schema)}\n  </main>\n  <div id="app"></div>',
        "if (window.Scalar) {": "if (window.Scalar) {\n      document.getElementById('plain').hidden = true;",
        "</head>": '  <meta name="description" content="Every route of Tsunagi\'s local HTTP API for Anki: parameters, answers, permissions and examples.">\n'
        f'  <link rel="canonical" href="{site_static.URL}reference/">\n'
        '  <link rel="alternate" type="application/vnd.oai.openapi+json" href="openapi.json" title="OpenAPI description">\n</head>',
    }
    for old, new in replacements.items():
        if old not in html:
            raise SystemExit(
                f"The local reference page changed; update build_api_reference.py ({old!r})."
            )
        html = html.replace(old, new)

    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(html, encoding="utf-8")
    (out / "openapi.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--version", required=True, help="the release the description is from, such as 0.6.0"
    )
    parser.add_argument("--snapshot", type=Path, default=ROOT / "tests/snapshots/openapi.json")
    parser.add_argument("--out", type=Path, default=ROOT / "site")
    args = parser.parse_args()
    build(args.snapshot, args.version, args.out)
    print(f"Wrote {args.out}/index.html and {args.out}/openapi.json")
