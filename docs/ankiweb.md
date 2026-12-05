# AnkiWeb listing

The text of Tsunagi's [AnkiWeb page](https://ankiweb.net/shared/info/666370974),
one section per field of AnkiWeb's upload form. Update it here, then paste each
section into the form when uploading a release.

## Title

A one-line description, under 80 characters. Anki's add-on list shows
`manifest.json`'s name instead (the packaged name wins over AnkiWeb's title),
and that one stays "Tsunagi - Modern API access to Anki", with no emoji.

```text
🔗 Tsunagi - Modern AnkiConnect alternative
```

## Tags

Optional, space-separated. AnkiWeb keeps only the first 80 characters,
spaces included.

```text
ankiconnect api automation mining yomitan asbplayer language-learning
```

## Support page

Optional; must start with `http`.

```text
https://github.com/mcgrizzz/Tsunagi
```

## Branches

For the final branch's maximum, a `-` prefix (e.g. `-2.1.66`) blocks downloads
on newer Anki. Keep the minimum in step with `min_point_version` in
`manifest.json`.

```text
Branch 1
Supports: [ 26.08.0 ] - [ 26.09.4 ]
```

## Description

Markdown and basic HTML. AnkiWeb joins lines into one paragraph, so the
closing links stay on one line. Each link sits next to what it backs up.

```markdown
Tsunagi (繋ぎ, “connection”) connects Anki Desktop to dictionary tools, mining apps and scripts. Existing **AnkiConnect** tools work as they are, and the **Tsunagi API** gives new apps more to work with.

### Features

* Works with your AnkiConnect tools, and imports AnkiConnect's port, key and allowed websites: [see the tested tools](https://mcgrizzz.github.io/Tsunagi/tools.html) and [what's compatible](https://mcgrizzz.github.io/Tsunagi/parity.html)
* Faster, even for the same tools: a ten-word mining session from Yomitan takes 0.9 s instead of 7.2 s through AnkiConnect, and 0.3 s through the Tsunagi API ([benchmarks](https://mcgrizzz.github.io/Tsunagi/benchmarks.html))
* A key for each app, with a choice of what it may do; turn an app off without deleting it
* Ask for just the notes, cards and fields you need, using Anki's search
* Hear about changes to notes, cards and reviews instead of asking again and again
* Undo changes made through the API with **Edit → Undo**
* Every request is in the [API reference](https://mcgrizzz.github.io/Tsunagi/reference/); send real ones from the same page in Anki

After installing, restart Anki and open **Tools → 🔗 Tsunagi**. Coming from AnkiConnect? Tsunagi can take over its port, key and allowed websites, and your existing tools generally keep working as they are.

> **Experimental.** Supports Anki 26.08 and 26.09. The Tsunagi API still changes quickly; the AnkiConnect side stays stable.

**[Project site](https://mcgrizzz.github.io/Tsunagi/)** | [Source and documentation](https://github.com/mcgrizzz/Tsunagi) | [Report a problem](https://github.com/mcgrizzz/Tsunagi/issues) | [What's new in {{version}}]({{release_url}})
```
