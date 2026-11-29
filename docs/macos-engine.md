# Connect the OMD command-line backend to Obsidian on macOS

OMD Home is the Obsidian interface. Home, Inbox and the Markdown calendar can
open without OMD installed. Capture, engine-backed AI and note enrichment use
an independently installed OMD command-line backend. The plugin detects that
backend; it does not run Homebrew or install system tools for you.

The **OMD Home 0.2.3 candidate uses the existing public OMD 0.3.0b5 backend**.
Its required capture, capabilities and AI contracts are already in b5. Engine
PR #16 supplies this connection guide, not a new engine release or an App/PKG
download. Installing the Obsidian plugin itself requires no Apple signing or
notarization setup.

Install the plugin using the [English Mac guide](https://github.com/omd-local/obsidian-omd-home/blob/agent/public-beta-first-install/docs/getting-started-mac.en.md#manual-install)
or [简体中文 Mac 指南](https://github.com/omd-local/obsidian-omd-home/blob/agent/public-beta-first-install/docs/getting-started-mac.md#manual-install).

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
