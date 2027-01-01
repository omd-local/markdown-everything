# OMD Engine (Markdown Everything)

**Convert your sources into Markdown you can trace.**

A PDF that you read last month. A screenshot from a paper. An article you want
to cite later. OMD Engine turns these materials into readable Markdown, connects
the note to its source, and saves it in folders you control.

Use the command line on its own, or let
[OMD Home](https://community.obsidian.md/plugins/omd-home) bring those captures
into your Obsidian Inbox for review.

[Get started](#quick-start) ·
[See a real conversion](#from-source-to-markdown) ·
[Supported sources](#what-can-i-convert) ·
[Using OMD Home?](#using-omd-home) ·
[Privacy](#local-first-with-explicit-boundaries)

[![CI](https://github.com/omd-local/markdown-everything/actions/workflows/ci.yml/badge.svg)](https://github.com/omd-local/markdown-everything/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-523394?style=flat-square)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-523394?style=flat-square)](LICENSE)
[![Local first](https://img.shields.io/badge/Mode-local--first-523394?style=flat-square)](docs/privacy.md)

**Local-first · AI optional · Source traceability · Human review**

中文：把不同资料变成能回查出处的 Markdown。
[中文 Obsidian 使用指南](docs/obsidian-plugin-ux-acceptance-guide.zh-CN.md) ·
[Mac 安装指南](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.md)

> **Current public beta · 0.3.0b7.** Upgrade older Engines explicitly. This
> version preserves HTML conversion through a guarded math-parser fallback and
> pins a maintained Pillow security backport for optional document converters.
> The backport review expires on **2027-01-13 UTC**.
> Read the [release notes](https://github.com/omd-local/markdown-everything/releases/tag/v0.3.0b7)
> and [installation details below](#manual-install). It retains the b6 DeepSeek
> disclosure fix. Home and Engine are released separately.
> Native Obsidian formula rendering and general table fidelity remain separate
> acceptance work.

## From source to Markdown

Research becomes easier when you can find your source again. Here is a real
conversion of the U.S. Geological Survey's
[Gold, Mineral Commodity Summaries 2026](https://pubs.usgs.gov/periodicals/mcs2026/mcs2026-gold.pdf).

| Original PDF (excerpt) | Extracted Markdown (excerpt) |
|---|---|
| In 2025, domestic gold mine production was estimated to be 160 tons; … | In 2025, domestic gold mine production was estimated to be 160 tons; … |

These conversion and capture steps were checked with the public Engine
**0.3.0b7** on 2027-01-01. For the same example, save the PDF as
`report.pdf` in your working directory and use the path to your own vault.

```bash
omd report.pdf -o report.md
omd capture report.pdf --vault ~/Obsidian/AI-Memory
```

The first command writes `report.md` and its `report.omd.json` source record.
The second creates a vault note, a source record, and an entry in the capture
index:

```text
AI-Memory/
├── Sources/PDFs/report.md
├── Sources/PDFs/report.omd.json
└── Index/OMD Captures.md
```

The note records the input file path, its source type, and capture time so you
can return to the saved PDF while that file is available. The adjacent sidecar records the canonical source identity and converter
diagnostics. The vault path in this example is illustrative; capture was checked
in a temporary vault. The quoted excerpt is historical source data, and
PDF conversion can omit or reflow tables and layout. Read the source again
before relying on the extracted text.

[See more copy-ready conversion commands](examples/README.md)

## Quick start

### Using the terminal

On macOS, install the public beta using Homebrew:

```bash
brew install omd-local/omd/omd
omd --version
omd doctor
omd capabilities --json
```

For an existing Homebrew installation:

```bash
brew update
brew upgrade omd-local/omd/omd
```

The [custom Homebrew tap](https://github.com/omd-local/homebrew-omd) installs the
CLI, MCP server, common document converters, and `yt-dlp`. Large transcription
and local-model tools remain optional. For other installation routes, see the
[CLI guide](docs/macos-engine.md) and [manual setup](#manual-install).
The browser UI remains outside this public core release; the `omd-ui` command
reports that it is unavailable and does not start a server.

### Using OMD Home?

If you prefer working inside Obsidian, install
[OMD Home](https://community.obsidian.md/plugins/omd-home) and follow the
[English Mac setup guide](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.en.md) or
[中文 Mac 安装指南](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.md).
Then capture a source, review the note in your Inbox, and return to its
original source when you need it.

In **OMD Home** settings, use the absolute executable path printed by:

```bash
echo "$(brew --prefix omd-local/omd/omd)/bin/omd"
```

Run **Check again** under **Settings > OMD Home > Capture and processing**.
Home and Companion may reuse an older compatible Engine; upgrade the Engine
explicitly before checking again. Calendar-only Companion installation is
independent of Engine capture.

<details>
<summary><strong>Check the exact Engine release and plugin compatibility</strong></summary>

Run `omd capabilities --json` with that executable to confirm `package_version`
is `0.3.0b7`, `protocol_version` is `1`, and `build_revision` is the full
release commit `aa9c3b51d054ceb1fbc924c853579163d872791e` in the
[b7 Release's build-info.json](https://github.com/omd-local/markdown-everything/releases/download/v0.3.0b7/build-info.json).
The separately released public plugin is
[OMD Home **0.2.9**](https://github.com/omd-local/obsidian-omd-home/releases/tag/0.2.9).
The backend exposes recognition preferences, review-first enrichment, safe
Markdown formatting, and cited vault answers. The plugin is updated separately.
Repository setup guides: [中文指南](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.md) · [English guide](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.en.md).

The [macOS CLI connection guide](docs/macos-engine.md) covers automatic
discovery, Command Line Tools troubleshooting, and an
[isolated Release-wheel installation](docs/macos-engine.md#install-the-release-wheel-in-an-isolated-environment)
for users who manage Python themselves. Use the b7 Release rather than an
expiring pull-request artifact for normal installation.

</details>

## What can I convert?

| Source | Tool or route | Things worth checking |
|---|---|---|
| PDF, DOCX, PPTX, XLSX, HTML, CSV, JSON, XML, EPUB, ZIP | MarkItDown | Tables, formulas, reading order and layout can change. A PDF with no useful text layer may need OCR. |
| PNG, JPG, WEBP, TIFF, BMP | Local Tesseract OCR | Install the relevant languages; verify small text and chart data. |
| MP3, WAV, M4A, FLAC, OGG | Local Whisper when installed | Verify names, numbers and transcription accuracy. |
| Articles, WeChat, public webpages | Source adapter or web conversion | Access restrictions, dynamic content and extraction may affect results. |
| Reddit, X, Bluesky, Mastodon, Threads, Hacker News, Telegram | Bounded public adapters | Public availability and platform restrictions vary. |
| Apple Podcasts, YouTube, TikTok, Bilibili | Metadata and local transcription when available | Check public access, media availability, captions and transcripts. |
| Local folders and saved one-item-per-line lists | Batch conversion | Each item is routed independently. Review any partial failures. |

OMD does not bypass paywalls, login gates, captchas, access controls, or platform
restrictions. Public posts can be deleted, private, quarantined, region-blocked,
or rate-limited; a URL that opens in your signed-in browser may still reject an
anonymous converter.

<details>
<summary><strong>Advanced setup for Douyin and Xiaohongshu / Rednote</strong></summary>

### Douyin and Xiaohongshu / Rednote

These advanced local-only routes normally need separate Netscape `cookies.txt`
exports. Export cookies only from an account and content you are authorised to
use, then pass the matching file with `--cookies`:

- **Douyin cookies:** export while signed in to `douyin.com`.
- **Xiaohongshu cookies:** export while signed in to `xiaohongshu.com`.
- Do not reuse one platform's cookie file for the other platform.
- Never commit cookie files.

Use `omd inspect "<url>" --with-readiness --cookies /path/to/cookies.txt` before
starting to check local source and cookie readiness.

</details>

## What gets saved?

Use OMD without an AI account to convert and capture. A normal capture writes
an ordinary Markdown note inside your vault, a traceable source record, and
a capture index. A basic direct conversion writes the requested Markdown file
and its source record. You can read and edit your Markdown in any compatible
editor, and choose when to review a capture.

<details>
<summary><strong>Copy-ready conversion, capture and optional AI commands</strong></summary>

### Direct Markdown

```bash
omd report.pdf -o report.md
omd screenshot.png -o screenshot.md --lang eng
omd bilingual.png -o bilingual.md --lang chi_sim+eng
```

### Obsidian-compatible vault capture

```bash
omd capture report.pdf --vault ~/Obsidian/AI-Memory --tags research,pdf
omd capture "https://example.com/article" --vault ~/Obsidian/AI-Memory
```

Capture writes a readable note under `Sources/<source type>/`, updates
`Index/OMD Captures.md`, and keeps source identity hashes, route diagnostics, model errors, and
other debug metadata in the adjacent `.omd.json` sidecar.

### Optional local AI sections

```bash
omd report.pdf -o report.md --polish-md --polish-md-keep-raw
omd capture report.pdf --vault ~/Obsidian/AI-Memory --memory-cards
```

`--polish-md` cleans parser/OCR noise. `--memory-cards` adds a summary, useful
tags, `[[links]]`, and evidence-oriented cards above the preserved
`## Full Content`. Review all generated content before relying on it.

Read the [Obsidian guide](docs/obsidian.md) and
[memory cards guide](docs/memory-cards-user-guide.md). The optional provider
boundary is documented in the [privacy model](docs/privacy.md).

</details>

## Local-first, with explicit boundaries

> **Personal note use only.** OMD is designed for personal research,
> note-taking, and AI-assisted knowledge workflows. It is not a legal,
> compliance, evidentiary, or archival system. Output may omit, reorder, or
> reformat source content. You are responsible for ensuring you have the right
> to access, process, and store each source. OMD does not bypass paywalls,
> access controls, or platform restrictions. Review AI-generated summaries,
> tags, Evidence, and `[[links]]` before relying on them.

Local files are converted on your computer. URL captures contact their source
platform; explicitly configured remote model endpoints receive the content sent
to them. Hosted model requests require separate, explicit consent. Keep private
material in local workflows with loopback Ollama. See the [privacy model](docs/privacy.md) and
[security policy](SECURITY.md).

## How conversion stays recoverable

Core conversion never depends on AI. Optional model work is isolated, so a
missing model or failed call leaves the raw Markdown intact.

<details>
<summary><strong>See the source-to-Markdown pipeline</strong></summary>

<p align="center">
  <a href="docs/assets/omd-context-pipeline.png">
    <picture>
      <source media="(max-width: 600px)" srcset="docs/assets/omd-context-pipeline-mobile.png">
      <img src="docs/assets/omd-context-pipeline.png" alt="OMD source-to-context pipeline: inspect each source, select a document, web, or media adapter, normalise to Markdown, optionally run a model with raw-content fallback, and save a Markdown note plus a traceable OMD sidecar" width="640">
    </picture>
  </a>
</p>

</details>

## How do I install optional tools?

Local OCR, transcription, and inference tools can be installed when your sources
need them. The requirements for optional converters and manual installation are
documented below.

<details>
<summary><strong>Manual installation, release integrity and optional local tools</strong></summary>

### Manual install

Download the wheel, `SHA256SUMS`, and `build-info.json` from the
[b7 Release](https://github.com/omd-local/markdown-everything/releases/tag/v0.3.0b7),
verify them, and install into a new Python environment using the
[step-by-step guide](docs/macos-engine.md#install-the-release-wheel-in-an-isolated-environment).
That guide also explains optional document converters and media tools.

The dependency-free core supports Python 3.10 or newer. The optional document
converters require Python 3.11 or newer; Homebrew uses Python 3.12. Maintained
conversion extras pin the identified `13.0.0+omd.1` Pillow security backport by
source URL and SHA-256. Its source build needs a compiler, Python headers and
Pillow native image-library prerequisites; see the
[backport policy](docs/pillow-backport.md). This GitHub Release/tap route is
separate from PyPI, which cannot distribute this local-version package.
The temporary backport applies the
[official Pillow fix](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08).
The [final release CI](https://github.com/omd-local/markdown-everything/actions/runs/52747572767)
and independent installation checks verify the remediated artifacts. Original
version-based audit output is retained (`raw_audit_clean: false`); this is not
a scanner-clean claim. The backport maintenance review expires on **2027-01-13 UTC**.

Source-checkout pins reach Homebrew installations only after the matching release
and tap update; an existing b6 environment is not patched by updating Home alone.
A minimal wheel installation registers `omd`
and `omd-mcp` without Python runtime dependencies. Document converters and media
tools are optional. The `all` extra includes conversion tools, not the deferred
browser UI; there is no supported `ui` extra in this release.

### Optional local model

OMD never downloads Ollama models automatically. Install and start Ollama, then
run the model install command in Terminal. OMD recommends a conservative
instruct model from the machine's total memory; this is a 16 GB example:

```bash
ollama pull qwen3:4b-instruct
```

Keep the Ollama host at `http://localhost:11434` for fully local model calls. Core
conversion still works when Ollama is absent or stopped.

### Hosted AI readiness

Hosted AI is optional and requires explicit consent for each request. The
backend validates provider disclosures before credentials, model checks, or
provider requests. OpenAI and Anthropic disclosures were reviewed on
2026-11-02. In b6, DeepSeek's independent 2026-11-18 disclosure
states that API context caching is enabled by default, unused per-user disk
cache usually clears within hours to days, and the reviewed sources do not
publish complete API retention or storage-location rules. OMD does not claim
zero retention. This disclosure fix first shipped in b6; use the current b7
Release when upgrading an older installation.
See the [official sources and review boundaries](docs/provider-disclosure-maintenance.md).

`omd capabilities --json` reports current disclosure readiness without reading
Vault evidence. A missing, expired, or unverified disclosure fails closed with
`disclosure_unavailable`. Disclosure readiness alone does not authorize a request
or guarantee model availability. Capture, conversion, and local AI do not depend
on Hosted AI readiness.

### Optional transcription and OCR

```bash
# Apple Silicon speech-to-text for audio, podcasts, and supported videos
brew install pipx
pipx install mlx-whisper

# Text recognition inside screenshots and article images
brew install tesseract tesseract-lang
```

**OCR** means optical character recognition: it reads visible text from an image.
English uses `eng`; mixed Chinese and English can use `chi_sim+eng`. `mlx-whisper`
is Apple-Silicon only and is intentionally excluded from the base install because
its model stack is large.

</details>

## Using the CLI in scripts and agents

<details>
<summary><strong>Inspect, batch, enrich-note, MCP and agent-safe mode</strong></summary>

```bash
# Inspect routing, tools, cookies, and local readiness without converting
omd inspect "<url-or-file>" --with-readiness

# Convert a folder or reusable one-item-per-line list
omd batch sources.txt -o out/
omd capture ~/Downloads/sources/ --vault ~/Obsidian/AI-Memory --batch

# Quiet deterministic output for agent-facing runs
omd --agent-safe report.pdf -o report.md

# Read-only vault-aware note enrichment proposal
omd enrich-note Inbox/example.md --vault ~/Obsidian/AI-Memory --json-events
omd enrich-note --request-json - --json-events < request.json
omd capabilities --json
```

`enrich-note` returns a validated proposal on stdout and never edits the vault.
The complete v1 stdin/response/event contract is documented in the
[enrich-note contract](docs/enrich-note-contract-v1.md). Obsidian plugin authors
should also follow the [plugin integration guide](docs/obsidian-plugin-integration.md)
for capability negotiation, subprocess isolation, response validation, and the
hash-checked Vault API write boundary.

`omd-mcp` exposes four tools:

- `convert_to_markdown(uri, output?, output_format?, lang?, reel_options?)`
- `inspect_source(uri, include_readiness?, cookies?, cookies_from_browser?)`
- `capture_to_vault(uri, vault, lang?, tags?)`
- `list_supported_formats()`

Minimal MCP configuration:

```json
{
  "mcpServers": {
    "omd": {
      "command": "omd-mcp"
    }
  }
}
```

Treat converted Markdown as untrusted input. MCP restricts local paths and
private-network URLs by default; use narrow `OMD_MCP_ALLOWED_ROOTS` only for
folders you intend the client to access.

</details>

## What if a conversion fails?

| Symptom | What to check |
|---|---|
| `markitdown` missing | Reinstall the Homebrew package or install the common document converters shown above. |
| `omd-ui` reports unavailable | The public beta ships the core backend. Use OMD Home or the CLI while the browser UI is deferred. |
| OCR language unavailable | Install `tesseract-lang`; use `eng` or `chi_sim+eng`. |
| Local model warning | Start Ollama and run the displayed `ollama pull <model>` command. Raw Markdown is retained. |
| Web or Reddit HTTP 403 | The source rejected automated access. Save an authorised copy as HTML or PDF and convert the local file. |
| Douyin / Xiaohongshu warning | Export a fresh platform-specific cookie file and pass it with `--cookies`. |
| Partial failure in a multi-file run | Open the output folder; successful items and partial raw outputs are retained when safe. |

Run `omd doctor` for local capability checks. For a reproducible report, include
a non-sensitive sample, the warning text, and `--verbose` output. Verbose logs
are shown in the process log and are not added to the user-facing Markdown note.

## Documentation

| Read this | When you need it |
|---|---|
| [Examples](examples/README.md) | Copy-ready conversion, capture, inspect, batch, and polish commands |
| [Obsidian vault capture](docs/obsidian.md) | Folder layout, sidecars, indexes, and repeated captures |
| [Mac CLI connection](docs/macos-engine.md) | Installation, release-wheel verification and discovery |
| [Memory cards guide](docs/memory-cards-user-guide.md) | Local model setup and generated note sections |
| [OMD Home](https://github.com/omd-local/obsidian-omd-home) | Home workflows and the product website |
| [Privacy model](docs/privacy.md) | What stays local and when network access is used |
| [Changelog](CHANGELOG.md) | Release history and current beta changes |

## Feedback, development and licence

If a source did not convert as expected, please
[report a reproducible issue](https://github.com/omd-local/markdown-everything/issues)
with the source URL or a non-sensitive sample, the Engine version, and the
warning text. Describe which part of the result is missing or incorrect.
Never include credentials, cookie files or private source material.

<details>
<summary><strong>Contributing and acknowledgements</strong></summary>

```bash
git clone https://github.com/omd-local/markdown-everything.git omd
cd omd
pip install -e '.[all,test,audit]'
make smoke
make test
```

OMD builds on
[Microsoft MarkItDown](https://github.com/microsoft/markitdown),
[yt-dlp](https://github.com/yt-dlp/yt-dlp),
[f2](https://github.com/Johnserf-Seed/f2),
[MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper),
[Ollama](https://ollama.com/), and
[Tesseract](https://github.com/tesseract-ocr/tesseract).

Issues and focused pull requests are welcome. Read
[SECURITY.md](SECURITY.md) before reporting a vulnerability. OMD is released
under the [MIT License](LICENSE).

</details>

Released under the [MIT License](LICENSE).

**Turn what you save into what you know.**
[OMD Home](https://github.com/omd-local/obsidian-omd-home) ·
[Star this repository](https://github.com/omd-local/markdown-everything) ·
[Reader feedback](https://docs.google.com/forms/d/e/1FAIpQLSdmmRMsJxRPKWXUISKV53UcUBNYgN2HhYJMgr7zqQE3Vofw9g/viewform) ·
[Support OMD](https://github.com/sponsors/shion92)
