"""Open every page of a built site in Chromium and fail on what a broken page shows.

    python tools/check_site.py SITE_DIR

Each page is served from SITE_DIR, given time to draw, and every <details>
opened. It fails on a page error, a console error, or "[object " in the
page's text: a list of elements turned into text instead of inserted.
"""

import functools
import sys
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGES = ["index.html", "parity.html", "tools.html", "benchmarks.html", "roadmap.html"]


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def main():
    site = Path(sys.argv[1])
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(site)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    problems = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name in PAGES:
            page = browser.new_page()
            page.on("pageerror", lambda e, name=name: problems.append(f"{name}: {e}"))
            # A font or icon a sandbox can't fetch isn't the page's fault; its own scripts' errors are.
            page.on(
                "console",
                lambda m, name=name: (
                    m.type == "error"
                    and "net::" not in m.text
                    and problems.append(f"{name}: console: {m.text}")
                ),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/{name}")
            page.wait_for_timeout(1500)
            page.eval_on_selector_all("details", "all => all.forEach(d => { d.open = true; })")
            text = page.inner_text("body")
            if "[object " in text:
                at = text.index("[object ")
                problems.append(f"{name}: shows {text[max(0, at - 60) : at + 40]!r}")
            page.close()
        browser.close()
    server.shutdown()
    if problems:
        sys.exit("\n".join(problems))
    print(f"{len(PAGES)} pages fine")


if __name__ == "__main__":
    main()
