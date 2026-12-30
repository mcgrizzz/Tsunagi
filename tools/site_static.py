"""The site's facts as plain HTML, written into its pages by tools/build_site.py.

The pages' scripts draw their tables and charts from data/*.json. Search
engines' and AI assistants' fetchers mostly don't run scripts, and on a slow
connection a visitor waits for them too. So each `<!--static:name-->` marker in
website/*.html is filled here from the same data; the script then replaces it
with the interactive version. Also writes sitemap.xml and llms.txt.
"""

import html
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "https://mcgrizzz.github.io/Tsunagi/"
BLOB = "https://github.com/mcgrizzz/Tsunagi/blob/main/"
RAW = "https://raw.githubusercontent.com/mcgrizzz/Tsunagi/main/"
PAGES = ["index", "parity", "tools", "benchmarks", "roadmap"]
APIS = ["AnkiConnect", "AnkiConnect Shim", "Tsunagi API"]
KINDS = [("mining", "Mining and dictionaries"), ("sync", "Note sync"), ("other", "Other tools")]
STATES = [("now", "Building now"), ("next", "Next"), ("done", "Recently done")]
# What each benchmark workload does, in a few words; one without a name here shows its own.
JOBS = {
    "lookup_duplicates": "Check a popup's words for duplicates",
    "lookup_duplicates_all_models": "The same check across all note types",
    "mine_with_media": "Add a word with audio and a picture",
    "update_last_mined": "Add a screenshot to the last note",
    "known_words_snapshot": "Refresh the list of known words",
    "mined_words_cache": "Build the list of mined words",
    "change_poll": "Check for changed cards",
    "note_type_fields": "Read the fields of 20 note types",
    "review_history": "Review history of one deck",
    "review_history_all": "Review history of all decks",
    "mine_session": "Mine ten words",
    "client_settings": "Open the Anki settings",
    "sync_notes_batch": "Sync a file of 20 notes",
    "first_page_cards": "Show the first ten new cards",
    "enrich_mined_note": "Fill in the note just mined",
    "popup_mine": "Look up a word and mine it",
    "stats_refresh": "Refresh a study widget",
    "known_words_import": "Import a deck's known words",
    "bulk_add_notes": "Add an episode's 150 words",
}
MARKER = re.compile(r"<!--static:([a-z-]+)-->")

esc = html.escape


def doc(path):
    return (ROOT / path).read_text(encoding="utf-8")


def prose(text, folder="docs/"):
    """The docs' inline Markdown as HTML (site.js's `prose`), its relative links pointing at GitHub."""

    def link(m):
        href = m.group(2)
        if href.startswith("#"):
            return m.group(1)
        if not href.startswith("http"):
            href = BLOB + str((Path("/") / folder / href).resolve())[1:]
        return f'<a href="{href}">{m.group(1)}</a>'

    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc(text, quote=False))
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)


def section(path, heading):
    """The text under a heading of a Markdown file, up to the next one of its level or higher."""
    level = heading.split(" ", 1)[0]
    found = re.search(
        rf"^{re.escape(heading)}\n(.*?)(?=^#{{1,{len(level)}}} |\Z)", doc(path), re.M | re.S
    )
    if not found:
        raise SystemExit(f"{path} has no section {heading!r}; update tools/site_static.py.")
    return found.group(1)


def rows(markdown):
    """A Markdown table's body rows."""
    lines = [line for line in markdown.splitlines() if line.startswith("|")][2:]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]


def bullets(markdown):
    return [
        " ".join(b.split()) for b in re.findall(r"^- (.*?)(?=^- |^\S|^$|\Z)", markdown, re.M | re.S)
    ]


def ms(n):
    if n >= 10000:
        return f"{n / 1000:,.1f} s"
    return f"{int(n + 0.5):,} ms" if n >= 100 else f"{n:.1f} ms"  # halves up, as site.js rounds


def times(x):
    return f"{x:.0f}×" if x >= 10 else f"{x:.1f}×"


def table(head, body, cls="plain"):
    cells = "".join(f"<th>{h}</th>" for h in head)
    lines = "".join(f"<tr>{''.join(f'<td>{c}</td>' for c in row)}</tr>\n" for row in body)
    return (
        f'<div class="table-wrap"><table class="{cls}"><thead><tr>{cells}</tr></thead>'
        f"<tbody>\n{lines}</tbody></table></div>"
    )


def cards(items):
    return "".join(
        f'<div class="card"><div class="k">{k}</div><div class="v">{v}</div><div class="s">{s}</div></div>'
        for k, v, s in items
    )


def gain(workload, api):
    r = workload["results"]
    fast, slow = r[api].get("median_ms"), r["AnkiConnect"].get("median_ms")
    return slow / fast if fast and slow else None


def keyless(setting):
    """The default role of a no_key_*_role setting, from its row in config.md."""
    found = re.search(rf"^\|.*\| `{setting}` \| (.+?) \|$", doc("config.md"), re.M)
    if not found:
        raise SystemExit(f"config.md has no row for {setting}; update tools/site_static.py.")
    return found.group(1)


def home(d):
    s, session = d["summary"], d["session"]
    ac, shim, own = (s["mine_session"][api] for api in APIS)
    return {
        "anki": s["anki"],
        "hub-parity": f"{s['parity']['implemented']} <small>of {s['parity']['actions']} actions</small>",
        "hub-tools": f"{s['tools']['count']} <small>tools · {s['tools']['requests']} requests checked</small>",
        "hub-bench": f"{times(ac['median_ms'] / shim['median_ms'])} <small>faster mining for free</small>"
        f'<small class="more">{times(ac["median_ms"] / own["median_ms"])} in apps that use Tsunagi\'s API</small>',
        "hub-roadmap": f"{esc(s['version'])} <small>released {s['released']}</small>",
        "session": "<p>Yomitan mining ten words, the middle of "
        f"{len(session['results']['AnkiConnect']['trials_ms'])} timed runs:</p><ul>"
        f"<li>AnkiConnect: {ac['requests']} requests, {ms(ac['median_ms'])}.</li>"
        "<li>Tsunagi's AnkiConnect shim, with no change to Yomitan: the same "
        f"{shim['requests']} requests, {ms(shim['median_ms'])}, "
        f"{times(ac['median_ms'] / shim['median_ms'])} faster than AnkiConnect.</li>"
        f"<li>The Tsunagi API, for a tool written for it: {own['requests']} requests, "
        f"{ms(own['median_ms'])}, {times(ac['median_ms'] / own['median_ms'])} faster.</li></ul>",
        "roles": table(
            ["Role", "Allows"],
            [
                [f"<strong>{r}</strong>", prose(allows)]
                for r, allows in rows(section("config.md", "## Roles").split("<details>")[0])
            ],
        )
        + f'<p class="roles-note">Without a key, programs on this computer get <strong>{keyless("no_key_local_role")}</strong> '
        f'and other devices get <strong>{keyless("no_key_remote_role")}</strong>. A role can be changed or added in Tsunagi\'s settings (<a href="{BLOB}config.md#roles">roles</a>).</p>',
    }


def parity(d):
    actions, broken = d["parity"]["actions"], d["parity"]["broken"]
    names = {t["id"]: t["name"] for t in d["tools"]}
    fixed = [b for b in broken if not b["kept"]]
    by_hand = sum(a["tested"] == "hand" for a in actions)
    used = sum(bool(a["tools"]) for a in actions)
    done = sum(a["status"] == "implemented" for a in actions)

    def needs(a):
        if a["permission"] == "public":
            return "nothing"
        return a["permission"] if a["name"] != "multi" else "what each action it carries needs"

    body = ""
    for group in dict.fromkeys(a["group"] for a in actions):
        mine = [a for a in actions if a["group"] == group]
        body += (
            f'<tbody class="group"><tr><th colspan="4">{esc(group)} actions<span>{len(mine)}</span></th></tr></tbody>\n'
            "<tbody>\n"
        )
        for a in mine:
            n = len(a["tools"])
            used_by = f"{n} tool" + "s" * (n > 1) if n else "–"
            tested = "✓ by hand" if a["tested"] == "hand" else "✓"
            route = f"<code>{esc(a['route'])}</code>" if a["route"] else "none"
            who = ", ".join(esc(names[t]) for t in a["tools"]) or "none of the tested tools"
            body += (
                f'<tr class="row"><td>{a["name"]}</td><td class="ok">{tested}</td>'
                f'<td class="used">{used_by}</td><td class="way">{route}</td></tr>\n'
                f'<tr class="more no-js"><td colspan="4">{prose(a["notes"]) or "As AnkiConnect does."} '
                f"Needs: {needs(a)}. Used by: {who}. Tsunagi API way: {route} {prose(a['how'] or '')}</td></tr>\n"
            )
        body += "</tbody>\n"

    def bug(b):
        points = "".join(f"<li>{prose(p)}</li>" for p in b["points"])
        return (
            f'<div class="bug"><b>{prose(b["title"])}</b>'
            + (f"<p>{prose(b['text'])}</p>" if b["text"] else "")
            + (f"<ul>{points}</ul>" if points else "")
            + "</div>"
        )

    return {
        "stats": cards(
            [
                (
                    "Actions answered",
                    f"{done} of {len(actions)}",
                    "every action in AnkiConnect's code",
                ),
                (
                    "Tested",
                    f"{len(actions)} of {len(actions)}",
                    f"{len(actions) - by_hand} by the test suite, {by_hand} by hand",
                ),
                (
                    "AnkiConnect bugs fixed",
                    len(fixed),
                    f"{len(broken) - len(fixed)} quirks kept on purpose",
                ),
                (
                    "Used by the tested tools",
                    f"{used} of {len(actions)}",
                    f"the actions {len(names)} real tools send",
                ),
            ]
        ),
        "actions": body,
        "differences": "<ul>"
        + "".join(
            f"<li>{prose(b)}</li>"
            for b in bullets(
                section("docs/ankiconnect_parity.md", "## Differences you might notice")
            )
        )
        + "</ul>",
        "fixed": "".join(map(bug, fixed)),
        "kept": "".join(bug(b) for b in broken if b["kept"]),
    }


def tools(d):
    rows_ = sorted(d["tools"], key=lambda t: (-(t["stars"] or -1), t["name"]))
    requests = {t["id"]: sum(a["requests"] for a in t["actions"]) for t in rows_}

    def speed(t):
        own, shim = ((t.get("benchmarks") or {}).get(k) or [] for k in ("own", "shim"))
        gains = [x for _, x in (own if t["tsunagi"] and own else shim)]
        if not gains:
            return ""
        lo, hi = times(min(gains)), times(max(gains))
        return (lo if lo == hi else f"{lo[:-1]}–{hi}") + " faster than AnkiConnect"

    def tool(t):
        icon = (
            f'<img class="icon" src="{t["icon"]}" alt="" width="20" height="20">'
            if t["icon"]
            else ""
        )
        fast = ("Tsunagi integration · " if t["tsunagi"] and speed(t) else "") + speed(t)
        unchecked = f" Sent, not checked: {', '.join(t['untested'])}." if t["untested"] else ""
        return (
            f'<article class="tool" id="tool-{t["id"]}"><div class="who">{icon}<a class="name" href="{esc(t["repo"])}">{esc(t["name"])}</a>'
            f'<span class="about">{esc(t["about"])}</span></div><div class="state"><div class="works">{t["works"]}</div>'
            + (f'<span class="speed">{fast}</span>' if fast else "")
            + (f'<div class="note">{prose(t["note"])}</div>' if t["note"] else "")
            + f'<div class="meta">{requests[t["id"]]} requests checked · {t["compared"]["says"]}</div></div>'
            f'<div class="details no-js">AnkiConnect actions it sends: {", ".join(a["name"] for a in t["actions"])}.{unchecked}</div></article>\n'
        )

    known = {a["name"] for a in d["parity"]["actions"]}  # not a tool's calls to its own add-on
    sent = known & {a["name"] for t in rows_ for a in t["actions"]}
    return {
        "stats": cards(
            [
                (
                    "Tools that work",
                    f"{len(rows_)} of {len(rows_)}",
                    "with every request in the code reviewed",
                ),
                ("Requests checked", sum(requests.values()), "on every change to Tsunagi"),
                (
                    "Different actions they send",
                    len(sent),
                    f"of AnkiConnect's {len(d['parity']['actions'])}",
                ),
                (
                    "Newest review of a tool's code",
                    max(t["read"] for t in rows_),
                    "an automated check looks for newer code every day",
                ),
            ]
        ),
        "tools": "".join(
            f'<section class="group"><h3>{title}</h3>{"".join(tool(t) for t in rows_ if t["kind"] == kind)}</section>'
            for kind, title in KINDS
        ),
    }


def overview(workloads):
    """Every workload on one log scale, 1 ms to 1,000 s, as a table that is also the chart."""
    marks = {"AnkiConnect": "m-ac", "AnkiConnect Shim": "m-shim", "Tsunagi API": "m-ts"}
    ticks = ("1 ms", "10 ms", "100 ms", "1 s", "10 s", "100 s", "1,000 s")

    def at(n):
        return f"{min(max(math.log10(n), 0), 6) / 6 * 100:.1f}%"

    def tools_of(w):
        names = w["source"].split(":")[0].split(" / ")
        return ", ".join(names[:2]) + (f" and {len(names) - 2} more" if len(names) > 2 else "")

    def row(w):
        took = {api: w["results"][api].get("median_ms") for api in APIS}
        known = [n for n in took.values() if n]
        dots = "".join(
            f'<i class="m {marks[api]}" style="left:{at(n)}"></i>' for api, n in took.items() if n
        )
        lo, hi = math.log10(min(known)) / 6 * 100, math.log10(max(known)) / 6 * 100
        return (
            f'<tr role="row"><th role="rowheader" scope="row" class="job"><a href="#wl-{w["name"]}">{esc(JOBS.get(w["name"], w["name"]))}</a>'
            f"<small>{esc(tools_of(w))}</small></th>"
            f'<td role="cell" class="plot"><span class="line"><s style="left:{lo:.1f}%;width:{hi - lo:.1f}%"></s>{dots}</span></td>'
            + "".join(
                f'<td role="cell" class="n">{ms(n) if n else "no answer"}</td>'
                for n in took.values()
            )
            + "</tr>\n"
        )

    scale = "".join(f'<i style="left:{k / 6 * 100:.1f}%">{t}</i>' for k, t in enumerate(ticks))
    ordered = sorted(
        workloads, key=lambda w: -(w["results"]["AnkiConnect"].get("median_ms") or math.inf)
    )
    return (
        '<table class="waits" role="table"><thead role="rowgroup"><tr role="row"><th role="columnheader" class="job">Job</th>'
        f'<th role="columnheader" class="plot" aria-label="Time, on a log scale"><span class="scale">{scale}</span></th>'
        + "".join(
            f'<th role="columnheader" class="n"><i class="m {marks[api]}"></i>{api.replace("AnkiConnect Shim", "Shim")}</th>'
            for api in APIS
        )
        + f'</tr></thead><tbody role="rowgroup">\n{"".join(map(row, ordered))}</tbody></table>'
    )


def benchmarks(d):
    run = d["run"]
    workloads = sorted(run["workloads"], key=lambda w: -(gain(w, "Tsunagi API") or 0))

    def cell(w, api):
        r = w["results"][api]
        if r.get("failed"):
            return "no answer"
        faster = (
            ""
            if api == "AnkiConnect"
            else f", {times(gain(w, api))} faster"
            if gain(w, api)
            else ""
        )
        return f"{ms(r['median_ms'])} ({r['requests']} request{'s' * (r['requests'] != 1)}{faster})"

    size = run.get("collection") or {}
    return {
        "overview": overview(run["workloads"]),
        "run": f"<p>Measured {run['measured']} with Tsunagi {esc(run['tsunagi'])} on Anki {esc(run['anki'])}, against AnkiConnect "
        f"({esc(run.get('ankiconnect') or 'version not recorded')}). The collection has "
        + ", ".join(f"{n:,} {k.replace('_', ' ')}" for k, n in size.items() if isinstance(n, int))
        + f". {esc(run.get('conditions') or '')}</p>",
        "workloads": table(
            ["Workload", *APIS],
            [
                [f"<code>{w['name']}</code> {esc(w['source'])}", *(cell(w, api) for api in APIS)]
                for w in workloads
            ],
        ),
    }


def roadmap(d):
    releases, items, s = d["releases"], d["roadmap"], d["summary"]

    def item(i):
        shipped = f" ({i['release']})" if i.get("release") else ""
        return (
            f'<div class="item"><b>{esc(i["title"])}{shipped}</b><p>{prose(i["about"])}</p></div>'
        )

    def release(r):
        changes = "".join(
            f"<h4>{esc(sec['name'])}</h4><ul>"
            + "".join(
                f"<li><strong>{prose(i['title'])}.</strong> {prose(i['text'])}</li>"
                for i in sec["items"]
            )
            + "</ul>"
            for sec in r["sections"]
            if sec["items"]
        )
        return (
            f'<li class="tl"><div class="body"><h3><a href="{r["url"]}">{r["tag"]}</a></h3><div class="meta">{r["date"]}</div>'
            f"<p>{prose(r['summary'])}</p>"
            + (f"<details><summary>What changed</summary>{changes}</details>" if changes else "")
            + "</div></li>\n"
        )

    return {
        "stats": cards(
            [
                ("Latest release", releases[0]["tag"], releases[0]["date"]),
                ("Releases", len(releases), f"since {releases[-1]['date']}"),
                (
                    "Works with",
                    f"Anki {s['anki']}+",
                    "Anki updates it from AnkiWeb, like any add-on",
                ),
            ]
        ),
        "road": "".join(
            f"<div><h3>{title}</h3>{''.join(item(i) for i in items if i['state'] == state)}</div>"
            for state, title in STATES
        ),
        "releases": "".join(map(release, releases)),
    }


def llms(d):
    """llms.txt (llmstxt.org): the few facts an assistant needs first, then where the rest is. The docs' list and
    descriptions are docs/README.md's own."""
    s = d["summary"]
    ac, shim, own = (s["mine_session"][api]["median_ms"] for api in APIS)
    out = [
        "# Tsunagi",
        "",
        (
            f"> An Anki Desktop add-on (Anki {s['anki']} or newer; latest version {s['version']}) with a local HTTP API for the "
            f"collection. It answers all {s['parity']['actions']} AnkiConnect actions, so tools built for AnkiConnect keep working, and adds its own REST API under `/v1`."
        ),
        "",
        "- Install: Anki → Tools → Add-ons → Get Add-ons, code `666370974`, then restart Anki.",
        (
            "- Address: `http://127.0.0.1:7777`. After **Take over** from an installed AnkiConnect, its address instead, "
            "normally `http://127.0.0.1:8765`. Both APIs share the one port."
        ),
        (
            f"- Speed: mining ten words with Yomitan took {ms(ac)} through AnkiConnect, {ms(shim)} through Tsunagi with no change "
            f"to Yomitan, and {ms(own)} through Tsunagi's own API."
        ),
        "- AnkiConnect's newer JSON-RPC API (`/api/v1`) isn't answered.",
        "",
        "## Site",
        "",
        f"- [Tested tools]({URL}tools.html): {s['tools']['count']} AnkiConnect tools checked request by request",
        f"- [AnkiConnect parity]({URL}parity.html): every action, its permission and its Tsunagi API route",
        f"- [Benchmarks]({URL}benchmarks.html): real tools' work timed three ways",
        f"- [Roadmap and releases]({URL}roadmap.html)",
        f"- [OpenAPI description]({URL}reference/openapi.json): every route, schema and permission",
    ]
    index = doc("docs/README.md").split("## Work on Tsunagi")[0]
    for part in index.split("\n## ")[1:]:
        title, _, text = part.partition("\n")
        links = []
        for b in bullets(text):
            m = re.match(r"\[([^\]]+)\]\(([^)]+)\)(?:: )?(.*)", b)
            if m and not m.group(2).startswith("http"):
                path, _, _ = m.group(2).partition("#")
                target = str((Path("/docs") / path).resolve())[1:]
                about = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", m.group(3))
                links.append(f"- [{m.group(1)}]({RAW}{target}): {about}".rstrip(": "))
        out += ["", f"## {title.strip()}", "", *links]
    return "\n".join(out) + "\n"


def blocks(markdown):
    """Block Markdown as HTML: headings, paragraphs, lists, quotes and fenced code."""
    out = []
    for part in re.split(r"(^```.*?^```$)", markdown, flags=re.M | re.S):
        if part.startswith("```"):
            out.append(f"<pre>{esc(part.split(chr(10), 1)[1].rsplit(chr(10), 1)[0])}</pre>")
            continue
        for block in re.split(r"\n\s*\n", part.strip()):
            level = len(block) - len(block.lstrip("#"))
            if level:
                out.append(f"<h{level}>{prose(block[level:].strip())}</h{level}>")
            elif block.startswith("- "):
                items = re.split(r"\n- ", block[2:])
                out.append(
                    "<ul>"
                    + "".join(f"<li>{prose(' '.join(i.split()))}</li>" for i in items)
                    + "</ul>"
                )
            elif block:
                out.append(
                    f"<p>{prose(' '.join(re.sub(r'^> ?', '', block, flags=re.M).split()))}</p>"
                )
    return "\n".join(out)


def reference(schema):
    """The API reference without its script: the introduction, and each operation by tag with its permission."""
    by_tag = {}
    for path, operations in schema["paths"].items():
        for method, op in operations.items():
            needs = op.get("x-permission")
            by_tag.setdefault(op.get("tags", ["Other"])[0], []).append(
                f"<li><code>{method.upper()} {esc(path)}</code> {esc(op.get('summary', ''))}"
                + (f" (needs <code>{esc(needs)}</code>)" if isinstance(needs, str) else "")
                + "</li>"
            )
    return (
        blocks(schema["info"]["description"])
        + '<h2>Every operation</h2><p>Parameters, bodies and answers are in the <a href="openapi.json">OpenAPI description</a>.</p>'
        + "".join(f"<h3>{esc(tag)}</h3><ul>{''.join(ops)}</ul>" for tag, ops in by_tag.items())
    )


def write(out: Path, d):
    """Fills every page's markers, and adds what every page's head needs, sitemap.xml and llms.txt."""
    fill = {
        "index": home,
        "parity": parity,
        "tools": tools,
        "benchmarks": benchmarks,
        "roadmap": roadmap,
    }
    for page in PAGES:
        path, parts = out / f"{page}.html", fill[page](d)
        text = path.read_text(encoding="utf-8")
        if set(MARKER.findall(text)) != set(parts):
            raise SystemExit(
                f"{page}.html's static markers differ: {sorted(set(MARKER.findall(text)) ^ set(parts))}"
            )
        text = MARKER.sub(lambda m, parts=parts: str(parts[m.group(1)]), text)
        address = URL if page == "index" else f"{URL}{page}.html"
        head = f'<link rel="canonical" href="{address}">\n<meta property="og:url" content="{address}">\n</head>'
        path.write_text(text.replace("</head>", head, 1), encoding="utf-8")
    addresses = [URL, *(f"{URL}{p}.html" for p in PAGES[1:]), f"{URL}reference/"]
    (out / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{a}</loc></url>\n" for a in addresses)
        + "</urlset>\n",
        encoding="utf-8",
    )
    (out / "llms.txt").write_text(llms(d), encoding="utf-8")
