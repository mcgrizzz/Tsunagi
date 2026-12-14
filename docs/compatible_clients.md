# Tested AnkiConnect tools

Every AnkiConnect action has its own tests; the few that need Anki's windows
are checked by hand ([compatibility notes](ankiconnect_parity.md)). The tools
below are extra insurance, in case a tool sends something those tests don't
expect.

These tools were checked request by request against Tsunagi. For each one,
we read its source at the commit shown and listed the requests it sends to
Anki. On every change, Tsunagi's tests check that each of those requests gets
the answer AnkiConnect gives (`1f872f9`, November 2026), including for cards
that are new, learning, in review, relearning, suspended, buried or in a
filtered deck. Where AnkiConnect's October 2026 rewrite refuses something
tools sent before it, Tsunagi keeps the earlier answer
([which ones](ankiconnect_parity.md#where-tsunagi-keeps-ankiconnects-earlier-answer)).

The tools' own code isn't run, so what a tool does with Anki's windows, such
as opening the Browser, isn't covered.

| Tool | What it is | Checked | Requests checked | Notes |
| --- | --- | --- | --- | --- |
| [Anki Miner](https://github.com/0xzerolight/anki_miner) | Mines words from anime subtitles into cards | [`d16e2dc`](https://github.com/0xzerolight/anki_miner/tree/d16e2dc), 2026-12-12 | 35 |  |
| [anki-editor](https://github.com/anki-editor/anki-editor) | Emacs mode; pushes Org-mode notes | [`defeab6`](https://github.com/anki-editor/anki-editor/tree/defeab6), 2026-10-16 | 29 |  |
| [anki-mcp-server](https://github.com/ankimcp/anki-mcp-server) | Gives AI assistants tools to read and edit Anki (MCP) | [`cba16a6`](https://github.com/ankimcp/anki-mcp-server/tree/cba16a6), 2026-11-30 | 49 |  |
| [anki.koplugin](https://github.com/Ajatt-Tools/anki.koplugin) | KOReader plugin; mines words while reading | [`55b07ed`](https://github.com/Ajatt-Tools/anki.koplugin/tree/55b07ed), 2026-10-16 | 7 |  |
| [asbplayer](https://github.com/asbplayer/asbplayer) | Subtitle player; mines sentence cards | [`cd7560e`](https://github.com/asbplayer/asbplayer/tree/cd7560e), 2026-12-13 | 20 |  |
| [Easydict](https://github.com/tisfeng/Easydict) | macOS dictionary and translator; adds looked-up words | [`f2f2468`](https://github.com/tisfeng/Easydict/tree/f2f2468), 2026-12-14 | 3 |  |
| [Flashcards (Obsidian)](https://github.com/reuseman/flashcards-obsidian) | Obsidian plugin; syncs cards from notes | [`2ca53d0`](https://github.com/reuseman/flashcards-obsidian/tree/2ca53d0), 2026-10-16 | 26 |  |
| [Fushi](https://github.com/hajisensai/Fushi) | Immersion suite: EPUB reader, video subtitles, audiobook sync; mines words | [`b6ac061`](https://github.com/hajisensai/Fushi/tree/b6ac061), 2026-12-14 | 35 | Reordering new cards by frequency uses AnkiConnect's newer /api/v1, which Tsunagi doesn't serve: Fushi greys that option out, as it does with AnkiConnect before /api/v1. |
| [Game Sentence Miner](https://github.com/bpwhelan/GameSentenceMiner) | Adds audio, screenshots and sentences to mined notes | [`9aaca66`](https://github.com/bpwhelan/GameSentenceMiner/tree/9aaca66), 2026-12-13 | 19 | Needs Tsunagi 0.7.5 or newer for media files named with a folder |
| [GoldenDict-ng](https://github.com/xiaoyifang/goldendict-ng) | Desktop dictionary; sends articles to Anki as notes | [`ee16cba`](https://github.com/xiaoyifang/goldendict-ng/tree/ee16cba), 2026-12-14 | 5 |  |
| [Hachidori](https://github.com/bee-san/hachidori) | Fast Japanese pop-up dictionary extension; mines words | [`fe5de78`](https://github.com/bee-san/hachidori/tree/fe5de78), 2026-12-08 | 38 |  |
| [Hoshi Reader](https://github.com/Manhhao/Hoshi-Reader) | EPUB reader for iOS; mines words | [`0bbdfc2`](https://github.com/Manhhao/Hoshi-Reader/tree/0bbdfc2), 2026-11-30 | 29 |  |
| [Hoshi Reader Android](https://github.com/HuangAntimony/Hoshi-Reader-Android) | EPUB reader for Android; mines words | [`7e4742f`](https://github.com/HuangAntimony/Hoshi-Reader-Android/tree/7e4742f), 2026-12-14 | 25 |  |
| [Hoshi Reader Desktop](https://github.com/Manhhao/Hoshi-Reader-Desktop) | EPUB reader for macOS and Windows; mines words | [`d1b9300`](https://github.com/Manhhao/Hoshi-Reader-Desktop/tree/d1b9300), 2026-12-13 | 34 |  |
| [Jiten](https://github.com/Sirush/Jiten) | Imports known words and review history (jiten.moe) | [`4e375cb`](https://github.com/Sirush/Jiten/tree/4e375cb), 2026-12-14 | 10 |  |
| [JL](https://github.com/rampaa/JL) | Pop-up dictionary for Windows; mines words | [`b6ce75c`](https://github.com/rampaa/JL/tree/b6ce75c), 2026-11-30 | 9 |  |
| [LinguaCafe](https://github.com/simjanos-dev/LinguaCafe) | Self-hosted reading app; adds words to Anki | [`c1ea298`](https://github.com/simjanos-dev/LinguaCafe/tree/c1ea298), 2026-10-16 | 7 |  |
| [logseq-anki-sync](https://github.com/debanjandhar12/logseq-anki-sync) | Syncs Logseq blocks to Anki notes | [`d4fb141`](https://github.com/debanjandhar12/logseq-anki-sync/tree/d4fb141), 2026-12-05 | 35 |  |
| [LunaTranslator](https://github.com/HIllya51/LunaTranslator) | Visual novel translator; adds looked-up words | [`a8775ea`](https://github.com/HIllya51/LunaTranslator/tree/a8775ea), 2026-12-13 | 8 | Needs Tsunagi 0.7.5 or newer for all of its requests (it sends them as GET) |
| [LUTE](https://github.com/LuteOrg/lute-v3) | Learning-through-reading app; exports terms as notes | [`933d084`](https://github.com/LuteOrg/lute-v3/tree/933d084), 2026-10-16 | 9 |  |
| [Manatan](https://github.com/KolbyML/Manatan) | Immersion app for anime, manga and novels; mines words | [`ceb2bb1`](https://github.com/KolbyML/Manatan/tree/ceb2bb1), 2026-12-14 | 21 |  |
| [MeguLit](https://github.com/ilynthn/MeguLit) | Visual-novel reader with lookups; mines words and reviews them in Anki | [`4f2e21c`](https://github.com/ilynthn/MeguLit/tree/4f2e21c), 2026-12-14 | 30 |  |
| [Memento](https://github.com/ripose-jp/Memento) | Video player for learning Japanese; mines words | [`27b786b`](https://github.com/ripose-jp/Memento/tree/27b786b), 2026-11-30 | 12 |  |
| [mokuro-reader](https://github.com/Gnathonic/mokuro-reader) | Manga reader; makes cards from page crops | [`c12d79b`](https://github.com/Gnathonic/mokuro-reader/tree/c12d79b), 2026-12-14 | 14 |  |
| [mpvacious](https://github.com/Ajatt-Tools/mpvacious) | mpv script; makes cards from video | [`4ee90b3`](https://github.com/Ajatt-Tools/mpvacious/tree/4ee90b3), 2026-12-12 | 10 |  |
| [Nagare](https://github.com/bpwhelan/Nagare) | Subtitle timeline for Jellyfin, Emby, Plex and more; adds audio and screenshots to cards | [`87f4fd2`](https://github.com/bpwhelan/Nagare/tree/87f4fd2), 2026-12-01 | 12 |  |
| [Obsidian_to_Anki](https://github.com/ObsidianToAnki/Obsidian_to_Anki) | Syncs Obsidian notes to Anki (plugin and script) | [`feb3db2`](https://github.com/ObsidianToAnki/Obsidian_to_Anki/tree/feb3db2), 2026-10-15 | 34 |  |
| [Online Dictionary Helper](https://github.com/ninja33/ODH) | Pop-up dictionary extension; adds words as notes | [`8ed596c`](https://github.com/ninja33/ODH/tree/8ed596c), 2026-11-28 | 8 |  |
| [Raycast Anki](https://github.com/raycast/extensions) | Anki extension for the Raycast launcher (macOS); browses, studies and adds notes | [`afd1718a`](https://github.com/raycast/extensions/tree/afd1718a), 2026-12-14 | 32 |  |
| [Saladict](https://github.com/crimx/ext-saladict) | Pop-up dictionary extension; syncs its notebook | [`5688d75`](https://github.com/crimx/ext-saladict/tree/5688d75), 2026-12-08 | 11 |  |
| [simple-anki-sync](https://github.com/russluber/simple-anki-sync) | Syncs Markdown tables in Obsidian to Anki | [`c352f9f`](https://github.com/russluber/simple-anki-sync/tree/c352f9f), 2026-11-28 | 13 |  |
| [SubMiner](https://github.com/ksyasuda/SubMiner) | mpv overlay with Yomitan; mines subtitles into cards | [`2392d36`](https://github.com/ksyasuda/SubMiner/tree/2392d36), 2026-12-13 | 15 |  |
| [Tabbi](https://github.com/ethanwchen/tabbi) | macOS notch app showing due counts and streaks | [`0c26aac`](https://github.com/ethanwchen/tabbi/tree/0c26aac), 2026-11-28 | 8 |  |
| [Yanki](https://github.com/kitschpatrol/yanki) | Syncs Markdown to Anki (command line and Obsidian) | [`0b20b4c`](https://github.com/kitschpatrol/yanki/tree/0b20b4c), 2026-12-10 | 27 |  |
| [Yomine](https://github.com/mcgrizzz/Yomine) | Japanese immersion miner | [`ceca600`](https://github.com/mcgrizzz/Yomine/tree/ceca600), 2026-12-11 | 13 | Uses Tsunagi's own API when it's installed, AnkiConnect otherwise. The checks here cover its AnkiConnect mode. |
| [Yomitan](https://github.com/yomidevs/yomitan) | Pop-up dictionary extension; mines words | [`a169a10`](https://github.com/yomidevs/yomitan/tree/a169a10), 2026-12-10 | 22 |  |

Using another AnkiConnect tool? Try it, and [open an issue](https://github.com/mcgrizzz/Tsunagi/issues) to say how it went.

<!-- Written by tools/compatible_clients.py from tests/clients; edit those, not this page. -->
