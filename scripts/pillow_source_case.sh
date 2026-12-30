#!/usr/bin/env bash
set -euo pipefail
if [ "$#" -lt 4 ]; then
  printf 'Expected PHASE RUNNER MINOR ABSOLUTE_SETUP_PYTHON [CASE_ROOT].\n' >&2
  exit 2
fi
case "$4" in
  /*) ;;
  *) printf 'The selected setup-python executable must be absolute.\n' >&2; exit 2 ;;
esac
exec "$4" -I - "$@" <<'PY'
"""Run one visible source-build stage without sharing an ARM case environment."""
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

PHASES = ("bootstrap", "target", "cache", "prerequisites", "tooling", "build", "install", "freeze", "verify")
BUDGET_SECONDS = 1500
ARCHIVE = "pillow-13.0.0+omd.1.tar.gz"
TARGET_PROBE = r"""import json
import os
import platform
from pathlib import Path
import sys
import sysconfig
import subprocess

runner = os.environ["DECLARED_RUNNER"]
requested_python = os.environ["DECLARED_PYTHON"]
targets = {
    "ubuntu-latest": {"system": "Linux", "cpu": "x86_64", "macos_major": None},
    "macos-15": {
        "system": "Darwin", "cpu": "arm64", "macos_major": "15",
        "toolchain": {
            "developer_dir": "/Applications/Xcode_16.4.app/Contents/Developer",
            "xcode_version": "16.4", "xcode_build": "16F6", "sdk_version": "15.5",
        },
    },
    "macos-15-intel": {"system": "Darwin", "cpu": "x86_64", "macos_major": "15"},
}
actual = {
    "system": platform.system(),
    "os": platform.platform(),
    "cpu": platform.machine(),
    "macos_version": platform.mac_ver()[0],
    "linux_release": platform.freedesktop_os_release() if platform.system() == "Linux" else None,
    "implementation": platform.python_implementation(),
    "python_version": platform.python_version(),
    "python": sys.version,
    "python_minor": list(sys.version_info[:2]),
    "abi": sysconfig.get_config_var("SOABI"),
}
if runner == "macos-15":
    toolchain = {"developer_dir": os.environ.get("DEVELOPER_DIR")}
    commands = {
        "xcode": ["xcodebuild", "-version"],
        "sdk_version": ["xcrun", "--sdk", "macosx", "--show-sdk-version"],
        "sdk_path": ["xcrun", "--sdk", "macosx", "--show-sdk-path"],
        "clang_path": ["xcrun", "--find", "clang"],
        "clang_version": ["xcrun", "clang", "--version"],
    }
    for name, argv in commands.items():
        try:
            result = subprocess.run(argv, capture_output=True, text=True, check=False)
            record = {"argv": argv, "returncode": result.returncode,
                      "stdout": result.stdout, "stderr": result.stderr}
        except OSError as error:
            record = {"argv": argv, "returncode": None, "stdout": "", "stderr": str(error)}
        toolchain[name] = record
    actual["toolchain"] = toolchain
proof = {"declared_runner": runner, "declared_python": requested_python,
         "expected": targets.get(runner), "actual": actual}
output = Path("pillow-build-evidence/execution-target.json")
output.parent.mkdir(exist_ok=True)
with output.open("x") as stream:
    json.dump(proof, stream, indent=2)
    stream.write("\n")
print(json.dumps(proof, indent=2))
expected = targets.get(runner)
if expected is None:
    raise SystemExit(f"Unreviewed source-build runner: {runner}")
requested_minor = [int(value) for value in requested_python.split(".")]
if (actual["implementation"] != "CPython"
        or actual["python_minor"] != requested_minor
        or actual["system"] != expected["system"]
        or actual["cpu"] != expected["cpu"]
        or (expected["macos_major"] is not None
            and actual["macos_version"].split(".")[0] != expected["macos_major"])):
    raise SystemExit("Actual source-build target differs from the declared matrix target")
if runner == "macos-15":
    selected = expected["toolchain"]
    measured = actual["toolchain"]
    if any(measured[name]["returncode"] != 0 for name in commands):
        raise SystemExit("Selected Xcode toolchain probe failed; command evidence retained")
    developer = Path(selected["developer_dir"]).resolve()
    sdk_path = Path(measured["sdk_path"]["stdout"].strip()).resolve()
    clang_path = Path(measured["clang_path"]["stdout"].strip()).resolve()
    if (measured["developer_dir"] != selected["developer_dir"]
            or measured["xcode"]["stdout"].strip().splitlines() != [
                f"Xcode {selected['xcode_version']}", f"Build version {selected['xcode_build']}"]
            or measured["sdk_version"]["stdout"].strip() != selected["sdk_version"]
            or not sdk_path.is_relative_to(developer)
            or not clang_path.is_relative_to(developer)
            or not measured["clang_version"]["stdout"].strip()):
        raise SystemExit("Actual Xcode/SDK differs from the reviewed stable toolchain")
"""
CACHE_SETUP = r"""printf 'PIP_CACHE_DIR=%s\n' "$(mktemp -d "$RUNNER_TEMP/omd-pillow-cache.XXXXXX")" >> "$GITHUB_ENV"
"""
LINUX_PREREQUISITES = r"""sudo apt-get update
sudo apt-get install -y libjpeg-dev zlib1g-dev libtiff-dev libfreetype6-dev liblcms2-dev libwebp-dev libopenjp2-7-dev
"""
MAC_PREREQUISITES = r"""# Reuse existing required libraries instead of upgrading unrelated
# optional codecs and recursively compiling CMake on Intel runners.
for formula in jpeg-turbo libtiff; do
  if ! brew list --versions "$formula" >/dev/null; then
    brew install "$formula"
  fi
done
jpeg_root="$(brew --prefix jpeg-turbo)"
tiff_root="$(brew --prefix libtiff)"
test -r "$jpeg_root/include/jpeglib.h"
test -r "$jpeg_root/lib/libjpeg.dylib"
test -r "$tiff_root/include/tiff.h"
test -r "$tiff_root/lib/libtiff.dylib"
printf 'JPEG_ROOT=%s\nTIFF_ROOT=%s\n' "$jpeg_root" "$tiff_root" >> "$GITHUB_ENV"
cat > "$RUNNER_TEMP/omd-zlib-probe.c" <<'C'
#include <zlib.h>
int main(void) { return zlibVersion()[0] ? 0 : 1; }
C
xcrun clang "$RUNNER_TEMP/omd-zlib-probe.c" -lz -o "$RUNNER_TEMP/omd-zlib-probe"
"$RUNNER_TEMP/omd-zlib-probe"
"""
MAC_ENV = {name: "1" for name in ("HOMEBREW_NO_AUTO_UPDATE", "HOMEBREW_NO_INSTALL_UPGRADE", "HOMEBREW_NO_INSTALLED_DEPENDENTS_CHECK")}
INTERPRETER_PROBE = """import json,platform,site,sys,sysconfig
print(json.dumps({'executable':sys.executable,'prefix':sys.prefix,'base_prefix':sys.base_prefix,'site_packages':site.getsitepackages(),'minor':list(sys.version_info[:2]),'implementation':platform.python_implementation(),'cpu':platform.machine(),'abi':sysconfig.get_config_var('SOABI')}))
"""


class CaseFailure(RuntimeError):
    def __init__(self, message, exit_code=1):
        super().__init__(message)
        self.exit_code = exit_code if 0 < exit_code < 256 else 1


def require(condition, message):
    if not condition:
        raise CaseFailure(message)


def digest(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")
    temporary.replace(path)


def save(state):
    write_json(Path(state["paths"]["case_root"]) / "state.json", state)
    write_json(Path(state["paths"]["evidence_root"]) / "case-progress.json", {
        key: value for key, value in state.items() if not key.startswith("_")
    })


def command_environment(state):
    env = os.environ.copy()
    paths = state["paths"]
    env["RUNNER_TEMP"] = paths["temporary_root"]
    if paths["cache_root"]:
        env["PIP_CACHE_DIR"] = paths["cache_root"]
    env.update(state.get("native_env", {}))
    if state["mode"] == "bundled-arm":
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        env.pop("PIP_NO_CACHE_DIR", None)
        env["PYTHONNOUSERSITE"] = "1"
        env["PIP_CONFIG_FILE"] = os.devnull
        env["VIRTUAL_ENV"] = paths["venv_root"]
        env["TMPDIR"] = paths["temporary_root"]
        for entry in state["_base_path"].split(os.pathsep):
            path = Path(entry).resolve()
            owned = [parent for parent in (path, *path.parents) if parent.name.startswith("omd-pillow-macos-15-py")]
            require(not owned or all(parent == Path(paths["case_root"]) for parent in owned), "PATH contains another ARM case")
        env["PATH"] = str(Path(paths["venv_root"]) / "bin") + os.pathsep + state["_base_path"]
    return env


def kill_group(process, number):
    try:
        os.killpg(process.pid, number)
    except ProcessLookupError:
        pass


def run_command(state, label, command, cwd=None, env=None):
    """One case-wide deadline; terminate descendants, retain raw output, fail normally."""
    phase = state["_phase"]
    directory = Path(state["paths"]["evidence_root"])
    stem = f"stage-{phase}-{len(state['commands']):02d}-{label}"
    stdout, stderr = directory / (stem + ".stdout"), directory / (stem + ".stderr")
    cwd = str(Path(cwd or state["paths"]["work_root"]).resolve())
    env = command_environment(state) if env is None else env
    remaining = state["_deadline_monotonic"] - time.monotonic()
    timed_out, code = remaining <= 0, 124
    with stdout.open("xb") as out, stderr.open("xb") as err:
        if not timed_out:
            try:
                process = subprocess.Popen(command, cwd=cwd, env=env, stdout=out, stderr=err, start_new_session=True)
            except OSError as error:
                err.write(str(error).encode())
                code = 127
            else:
                try:
                    code = process.wait(timeout=remaining)
                except subprocess.TimeoutExpired:
                    timed_out = True
                    kill_group(process, signal.SIGTERM)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
                    code = 124
                finally:
                    # A completed direct child can still leave descendants in its group.
                    kill_group(process, signal.SIGKILL)
                    process.wait()
    state["commands"].append({
        "phase": phase, "label": label, "command": list(command), "cwd": cwd,
        "exit_code": code, "timed_out": timed_out,
        "stdout": stdout.name, "stderr": stderr.name,
        "stdout_sha256": digest(stdout), "stderr_sha256": digest(stderr),
        "environment": {name: env.get(name) for name in ("PIP_CACHE_DIR", "PYTHONPATH", "DEVELOPER_DIR", "PYTHONHOME", "PIP_CONFIG_FILE", "VIRTUAL_ENV", "PIP_NO_CACHE_DIR", "TMPDIR", "PATH", "PYTHONNOUSERSITE")},
    })
    save(state)
    print(f"{state['case_id']} {phase}/{label}: exit={code}", flush=True)
    if code != 0:
        raise CaseFailure(f"{label} failed (exit {code}, timeout={timed_out})", code)
    return stdout.read_text()


def check_phase(state, phase):
    require(not state.get("failed_phase"), "A failed case cannot resume or overwrite evidence")
    completed = state["phases"]
    require(completed == list(PHASES[:len(completed)]), "Recorded case phase order changed")
    require(len(completed) < len(PHASES) and phase == PHASES[len(completed)], "Case phase was skipped, repeated or reordered")


def validate_case_paths(state):
    if state["mode"] != "bundled-arm":
        return
    paths = state["paths"]
    names = ("case_root", "venv_root", "cache_root", "evidence_root", "source_root", "repeat_root", "work_root", "temporary_root")
    for name in names:
        value = paths[name]
        require(isinstance(value, str) and Path(value).is_absolute(), "Missing/relative case root: " + name)
        path = Path(value)
        require(str(path.resolve()) == value, "Linked or aliased case root: " + name)
        require(not path.exists() or path.is_dir(), "Case root is not a directory: " + name)
    root = Path(paths["case_root"])
    runner_temp = Path(paths["runner_temp"])
    require(runner_temp.is_absolute() and str(runner_temp.resolve()) == str(runner_temp) and root != runner_temp and root.is_relative_to(runner_temp), "Private case is outside actual runner temp")
    require(runner_temp == Path(os.environ["RUNNER_TEMP"]).resolve(), "Runner temp differs from the actual phase environment")
    for name in names[1:]:
        path = Path(paths[name])
        require(path != root and path.is_relative_to(root), "Case path escapes private parent: " + name)
    private = [Path(paths[name]) for name in ("venv_root", "cache_root", "evidence_root", "source_root", "repeat_root")]
    for index, left in enumerate(private):
        for right in private[index + 1:]:
            require(not left.is_relative_to(right) and not right.is_relative_to(left), "Private case roots overlap")
    require(Path(paths["evidence_root"]) == Path(paths["work_root"]) / "pillow-build-evidence", "Evidence/work boundary mismatch")
    require(Path(paths["source_root"]) == Path(paths["temporary_root"]) / "pillow-source", "Source boundary mismatch")
    require(Path(paths["repeat_root"]) == Path(paths["temporary_root"]) / "pillow-source-repeat", "Repeat boundary mismatch")


def validate_case_proofs(state):
    if state["mode"] != "bundled-arm":
        return
    validate_case_paths(state)
    paths, interpreter = state["paths"], state["interpreter"]
    venv, evidence = Path(paths["venv_root"]), Path(paths["evidence_root"])
    require(interpreter["prefix"] == str(venv), "Actual interpreter prefix is not the private venv")
    require(interpreter["base_prefix"] == interpreter["setup_prefix"], "Venv base differs from selected setup interpreter")
    require(interpreter["config"]["include-system-site-packages"] == "false", "Venv inherits system packages")
    # Resolve module directories, not venv/bin/python: the latter may legitimately link to the base interpreter.
    require(Path(interpreter["executable"]).parent == venv / "bin", "Actual executable invocation is outside the private venv")
    sites = [Path(value).resolve() for value in interpreter["site_packages"]]
    require(sites and all(value.is_relative_to(venv) for value in sites), "Site-packages escapes the private venv")
    proof = read_json(evidence / "installed-artifact-proof.json")
    require(proof["platform"]["executable"] == interpreter["executable"], "Installed proof uses another interpreter")
    for module in proof["modules"].values():
        path = Path(module["path"]).resolve()
        require(path.is_file() and any(path.is_relative_to(site) for site in sites), "Imported module escapes this case's site-packages")
    identity = read_json(evidence / "wheel-identity.json")
    require(identity == proof["wheel_identity"], "Frozen/installed wheel identities contradict")
    require(Path(identity["wheel_path"]).is_absolute() and Path(identity["wheel_path"]).resolve().is_relative_to(Path(paths["cache_root"])), "Wheel is outside this case's cache")
    source = state["source"]
    require(source["archive"] == str(Path(paths["source_root"]) / ARCHIVE), "Source archive path mismatch")
    require(source["repeat_archive"] == str(Path(paths["repeat_root"]) / ARCHIVE), "Repeat archive path mismatch")
    for url in (identity["source_url"], read_json(evidence / "retained-wheel/origin.json")["url"]):
        parsed = urlsplit(url)
        require(parsed.scheme == "file" and not parsed.netloc and unquote(parsed.path) == source["archive"], "Wheel origin refers to another case source")
    for name in ("official-imagemath", "normal-codecs", "pip-check"):
        command = read_json(evidence / (name + ".command.json"))
        require(command["command"][0] == interpreter["executable"] and command["exit_code"] == 0, "Runtime command uses another interpreter or failed")
        require(command["cwd"] == (None if name == "pip-check" else str(evidence)), "Runtime command cwd belongs to another case")
        if name == "official-imagemath":
            require(str(evidence / "test_official_imagemath.py") in command["command"], "Official test belongs to another evidence root")
            require("--junitxml=" + str(evidence / "official-imagemath.xml") in command["command"], "Official XML belongs to another evidence root")
    require(source["comparison_exit_code"] == 0, "Repeat archive comparison failed")
    require(digest(source["archive"]) == source["archive_sha256"] == source["repeat_archive_sha256"] == digest(source["repeat_archive"]), "Source/repeat bytes changed")
    invocation = [command for command in state["commands"] if command["label"] == "verify-installed"]
    require(len(invocation) == 1 and invocation[0]["cwd"] == paths["work_root"] and invocation[0]["command"][0] == interpreter["executable"], "Helper invocation does not bind inherited pip-check cwd/interpreter")


def event_head():
    event = read_json(os.environ["GITHUB_EVENT_PATH"])
    return event["pull_request"]["head"]["sha"] if os.environ["GITHUB_EVENT_NAME"] == "pull_request" else event.get("after", os.environ["GITHUB_SHA"])


def validate_identity(state):
    run, checkout = state["run"], state["paths"]["checkout_root"]
    require(run["event_name"] == os.environ["GITHUB_EVENT_NAME"] and run["workflow_event_head"] == event_head() and run["github_sha"] == os.environ["GITHUB_SHA"], "Event/head identity changed between case phases")
    require(checkout == state["repo"] == str(Path.cwd().resolve()) == str(Path(os.environ["GITHUB_WORKSPACE"]).resolve()), "Actual checkout directory changed between phases")
    for label, expression, expected in (("checkout-sha-check", "HEAD", run["checkout_sha"]), ("checkout-tree-check", "HEAD^{tree}", run["checkout_tree"])):
        actual = run_command(state, label, ["git", "rev-parse", expression], checkout).strip()
        require(actual == expected, "Actual checkout commit/tree changed between phases")


def bootstrap(runner, minor, base_python):
    require((runner, minor) in {(r, p) for r in ("ubuntu-latest", "macos-15") for p in ("3.11", "3.12", "3.13")} | {("macos-15-intel", "3.12")}, "Unreviewed source case")
    require(Path(base_python).is_absolute() and Path(base_python).is_file(), "Selected setup interpreter is missing or relative")
    repo, temporary = Path.cwd().resolve(), Path(os.environ["RUNNER_TEMP"]).resolve()
    require(repo == Path(os.environ["GITHUB_WORKSPACE"]).resolve(), "Source stages must start in the reviewed checkout")
    root = Path(tempfile.mkdtemp(prefix=f"omd-pillow-{runner}-py{minor.replace('.', '')}-", dir=temporary)).resolve()
    bundled = runner == "macos-15"
    work = root / "work" if bundled else repo
    scratch = root / "tmp" if bundled else temporary
    work.mkdir(exist_ok=True)
    scratch.mkdir(exist_ok=True)
    evidence = work / "pillow-build-evidence"
    evidence.mkdir(exist_ok=not bundled)
    started = time.time()
    event_name = os.environ["GITHUB_EVENT_NAME"]
    state = {
        "schema_version": 1, "case_id": f"{runner}-py{minor}", "mode": "bundled-arm" if bundled else "single-job",
        "declared_runner": runner, "declared_python": minor,
        "run": {"id": int(os.environ["GITHUB_RUN_ID"]), "attempt": int(os.environ["GITHUB_RUN_ATTEMPT"]), "event_name": event_name, "workflow_event_head": event_head(), "github_sha": os.environ["GITHUB_SHA"]},
        "paths": {"runner_temp": str(temporary), "checkout_root": str(repo), "case_root": str(root), "venv_root": str(root / "venv") if bundled else None, "cache_root": str(scratch / "omd-pillow-cache") if bundled else None, "work_root": str(work), "temporary_root": str(scratch), "evidence_root": str(evidence), "source_root": str(scratch / "pillow-source"), "repeat_root": str(scratch / "pillow-source-repeat")},
        "deadline": {"budget_seconds": BUDGET_SECONDS, "started_at_utc": datetime.fromtimestamp(started, timezone.utc).isoformat(), "expires_at_utc": datetime.fromtimestamp(started + BUDGET_SECONDS, timezone.utc).isoformat()},
        "phases": [], "commands": [], "native_env": {}, "repo": str(repo),
        "_phase": "bootstrap", "_deadline_monotonic": time.monotonic() + BUDGET_SECONDS, "_base_path": os.environ.get("PATH", ""),
    }
    save(state)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as stream:
        stream.write(f"case_root={root}\nevidence_dir={evidence}\n")
    validate_case_paths(state)
    state["run"]["checkout_sha"] = run_command(state, "checkout-sha", ["git", "rev-parse", "HEAD"], repo).strip()
    state["run"]["checkout_tree"] = run_command(state, "checkout-tree", ["git", "rev-parse", "HEAD^{tree}"], repo).strip()
    setup = json.loads(run_command(state, "setup-interpreter", [base_python, "-I", "-c", INTERPRETER_PROBE]))
    require(setup["minor"] == [int(value) for value in minor.split(".")] and setup["implementation"] == "CPython", "Setup interpreter differs from the declared CPython minor")
    python = str(root / "venv/bin/python") if bundled else base_python
    if bundled:
        run_command(state, "create-venv", [base_python, "-m", "venv", str(root / "venv")])
    measured = json.loads(run_command(state, "case-interpreter", [python, "-I", "-c", INTERPRETER_PROBE]))
    config = None
    if bundled:
        config = dict(line.split("=", 1) for line in (root / "venv/pyvenv.cfg").read_text().splitlines() if "=" in line)
        config = {key.strip(): value.strip() for key, value in config.items()}
        require(config["include-system-site-packages"] == "false" and measured["prefix"] == str(root / "venv") and measured["base_prefix"] == setup["prefix"], "Actual venv isolation differs from selected setup interpreter")
    state["interpreter"] = {"setup_python": base_python, "setup_executable": setup["executable"], "setup_realpath": str(Path(base_python).resolve()), "setup_prefix": setup["prefix"], **{key: measured[key] for key in ("executable", "prefix", "base_prefix", "site_packages")}, "config": config}
    state["python"] = python
    return state


def execute_stage(state, phase):
    paths, python, repo = state["paths"], state["python"], Path(state["repo"])
    if phase == "target":
        env = command_environment(state)
        env.update(DECLARED_RUNNER=state["declared_runner"], DECLARED_PYTHON=state["declared_python"])
        run_command(state, "target", [python, "-c", TARGET_PROBE], env=env)
    elif phase == "cache":
        if state["mode"] == "bundled-arm":
            run_command(state, "cache", ["/bin/bash", "-e", "-o", "pipefail", "-c", 'mkdir "$PIP_CACHE_DIR"'])
        else:
            run_command(state, "cache", ["/bin/bash", "-e", "-o", "pipefail", "-c", CACHE_SETUP])
            lines = Path(os.environ["GITHUB_ENV"]).read_text().splitlines()
            paths["cache_root"] = [line.split("=", 1)[1] for line in lines if line.startswith("PIP_CACHE_DIR=")][-1]
    elif phase == "prerequisites":
        if state["declared_runner"] == "ubuntu-latest":
            run_command(state, "linux-prerequisites", ["/bin/bash", "-e", "-o", "pipefail", "-c", LINUX_PREREQUISITES])
        else:
            env = command_environment(state)
            env.update(MAC_ENV)
            if state["mode"] == "bundled-arm":
                env["GITHUB_ENV"] = str(Path(paths["case_root"]) / "native.env")
            run_command(state, "macos-prerequisites", ["/bin/bash", "-e", "-o", "pipefail", "-c", MAC_PREREQUISITES], env=env)
            for line in Path(env["GITHUB_ENV"]).read_text().splitlines():
                if line.startswith(("JPEG_ROOT=", "TIFF_ROOT=")):
                    key, value = line.split("=", 1)
                    state["native_env"][key] = value
    elif phase == "tooling":
        run_command(state, "tooling", [python, "-m", "pip", "install", "pip==26.2.1", "pytest", "pytest-timeout", "pytest-cov", "defusedxml", "packaging"])
    elif phase == "build":
        builder = str(repo / "packaging/pillow-backport/build_backport.py")
        for label, path in (("build-source", paths["source_root"]), ("build-repeat", paths["repeat_root"])):
            run_command(state, label, [python, builder, "--output-dir", path])
        source, repeat = Path(paths["source_root"]) / ARCHIVE, Path(paths["repeat_root"]) / ARCHIVE
        run_command(state, "compare-source", ["cmp", str(source), str(repeat)])
        state["source"] = {"archive": str(source), "repeat_archive": str(repeat), "archive_sha256": digest(source), "repeat_archive_sha256": digest(repeat), "comparison_exit_code": 0}
        shutil.copyfile(Path(paths["source_root"]) / "provenance.json", Path(paths["evidence_root"]) / "source-provenance.json")
        shutil.copyfile(repo / "packaging/pillow-backport/manifest.json", Path(paths["evidence_root"]) / "reviewed-manifest.json")
    elif phase == "install":
        run_command(state, "install-source", [python, "-m", "pip", "install", "--no-deps", state["source"]["archive"]])
    elif phase in ("freeze", "verify"):
        command = [python, str(repo / "scripts/audit_pillow_backport.py")]
        if phase == "freeze":
            command.append("--freeze-wheel")
        command.extend(["--verify-only", "--source-archive", state["source"]["archive"], "--cache-dir", paths["cache_root"], "--output-dir", "pillow-build-evidence"])
        run_command(state, "freeze-wheel" if phase == "freeze" else "verify-installed", command)
        if phase == "verify":
            run_command(state, "pip-check", [python, "-m", "pip", "check"])
    else:
        raise CaseFailure("Unknown executable phase")


def finish_boundary(state):
    validate_case_proofs(state)
    elapsed = BUDGET_SECONDS - (state["_deadline_monotonic"] - time.monotonic())
    require(elapsed <= BUDGET_SECONDS, "Case exceeded its full deadline")
    state["deadline"]["elapsed_seconds"] = elapsed
    save(state)
    evidence = Path(state["paths"]["evidence_root"])
    boundary = {key: state[key] for key in ("schema_version", "case_id", "mode", "declared_runner", "declared_python", "run", "paths", "interpreter", "deadline", "phases", "commands", "source")}
    entries = sorted(evidence.rglob("*"))
    require(all(not path.is_symlink() and (path.is_file() or path.is_dir()) for path in entries), "Evidence contains linked or special entries")
    boundary["evidence_hashes"] = {path.relative_to(evidence).as_posix(): digest(path) for path in entries if path.is_file() and path != evidence / "case-boundary.json"}
    with (evidence / "case-boundary.json").open("x") as stream:
        json.dump(boundary, stream, indent=2, sort_keys=True)
        stream.write("\n")


def main():
    state = None
    try:
        phase, runner, minor, base_python, *roots = sys.argv[1:]
        require(phase in PHASES, "Unknown source-build phase")
        if phase == "bootstrap":
            require(not roots, "Bootstrap always requires a new private state root")
            state = bootstrap(runner, minor, base_python)
        else:
            require(len(roots) == 1 and bool(roots[0]), "A nonempty successful bootstrap root is required")
            root = Path(roots[0])
            require(root.is_absolute() and str(root.resolve()) == str(root) and root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve()), "Bootstrap root is missing, linked or outside runner temp")
            candidate = read_json(root / "state.json")
            require(candidate["paths"]["case_root"] == str(root) and candidate["declared_runner"] == runner and candidate["declared_python"] == minor and candidate["interpreter"]["setup_python"] == base_python, "Stage received another case's bootstrap")
            require(candidate["case_id"] == f"{runner}-py{minor}" and candidate["mode"] == ("bundled-arm" if runner == "macos-15" else "single-job") and candidate["interpreter"]["setup_realpath"] == str(Path(base_python).resolve()), "Case/setup interpreter identity changed")
            require(candidate["run"]["id"] == int(os.environ["GITHUB_RUN_ID"]) and candidate["run"]["attempt"] == int(os.environ["GITHUB_RUN_ATTEMPT"]), "Stage received another run/attempt's state")
            validate_case_paths(candidate)
            # Do not write failure metadata into a foreign case that was rejected above.
            state = candidate
            state["_phase"] = phase
            check_phase(state, phase)
            validate_identity(state)
            execute_stage(state, phase)
        state["phases"].append(phase)
        save(state)
        if phase == "verify":
            finish_boundary(state)
        return 0
    except (CaseFailure, KeyError, OSError, TypeError, ValueError) as error:
        if state is not None:
            state["failed_phase"] = state.get("_phase", "bootstrap")
            state["failure"] = str(error)
            save(state)
        print(f"Source case blocked: {error}", file=sys.stderr)
        return error.exit_code if isinstance(error, CaseFailure) else 1


if __name__ == "__main__":
    sys.exit(main())
PY
