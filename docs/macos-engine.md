# Connect the OMD command-line backend to Obsidian on macOS

OMD Home is the Obsidian interface. Home, Inbox and the Markdown calendar can
open without OMD installed. Capture, engine-backed AI and note enrichment use
an independently installed OMD command-line backend. The plugin detects that
backend; it does not run Homebrew or install system tools for you.

The **OMD Home 0.2.3 candidate supports basic Capture with public OMD 0.3.0b5**.
Optional **DeepSeek testing requires the OMD 0.3.0b6 candidate** from
[merged Engine PR #16](https://github.com/omd-local/markdown-everything/pull/16).
The latest public engine Release and Homebrew formula remain **0.3.0b5**;
merging the PR does not upgrade an existing installation.
This is an independently installed Python CLI wheel; installing the Obsidian
plugin itself requires no Apple signing or notarization setup.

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

The capability response should report `package_version` as `0.3.0b5`,
`protocol_version` as `1`, and `enrich_note.supported` as `true`.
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
4. Test Capture with a small public webpage or saved HTML file and AI options
   off. Check the resulting Markdown before enabling optional processing.

OMD Home uses the selected executable directly. Installing the CLI does not
require enabling the deferred browser UI. OCR, transcription and local models
are optional and have their own readiness checks.

## Test the b6 DeepSeek candidate

Keep the existing b5 installation for basic Capture. For DeepSeek testing,
install b6 alongside it:

1. Open [verified CI run 46249262677](https://github.com/omd-local/markdown-everything/actions/runs/46249262677)
   and download [**omd-engine-pr-wheel**](https://github.com/omd-local/markdown-everything/actions/runs/46249262677/artifacts/15304603905).
   GitHub requires sign-in. This fixed artifact expires on **2026-12-13**;
   the merged PR does not promise a replacement run. If it expires or cannot be
   downloaded, follow the [pinned merged-source alternative](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.en.md#deepseek-merged-source)
   ([中文备用路线](https://github.com/omd-local/obsidian-omd-home/blob/main/docs/getting-started-mac.md#deepseek-merged-source)),
   then continue at step 5 below.
2. Extract the ZIP. Open `build-info.json` and check that its PR head is
   `6c115890ff7836c63a1705c8457ae001882e4a65`; retain its tested commit and
   workflow run URL. The installed wheel's `build_revision` must match that
   original `tested_commit`, not the later squash merge `8f9a722` used by the
   source alternative. In Terminal, enter the extracted
   folder and run `shasum -a 256 -c SHA256SUMS`; all files should report `OK`.
   These checks detect mismatched files, not a separately signed release.
3. Check `python3 --version`. The core CLI requires Python 3.10+; Python 3.11+
   also supports the optional Pillow 13 document tools. If Python is missing,
   install the macOS installer from [python.org](https://www.python.org/downloads/macos/),
   finish its installer, then open a new Terminal and check again.
4. Create a new environment. The directory below must not already contain an
   environment; choose a different new directory if you have used it before.
   Replace the wheel path with the extracted wheel's absolute path:

   ```bash
   python3 -m venv "$HOME/.local/share/omd/b6-test"
   "$HOME/.local/share/omd/b6-test/bin/python" -m pip install "/absolute/path/omd-0.3.0b6-py3-none-any.whl"
   "$HOME/.local/share/omd/b6-test/bin/omd" --version
   "$HOME/.local/share/omd/b6-test/bin/omd" capabilities --json
   ```

   Expect `omd 0.3.0b6`, `protocol_version: 1`, and a DeepSeek disclosure record
   with `status: "ready"`, `reviewed_on: "2026-11-18"`, and
   `expires_on: "2027-02-16"`. An expired review still blocks sending.
5. Return to **Settings > OMD Home > Capture and processing > Advanced OMD paths**.
   Set the OMD executable override to the absolute path of
   `~/.local/share/omd/b6-test/bin/omd` (expand `~` to your home directory).
   If a Python override is needed, use that environment's `bin/python`.
   Run **Check again** and confirm b6 before selecting DeepSeek.
   Follow the plugin's credential and per-request consent steps. A ready
   disclosure does not validate a key or guarantee model availability.

The artifact contains the core CLI and its license, not Python, OCR,
transcription, or document converters. Before using this environment for
Capture, run its `omd doctor` and install the optional tools required for your
source using the [manual installation guidance](../README.md#manual-install).
Use the same environment's `bin/python -m pip` for Python conversion packages.
For a basic capture test with existing tools, select the verified b5 executable
again in **Advanced OMD paths**, then run **Check again**. Do not uninstall b5 or
run `sudo pip` to try the candidate.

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
