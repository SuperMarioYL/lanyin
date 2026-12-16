[简体中文](./README.md) · [Website](https://lanyin.lei6393.com) · [GitHub](https://github.com/SuperMarioYL/lanyin)

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/hero-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/hero-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/hero-dark.svg">
  <img src="./assets/presentation/hero-light.svg" width="960" alt="Hero diagram">
</picture>

# 栏音 LanYin

**Organize a column before narrating it**

LanYin stores column configuration, extracts chapter titles from Markdown and registers episodes. It also provides a MiniMax client for recording a reusable voice profile; `lanyin build` synthesizes each chapter in the locked voice and embeds ID3 chapter marks into the episode MP3.

## Why use it

A serialized audio project needs consistent episode structure and a clear record of which voice configuration it intends to use. LanYin keeps those preparation steps together so each article can be inspected before synthesis.

- **Markdown chapters** — A configurable heading level becomes an ordered list of chapter titles.
- **Local episode registry** — Source paths and parsed chapter metadata are saved in .lanyin/episodes.json.
- **Reusable voice profile** — A voice-lock file records the selected provider voice ID and its configuration.

## Architecture

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/architecture-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/architecture-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/architecture-dark.svg">
  <img src="./assets/presentation/architecture-light.svg" width="960" alt="Architecture diagram">
</picture>

config.py reads lanyin.toml and manages local registry files. chapter.py uses MarkdownIt to extract headings without raw emphasis syntax. The add command stores chapter data per resolved source path. voice_lock.py uploads a selected reference through MiniMax and persists the resulting profile; synthesize_episode synthesizes each chapter in the locked voice, concatenates the audio and embeds the chapter frames.

| Component | Responsibility |
| --- | --- |
| `Column TOML` | name, heading level and export platform |
| `Markdown parser` | ordered chapter titles |
| `Episode registry` | source and chapter metadata |
| `Voice profile` | provider voice ID |

## Install and quickstart

Python 3.12+ and uv. No audio service or key is needed for the chapter example.

```bash
git clone https://github.com/SuperMarioYL/lanyin.git
cd lanyin
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e .
```

The example embeds a complete Markdown episode, creates a temporary column, saves its parsed chapters and reloads the registry. It produces metadata only.

```bash
.venv/bin/python examples/presentation_demo.py
```

## Recorded demo

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/process-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/process-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/process-dark.svg">
  <img src="./assets/presentation/process-light.svg" width="960" alt="Process diagram">
</picture>

One locally registered episode with three chapter titles; all timing offsets remain zero.

```text
{
  "column_id": "cache-notes",
  "episodes": 1,
  "chapters": [
    {
      "title": "认识缓存",
      "start_offset": 0.0,
      "end_offset": 0.0
    },
    {
      "title": "失效策略",
      "start_offset": 0.0,
      "end_offset": 0.0
    },
    {
      "title": "下一步",
      "start_offset": 0.0,
      "end_offset": 0.0
    }
  ]
}
Scope: chapter parsing and local episode registry; offsets are placeholders, no audio synthesized.
```

The complete command and output are recorded in [docs/demo-results.json](./docs/demo-results.json). Inputs and reproduction code are included in the repository.

A 10-episode sample RSS for one column under a single locked voice (illustrative example, audio URLs are not published): [docs/demo/xiaoyuzhou-sample-rss.xml](./docs/demo/xiaoyuzhou-sample-rss.xml).

![Existing terminal recording](./assets/demo.gif)

The existing recording is retained for context; the text example above documents the reproducible scenario.

## Usage

Run init in the directory that will own lanyin.toml. add replaces the registry entry for the same source file: paths are normalized, so ./ep01.md and an absolute path update one entry. voice show prints an existing lock and exits 1 if none exists. To create one, configure the provider variables and use voice lock --sample ./voice.mp3 --name "Narrator" with a sample you are authorized to use.

```bash
lanyin init my-column --heading-level 2
lanyin add ./examples/ep01.md
lanyin voice show
```

Once a voice lock and MINIMAX_API_KEY are configured, `lanyin build ./examples/ep01.md` synthesizes each chapter into dist/examples/ep01.mp3 and `lanyin export rss` reads the built audio to write dist/rss.xml.

## Configuration

[column] defines column_id, column_name, chapter_heading_level (default 2) and platform_target (xiaoyuzhou or ximalaya). .lanyin/voice-lock.json stores the voice profile and .lanyin/episodes.json stores sources and chapter titles. MINIMAX_API_KEY is required for provider operations; MINIMAX_GROUP_ID is optional endpoint configuration. After a build, chapter offsets come from the measured duration of each chapter's audio; sources inside the project mirror their relative directory under dist/ (a/ep01.md builds to dist/a/ep01.mp3, a root-level episode to dist/ep01.mp3), while sources outside it use a path-hashed filename.

## Integrations and responsibilities

<picture>
  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="./assets/presentation/integrations-mobile-dark.svg">
  <source media="(max-width: 600px)" srcset="./assets/presentation/integrations-mobile-light.svg">
  <source media="(prefers-color-scheme: dark)" srcset="./assets/presentation/integrations-dark.svg">
  <img src="./assets/presentation/integrations-light.svg" width="960" alt="Integrations diagram">
</picture>

The local parser and registry work without API access. The voice-lock path requires a provider account and uploads a reference sample. generate_rss can format supplied episode metadata, but that helper does not synthesize audio, host files or prove acceptance by a podcast platform.

| Route | Implemented role |
| --- | --- |
| Markdown | heading-based chapter extraction |
| TOML | column configuration |
| JSON | episode and voice metadata |
| MiniMax API | voice-profile request client |
| RSS helper | XML generation from supplied metadata |

## Limits and next steps

- lanyin build requires a voice lock and MINIMAX_API_KEY: it calls the provider once per chapter, so it cannot run in the offline examples.
- RSS export needs built episodes. Example RSS URLs are illustrative, not published audio.
- No voice quality, cross-episode consistency or platform ingestion was measured in the recorded example.

Implemented: column setup, Markdown chapters, episode registry, provider client, voice-profile persistence, per-chapter synthesis (timed ID3 chapter frames and audio concatenation included), and RSS generation/export. Hosting, subscriptions and voice marketplaces are not implemented.

## License and contributions

See [LICENSE](./LICENSE). When reporting an issue, include a minimal input, the command, and the observed output.
