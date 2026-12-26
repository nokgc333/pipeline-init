# DCC loader acceptance check

## Purpose

FR-003 acceptance requires running the loader in each DCC's bundled Python.
This manual check exercises public APIs without importing any DCC module.
It creates a temporary game-ue project with Houdini, Unreal, and Blender enabled,
then checks load, format, parse, DCC settings, placement, exclusions, and both JSON schemas.
The additional `adapters` check plans all three adapters through the public registry and parses
their JSON in memory, then reads back each file and compares its content with the plan.
The smoke script's own `init_project` call writes these files inside its temporary project,
which is removed afterwards. No DCC modules are imported.
The temporary directory is removed even when a check fails.
Imports disable bytecode writes so the source checkout remains untouched.

NFR-003 is measured after one warm-up, using the fastest of five public load() calls.
The reported load_ms must be below 50; initialization and imports are outside that timing.
Automated tests cover this budget with bundled and custom ruleset_file projects.
A normal Python run alone does not establish FR-003 acceptance inside a DCC.

## Prerequisites

- A source checkout containing scripts/dcc_smoke.py, or a copy of that script plus a wheel.
- Python 3.11 or newer in the actual DCC interpreter; no third-party Python packages are needed.
- Target installations: Houdini 20.5, Unreal Engine 5.4+, and Blender 4.2+.
  Exact installed DCC and bundled Python versions are **to be confirmed by the user**.
- Run in a fresh DCC session. If pipeline_init is already imported, the script reports failure
  with its file path. Restart the DCC before retrying; changing sys.path cannot replace that import.
- Replace the example paths below with your own absolute paths.

## Select the source

PIPELINE_INIT_SRC accepts a checkout root (its src directory is prepended to sys.path)
or a .whl file (case-insensitive; prepended without installing or extracting it).
A selected path must exist, and a checkout must contain src/pipeline_init.
The script verifies that the imported module belongs to the selected checkout or wheel.
If omitted, the script uses the interpreter's existing import path.
Keep the script path pointing to the checkout or your separate script copy when testing a wheel.

On macOS, set the variable in Terminal before starting the DCC from that terminal:

```sh
export PIPELINE_INIT_SRC="/absolute/path/pipeline-init"
cd "$PIPELINE_INIT_SRC"
```

For a wheel, instead use:

```sh
export PIPELINE_INIT_SRC="/absolute/path/pipeline_init-1.0.0-py3-none-any.whl"
cd /absolute/path/pipeline-init
```

On Windows PowerShell, set the variable before starting the DCC from that shell:

```powershell
$env:PIPELINE_INIT_SRC = 'C:\work\pipeline-init'
Set-Location 'C:\work\pipeline-init'
```

For a wheel, set it to the full wheel filename instead:

```powershell
$env:PIPELINE_INIT_SRC = 'C:\wheels\pipeline_init-1.0.0-py3-none-any.whl'
```

For Windows Command Prompt, the equivalent assignment is:

```bat
set "PIPELINE_INIT_SRC=C:\work\pipeline-init"
```

An already running GUI may not inherit shell variables.
Set the variable directly in its Python console before executing the script if needed:

```python
import os

os.environ["PIPELINE_INIT_SRC"] = r"C:\work\pipeline-init"
```

On macOS, use an absolute POSIX path such as /Users/you/dev/pipeline-init instead.

## Houdini (22.0.508 checked; 20.5 not run)

1. Open Houdini's command-line environment for the installation under test.
   On Windows, use that installation's Command Line Tools shell and set the variable there.
   On macOS, use its Houdini Terminal environment and the export command above.
2. Change to the checkout root and run:

   ```sh
   hython scripts/dcc_smoke.py
   ```

3. Copy the JSON line from the terminal and record the actual Houdini build and Python version.

See SideFX's [command-line scripting documentation][houdini-cli].

## Blender 4.2+ (4.5.3 checked)

1. Use the intended Blender installation's executable, with the variable set in its parent shell.
   If blender is absent from PATH, substitute its absolute executable path.
2. From the checkout root, run:

   ```sh
   blender --background --python scripts/dcc_smoke.py
   ```

3. Copy the JSON line among Blender's own startup/shutdown messages.
   You can also run the script with the installation's bundled Python executable:

   ```sh
   /absolute/path/to/blender/4.2/python/bin/python3.11 scripts/dcc_smoke.py
   ```

The bundled Python lives under Blender's version directory. Example executable paths:

- Linux: `<blender>/4.2/python/bin/python3.11`
- macOS: `Blender.app/Contents/Resources/4.2/python/bin/python3.11`
- Windows: `<blender>\4.2\python\bin\python.exe`

Use the version directory and Python filename included in your installation.

See Blender's [command-line arguments][blender-cli].

## Unreal Engine 5.4+ (5.5.4 checked headlessly; 5.4 not run)

1. Open a project in the intended Editor installation.
   Enable **Edit > Plugins > Scripting > Python Editor Script Plugin**, then restart the Editor.
2. Open **Window > Developer Tools > Output Log** (the menu location may vary by Editor version).
   Select Python mode for its input and set PIPELINE_INIT_SRC as above if necessary.
3. Execute the script in an explicit namespace so SystemExit cannot close the host:

   ```python
   exec(open(r"C:\work\pipeline-init\scripts\dcc_smoke.py").read(), {"__name__": "dcc_smoke"})
   ```

   On macOS, replace the script path with /absolute/path/pipeline-init/scripts/dcc_smoke.py.
   Alternatively, in Output Log's Cmd mode use the py command:

   ```text
   py exec(open(r"C:\work\pipeline-init\scripts\dcc_smoke.py").read(), {"__name__":"dcc_smoke"})
   ```

4. Copy the JSON payload from Output Log, omitting any Editor log prefix.

For a headless alternative (the form that was run; adjust the flags to your installation), enable the Python Editor Script Plugin in a content-only scratch project
and run the Editor with `PIPELINE_INIT_SRC` set as above:

```sh
UnrealEditor <project>.uproject -nullrhi -unattended -nosplash -nosound -ExecutePythonScript=<script>
```

The script executes `scripts/dcc_smoke.py` with
`exec(open(...).read(), {"__name__": "dcc_smoke"})` inside the Editor.

Unreal Engine result (2026-12-26, macOS 26.3 arm64, Unreal Engine 5.5.4,
build `40574608+++UE5+Release-5.5`, embedded Python 3.11.8):
the headless Editor in a content-only scratch project with the Python Editor Script Plugin enabled
loaded the 1.0.1 wheel built from the release branch, not a PyPI download,
with `PIPELINE_INIT_SRC` pointing at the wheel.
The smoke script reported `ok: true`, `pipeline_init: 1.0.1`, `load_ms: 0.51`, and all 10 checks true.
Only 5.5.4 was tested on one machine, macOS only; the stated minimum 5.4 and a GUI session remain unverified.
The Editor aborted during its own shutdown (`SIGABRT` in Slate teardown) after the result file was written;
the reported stack frames are in Editor teardown code (Slate), and the cause was not investigated further.
Unreal Engine 5.1 (Python 3.9.7) remains unsupported.

See Epic's [Python scripting documentation][unreal-python].

## Adapter output check

**Partly done.** Step 1 (Houdini) was verified headlessly with `hython` 22.0.508 on 2026-12-20, see the result below.
Step 3 (Blender generated output) was checked in Blender 4.5.3 LTS background mode on 2026-12-22.
Step 2 (Unreal generated output and Editor directory check) was checked headlessly in 5.5.4 on 2026-12-26.
Houdini 20.5, a Houdini GUI session, Unreal 5.4, and an Unreal GUI session remain unverified;
real tools consuming the Unreal or Blender JSON remain unverified.
Standalone JSON validation does not establish DCC behavior. Use a fresh scratch directory
and the CLI environment containing the implementation under test:

```sh
pipeline-init init adapter-demo --name adapter-demo --ruleset game-ue --dcc houdini --dcc unreal --dcc blender
```

1. Houdini: set `HOUDINI_PACKAGE_DIR` to the absolute path of `adapter-demo/houdini/packages`
   in the real process environment used to launch a fresh Houdini session; `houdini.env` does not work.
   See the Steam edition limitations below. In its Python console run
   `print(hou.getenv("JOB"))` and `print(hou.getenv("PIPELINE_INIT_PROJECT"))`.
   Confirm both resolve to the generated project root. Move the whole project, update
   `HOUDINI_PACKAGE_DIR`, restart, and repeat to check relocation.
2. Unreal: **generated output and Editor directory check done headlessly in 5.5.4 (2026-12-26)**.
   Inspect `Config/pipeline-init-unreal.json` and the six generated `Content/` folders;
   with the generated directory as the project root, check each `/Game/` folder with
   `unreal.EditorAssetLibrary.does_directory_exist`.
   With `ue-import-validator` available, configure it to read this JSON and confirm content_root,
   content_folders, and prefixes match its input. This JSON alone is not an Editor configuration
   and `pipeline-init check` does not enforce its prefixes.
3. Blender: **generated output checked (2026-12-22)**. Inspect `blender/pipeline-init.json`,
   `blender/libraries/`, and `blender/textures/`; resolve both paths relative to the project root
   and confirm relative_paths is true. Confirm there is no generated startup script.
   A real tool or add-on reading these defaults remains **unverified**; none is shipped.
   This JSON alone does not configure Blender or change its preferences.

Houdini result (2026-12-20, Houdini Indie Steam Edition 22.0.508 `hython`, Python 3.13.17, checkout of `main` at 59d45f2):
with `HOUDINI_PACKAGE_DIR` set to the project's `houdini/packages`, `hou.getenv("JOB")` and
`hou.getenv("PIPELINE_INIT_PROJECT")` both returned the project root as a normalized absolute path.
After moving the project and updating `HOUDINI_PACKAGE_DIR` they returned the new root. Without
`HOUDINI_PACKAGE_DIR`, `JOB` was the current directory and `PIPELINE_INIT_PROJECT` was `None`.
This was a headless run, not a GUI session, and not Houdini 20.5.

Houdini GUI attempt (2026-12-22, macOS 26.3 arm64, Houdini 22.0.508 Steam Indie edition):
`HOUDINI_PACKAGE_DIR` must be in the real process environment. With it set in `houdini.env`,
`hython` saw the variable but did not load the package: `PIPELINE_INIT_PROJECT` stayed `None`
and `JOB` stayed the current directory. The Steam edition re-launches through Steam;
terminal exports before running its executable did not reach the GUI process (`JOB` was the
Houdini install folder, `PIPELINE_INIT_PROJECT` was `None`). The Steam launch option
`HOUDINI_PACKAGE_DIR=<path> %command%` failed with "OS Error 260", also without quotes.
GUI acceptance and Houdini 20.5 remain pending; only the headless result above stands for the package.

Blender result (2026-12-22, macOS 26.3 arm64, Blender 4.5.3 LTS, Python 3.11.11):
using the published 1.0.0 wheel downloaded from PyPI, `blender --background --python <script>`
ran `python -m pipeline_init init --name adapter-demo --ruleset game-ue --dcc houdini --dcc unreal --dcc blender <dir>`.
It exited 0 and wrote exactly `pipeline.toml`, `Config/pipeline-init-unreal.json`,
`blender/pipeline-init.json`, and `houdini/packages/pipeline_init.json`.
Blender JSON had `relative_paths: true` and folders `libraries=blender/libraries`,
`textures=blender/textures`; both resolved under the project root and existed as folders.
No `.py` file (startup script) was generated, and Blender's `use_relative_paths` preference
was unchanged. No real add-on or tool consuming the JSON was verified; none is shipped,
and the JSON alone does not configure Blender. This paragraph concerns the Blender run only.

Unreal adapter result (2026-12-26, the same headless Unreal Engine 5.5.4 Editor and release-branch 1.0.1 wheel):
`pipeline-init init adapter-demo --name adapter-demo --ruleset game-ue --dcc unreal`
was run with the Editor's embedded Python 3.11.8, using the module via the wheel.
It created `Config/pipeline-init-unreal.json` with keys `format`, `version`, `project`,
`content_root`, `content_folders`, and `asset_prefixes`, and six `Content/` folders:
`Blueprints`, `Characters`, `Environments`, `Materials`, `Props`, and `Textures`.
With the generated directory as the project root, the Editor reported
`unreal.EditorAssetLibrary.does_directory_exist` true for `/Game/Blueprints`, `/Game/Characters`,
`/Game/Environments`, `/Game/Materials`, `/Game/Props`, and `/Game/Textures`.
The JSON was not consumed by `ue-import-validator` or any real tool, so downstream consumption remains unverified.
The one-machine, macOS-only, headless, version, and Editor shutdown limits recorded above also apply.

Record the DCC build, Python version, command, date, observed values, and downstream tool
version where used. Return the observations for review; only the recorded observations here are claimed.

## Evidence to return

Copy the complete single JSON line, the exact DCC build, the source checkout or wheel version,
the command used, and the date into your acceptance report.
The payload contains ok, python, executable, platform, pipeline_init, module_file, source,
load_ms, checks, and error.
module_file is the resolved pipeline_init.__file__, or null if no module file is available.
source is the selected PIPELINE_INIT_SRC value, or null if the variable was omitted.
For a checkout, module_file must be inside its src/pipeline_init directory.
For a wheel, module_file must start with the resolved wheel path followed by a path separator.
A mismatch reports failure and names both paths.
Success requires ok true, every check true, load_ms below 50, and error null.
On failure, retain the full payload and error text for diagnosis.
Standalone Python exits with status 0 on success and 1 on failure.
Inside a DCC, use the JSON as the result because the host may handle process status differently.
The console invocation above only prints; it does not raise SystemExit.

The smoke script has passed headlessly in Blender 4.5.3, Houdini 22.0.508, and Unreal Engine 5.5.4.
Unreal smoke and generated adapter output were checked on 2026-12-26 as recorded above;
5.4, a GUI session, and downstream JSON consumption remain unverified.
Houdini 20.5 was not run, and a Houdini GUI session remains pending.
Blender generated output was checked as recorded above; downstream consumption remains unverified.

| DCC | Version | Python | ok | load_ms | Date |
| --- | --- | --- | --- | --- | --- |
| Houdini | 22.0.508 (Indie Steam Edition, `hython`, the 1.0.0 wheel built from the release branch; 20.5 not run) | 3.13.17 | true | 0.53 | 2026-12-22 |
| Unreal Engine | 5.5.4 (build `40574608+++UE5+Release-5.5`, headless Editor, the 1.0.1 wheel built from the release branch; 5.4 not run; 5.1 unsupported) | 3.11.8 | true | 0.51 | 2026-12-26 |
| Blender | 4.5.3 (`--background`, the 1.0.0 wheel built from the release branch) | 3.11.11 | true | 0.56 | 2026-12-22 |
| Blender | 4.5.3 LTS (`--background`, published 1.0.0 wheel downloaded from PyPI) | 3.11.11 | true | 0.55 | 2026-12-22 |

The published-wheel Blender smoke run used `PIPELINE_INIT_SRC=<wheel>` on macOS 26.3 arm64:
`ok` and every check were true, `error` was null, `load_ms` was 0.55 (< 50), and `module_file` was inside the wheel.

## Perforce check

Recorded by the maintainer on 2026-12-22, macOS 26.3 arm64, against
`P4D/MACOSX12ARM64/2026.2/3151160`: one throwaway local server at `127.0.0.1`, started for this
check only. Used the published 1.0.0 wheel's CLI and
`examples/perforce/submit_trigger.py` from `main` d674da8, with
`change-submit //depot/game/...` and `--depot-root //depot/game/`.
`p4 -G describe -s <pending changelist>` worked from the real `change-submit` trigger.

| Check | Observed result |
| --- | --- |
| Valid name | Submitted |
| Template mismatch (PI-N001) | Rejected; Perforce showed `'pipeline-init' validation failed: <output>` with checker output |
| Name containing a space (PI-C001) | Rejected |
| One valid and one invalid file | Whole change rejected |
| Only deletes a previously submitted invalid name | Allowed |
| File under `//depot/game2/` | Not checked: trigger path did not match |
| Nonexistent `--pipeline-init` command | Rejected with one `pipeline-init trigger:` line |
| Remove trigger line (NFR-001 recovery) | Invalid name could submit again |

Trigger-table correction: an argument value containing spaces could not be passed with the two
quoting forms tried. In an earlier run of the same setup, single quotes were retained while Perforce
split on spaces (the script saw `'/path/p4`, `-p`, and further words, then failed with unrecognized
arguments); that run is not in the recorded log. Backslash-escaped double quotes made the triggers form
fail with "Wrong number of words for field 'Triggers'" (recorded). Perforce's `%quote%` trigger variable
was not tried. Workaround: executable wrapper paths without spaces for `--p4` and `--pipeline-init`
(shebang, executable bit, absolute paths); the tested wrapper ran `p4 -p <port> -u <user> "$@"`.
A `uvx pipeline-init@1.0.0 "$@"` wrapper was not tested under a server, and a cold start beyond
`--timeout` blocks every submission. The script's POSIX `shlex` splitting is unchanged and unit-tested:
command strings are not exercised on a server. `%serverport%` expansion was not separately verified;
the wrapper hard-coded the port.

Authentication: the test server ran at security level 1, and the user logged in once with a ticket file.
The trigger's `p4` found it through `P4TICKETS` inherited from the `p4d` environment. Use a dedicated
service user whose ticket stays valid (for example a group with an unlimited Timeout); expiry behavior
and that advice were not tested. The trigger fails closed: when `p4` cannot authenticate, every
submission under the trigger path is blocked until the ticket is renewed or the trigger line is removed.

Not verified: production servers, LDAP/SSO or other authentication methods, other server versions,
Windows servers, case-insensitive servers, non-ASCII filenames, and very large changes.

[houdini-cli]: https://www.sidefx.com/docs/houdini/hom/commandline
[blender-cli]: https://docs.blender.org/manual/en/4.2/advanced/command_line/arguments.html
[unreal-python]: https://dev.epicgames.com/documentation/en-us/unreal-engine/scripting-the-unreal-editor-using-python
