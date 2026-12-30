# Connect the OMD command-line backend to Obsidian on macOS

OMD Home is the Obsidian interface. Home, Inbox and the Markdown calendar can
open without OMD installed. Capture, engine-backed AI and note enrichment use
an independently installed OMD command-line backend. The plugin detects that
backend; it does not run Homebrew or install system tools for you.

Use **OMD 0.3.0b7** for Capture and optional DeepSeek. The separately released
public plugin is [OMD Home **0.2.9**](https://github.com/omd-local/obsidian-omd-home/releases/tag/0.2.9).
Install the CLI with Homebrew below, or use the
[Release wheel in a separate Python environment](#install-the-release-wheel-in-an-isolated-environment).
Updating the Obsidian plugin does not update an existing CLI installation.
The engine is a separately installed Python CLI, not a native app or `.pkg`.
Home and Companion can reuse an older protocol-compatible Engine. Upgrade that
Engine explicitly, then run **Check again** in Home and compare its reported
build identity. Installing a new Home plugin alone does not patch its Python
dependencies. Calendar-only Companion installation is independent of the Engine.

Install the plugin using the [English Mac guide](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.en.md#manual-install)
or [简体中文 Mac 指南](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.md#manual-install).

## Install or check the existing CLI

With Homebrew already installed, run:

```bash
brew install omd-local/omd/omd
```

Wait for a successful completion before continuing. For an existing installation,
use `brew update` followed by `brew upgrade omd-local/omd/omd` instead. If Homebrew
reports an error, stop at that error; downloading dependency bottles does not
mean OMD was installed.

After installation succeeds, verify:

```bash
command -v omd
omd --version
omd capabilities --json
omd doctor
```

The capability response should report `package_version` as `0.3.0b7`,
`protocol_version` as `1`, and `enrich_note.supported` as `true`. Compare its full
40-character `build_revision` with the release commit
`aa9c3b51d054ceb1fbc924c853579163d872791e` in the
[b7 Release's build-info.json](https://github.com/omd-local/markdown-everything/releases/download/v0.3.0b7/build-info.json).
Local AI also uses `local_ollama_transport.version` equal to `1`.
`omd doctor` lists installed and missing optional tools; install only the tools
needed for the sources you plan to capture. The existing
[manual installation route](../README.md#manual-install) describes Python and
optional converters for users who manage their own environment.

## Connect OMD Home

1. In Obsidian, open **Settings > OMD Home > Capture and processing**.
2. Choose **Detect OMD** or **Check again** and check the executable and version
   shown by the plugin.
3. If automatic discovery fails despite the commands above succeeding, use
   **Advanced OMD paths** to select the absolute executable path printed by
   `command -v omd`. Verify that exact executable with `--version` and
   `capabilities --json`, then check again. An existing custom override remains
   authoritative; clear a stale override to resume automatic discovery.
4. Open **Capture**, paste `https://example.com`, leave AI options off, and run
   **Capture**. When capture completes, run **OMD Home: Open home** and open the
   new note in **OMD Inbox**. This webpage note is under `Sources/Web/` in your
   vault. Check it before enabling optional processing.

OMD Home uses the selected executable directly. Installing the CLI does not
require enabling the deferred browser UI. OCR, transcription and local models
are optional and have their own readiness checks.
Native Obsidian formula rendering and general table fidelity remain separate
acceptance work.

## Install the Release wheel in an isolated environment

Use this alternative if you manage Python yourself. It leaves an existing
Homebrew environment unchanged and does not require a pull-request artifact.

1. Open the [OMD 0.3.0b7 Release](https://github.com/omd-local/markdown-everything/releases/tag/v0.3.0b7).
   Download **omd-0.3.0b7-py3-none-any.whl**, **SHA256SUMS**, and
   **build-info.json** into one folder. `omd-0.3.0b7.tar.gz` is the source
   distribution; it is not needed for the wheel installation.
2. In Terminal, enter that folder and verify the downloaded files:

   ```bash
   shasum -a 256 -c <(grep -E ' (omd-0.3.0b7-py3-none-any.whl|build-info.json)$' SHA256SUMS)
   ```

   Both files must report `OK`. Retain `build-info.json` for the source commit
   comparison after installation. Checksums detect mismatched files; they are
   not Apple signing or notarization.
3. Check `python3 --version`. The core CLI requires Python 3.10+; Python 3.11+
   also supports the optional Pillow document tools. If Python is missing,
   install the macOS installer from [python.org](https://www.python.org/downloads/macos/),
   finish its installer, then open a new Terminal and check again.
4. Create a new environment. The directory below must not already contain an
   environment; choose a different new directory if you have used it before.
   Replace the wheel path with the extracted wheel's absolute path:

   ```bash
   python3 -m venv "$HOME/.local/share/omd/b7"
   "$HOME/.local/share/omd/b7/bin/python" -m pip install "/absolute/path/omd-0.3.0b7-py3-none-any.whl"
   "$HOME/.local/share/omd/b7/bin/omd" --version
   "$HOME/.local/share/omd/b7/bin/omd" capabilities --json
   ```

   Expect `omd 0.3.0b7`, `protocol_version: 1`, and `build_revision` matching
   the Release's full source commit. A different revision means you are checking
   a different build; resolve that before connecting the plugin.
5. Return to **Settings > OMD Home > Capture and processing > Advanced OMD paths**.
   Set the OMD executable override to the absolute path of
   `~/.local/share/omd/b7/bin/omd` (expand `~` to your home directory).
   If a Python override is needed, use that environment's `bin/python`.
   Run **Check again** and confirm b7.

The wheel contains the core CLI and its license, not Python, OCR, transcription
or document converters. Run its `omd doctor`; for common PDF/Office/web
conversion, install converters into the same environment:

```bash
"$HOME/.local/share/omd/b7/bin/python" -m pip install \
  'markitdown[docx,outlook,pdf,pptx,xls,xlsx]>=0.1.6,<0.2' \
  'pillow @ https://github.com/omd-local/markdown-everything/releases/download/pillow-13.0.0-omd.1/pillow-13.0.0%2Bomd.1.tar.gz#sha256=12917bf554d268cf89e303dfe7104731a868475fc90495386e333250b8f845f7'
"$HOME/.local/share/omd/b7/bin/omd" doctor
```

These converters require Python 3.11+ and build the explicitly identified
`13.0.0+omd.1` Pillow source backport. Have a C compiler, Python development
headers and Pillow's native image-library build prerequisites available; see
the [backport installation and verification policy](pillow-backport.md).
The pin fails if its exact source asset is unavailable or has a different hash;
do not replace it with an unpatched broad PyPI requirement. This is a GitHub
Release installation route, not a public PyPI package upload.
The temporary backport applies the
[official Pillow fix](https://github.com/python-pillow/Pillow/commit/f1d7ae17507a9131ee5f7599dd045a6ef4d40e08).
The [final release CI](https://github.com/omd-local/markdown-everything/actions/runs/52747572767)
and independent installation checks verify the remediated artifacts while
retaining the original version-based audit (`raw_audit_clean: false`). This is
not a scanner-clean claim. The backport maintenance review expires on **2027-01-13 UTC**.

After installing or upgrading the converters, verify the installed dependency:

```bash
"$HOME/.local/share/omd/b7/bin/python" -c 'import importlib.metadata; from PIL import __version__, _imaging; assert importlib.metadata.version("pillow") == __version__ == _imaging.PILLOW_VERSION == "13.0.0+omd.1"'
"$HOME/.local/share/omd/b7/bin/python" -m pip check
```

Install only the optional tools your
sources require; the [README](../README.md#optional-transcription-and-ocr)
describes OCR, media and transcription tools. Do not use `sudo pip`.

## Enable DeepSeek only when needed

After **Check again** confirms b7, select DeepSeek in OMD Home and follow its
credential setup. The capabilities response reports DeepSeek disclosure
`status: "ready"`, `reviewed_on: "2026-11-18"`, and
`expires_on: "2027-02-16"` while that review remains current. An expired review
still blocks sending. A ready disclosure does not validate a key or guarantee
model availability; each request still requires the plugin's content preview
and explicit consent. The maintainer confirmed real-account acceptance on
2026-12-03. Capture does not require Hosted AI.

## Install local models only when needed

Install and start [Ollama](https://ollama.com/download), select a text model in
OMD Home, then run **Check setup**. If it is missing, use **Copy install command**
and run that command in Terminal. For the default text model:

```bash
ollama pull qwen3:4b-instruct
```

Wait for the download to finish and run **Check setup** again. Installing Ollama
does not install a model. An embedding model such as `bge-m3` is a separate
optional download for semantic search; follow the plugin's model guidance.
Copying an install command does not execute it or select a different model.

## If Homebrew reports Command Line Tools or Tahoe errors

Errors such as **your Command Line Tools are outdated** or **Xcode alone is not
sufficient on Tahoe** mean the Homebrew route has not finished. Retrying OMD
detection will not complete a failed installation.

Collect the complete failing command and error together with these read-only
diagnostics:

```bash
sw_vers
xcode-select -p
pkgutil --pkg-info com.apple.pkg.CLTools_Executables
brew config
```

Apple's [Command Line Tools installation guide](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools)
explains the installation dialog and checking Software Update after a macOS
upgrade. The message **install requested** only acknowledges the request; finish
the dialog or update and verify the result. When tools are already installed,
check their version and selected directory before repeating the installation.
Consult [Homebrew's installation requirements](https://docs.brew.sh/Installation)
for the route your Mac supports. This guide does not resolve the underlying
system-tool mismatch or require accepting a full Xcode license as a blanket fix.

For **omd: command not found**, first confirm the installation completed. If an
executable exists outside the shell PATH, select its verified absolute path in
OMD Home. If it does not exist, finish the CLI installation before checking again.
