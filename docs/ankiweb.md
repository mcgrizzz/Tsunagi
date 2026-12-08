# AnkiWeb listing

The text of Tsunagi's [AnkiWeb page](https://ankiweb.net/shared/info/666370974),
with one section per field in the upload form. Update it here, then paste each
section into the form when uploading a release.

## Title

Use a one-line title under 80 characters. Anki's add-on list uses the name
from `manifest.json`, “Tsunagi - Modern API access to Anki”, without an emoji.

```text
🔗 Tsunagi - Modern AnkiConnect alternative
```

## Tags

Tags are optional and space-separated. AnkiWeb keeps the first 80 characters,
including spaces.

```text
ankiconnect api automation mining yomitan asbplayer language-learning typescript
```

## Support page

The optional support URL must start with `http`.

```text
https://github.com/mcgrizzz/Tsunagi
```

## Branches

Keep the minimum in step with `min_point_version` in `manifest.json`.
For the final branch, prefixing the maximum with `-` (for example,
`-2.1.66`) blocks downloads on newer Anki versions.

```text
Branch 1
Supports: [ 26.08.0 ] - [ 26.09.4 ]
```

## Description

AnkiWeb accepts Markdown and basic HTML. Keep the footer links on one line
and preserve `{{version}}` and `{{release_url}}` for the release.

```markdown
Tsunagi (繋ぎ, “connection”) is an Anki Desktop add-on that gives apps and scripts a local HTTP API for your collection. Use it with dictionary tools and mining apps like Yomitan and asbplayer, or connect an app of your own.

### Features

* **Faster vocabulary mining.** Mining [ten words in Yomitan](https://github.com/mcgrizzz/Tsunagi/blob/main/docs/benchmarks.md) took 7.2 seconds with AnkiConnect, 0.9 seconds with Tsunagi using the same AnkiConnect requests, and 0.3 seconds with Tsunagi’s native API.
* **Undo in Anki.** Use **Edit → Undo** to revert most changes your tools make.
* **Per-app permissions.** Give a dashboard [read-only access](https://github.com/mcgrizzz/Tsunagi/blob/main/config.md#roles) while letting a mining tool add notes. Each app can have its own key.
* **Live updates.** Apps can [subscribe to note-change events](https://github.com/mcgrizzz/Tsunagi/blob/main/docs/events.md), so a vocabulary list updates when you edit a note in Anki.
* **AnkiConnect compatibility.** Tsunagi implements all 122 AnkiConnect actions. Check the [tested tools](https://mcgrizzz.github.io/Tsunagi/tools.html) and [known differences](https://mcgrizzz.github.io/Tsunagi/parity.html).

### Getting started

After installing, restart Anki and open **Tools → 🔗 Tsunagi**.

**Connecting your first tool?** Set its Anki connection address to `http://127.0.0.1:7777`. Keep Anki open while using the tool.

**Already using AnkiConnect?** Choose **Take over** to import its port, API key, and allowed websites. Your tools can generally keep their current connection settings.

### For developers

[Connect an external app](https://github.com/mcgrizzz/Tsunagi/blob/main/docs/getting_started.md) using the local HTTP API from any language. The optional [TypeScript client](https://github.com/mcgrizzz/Tsunagi/tree/main/packages/typescript) includes typed queries and helpers for watching live data.

Building an Anki add-on? [Expose its actions and events](https://github.com/mcgrizzz/Tsunagi/blob/main/docs/addon_providers.md) through Tsunagi with per-app permissions.

[Browse the API reference →](https://mcgrizzz.github.io/Tsunagi/reference/)

### Links

**[Project site](https://mcgrizzz.github.io/Tsunagi/)** | [Source and documentation](https://github.com/mcgrizzz/Tsunagi) | [Report a problem](https://github.com/mcgrizzz/Tsunagi/issues) | [What's new in {{version}}]({{release_url}})
```
