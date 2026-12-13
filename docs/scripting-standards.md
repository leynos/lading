# Scripting standards

Project scripts must prioritize clarity, reproducibility, and testability.

Cyclopts is the default command‑line interface (CLI) framework for new and
updated scripts. This document supersedes prior guidance that recommended Typer
as a default.

## Rationale for adopting Cyclopts

- Environment‑first configuration without glue. Cyclopts reads environment
  variables with a defined prefix (for example, `INPUT_`) and maps them to
  parameters directly. Bash argument assembly and bespoke parsing can be
  removed.
- Typed lists and paths from env. Parameters annotated as `list[str]` or
  `list[pathlib.Path]` are populated from whitespace‑ or delimiter‑separated
  environment values. Custom split/trim helpers are unnecessary.
- Clear precedence model. CLI flags override environment variables, which
  override code defaults. Behaviour is predictable in both CI and local runs.
- Small API surface. The API is explicit and integrates cleanly with type
  hints, aiding readability and testing.
- Backwards‑compatible migration. Option aliases and per‑parameter
  environment variable names permit preservation of existing interfaces while
  removing shell glue.

## Language and runtime

- Target Python 3.14 for all new scripts. Older versions may only be used when
  integration constraints require them, and any exception must be documented
  inline.
- Each script starts with an `uv` script block so runtime and dependency
  expectations travel with the file. Prefer the shebang
  `#!/usr/bin/env -S uv run python` followed by the metadata block shown in the
  example below.
- External processes are invoked via
  [`cuprum`](https://github.com/leynos/cuprum/) to provide typed,
  allowlist-based command execution rather than ad‑hoc shell strings. Cuprum's
  catalogue system ensures only registered programs can be executed, preventing
  accidental shell access.
- File‑system interactions use `pathlib.Path`. Higher‑level operations (for
  example, copying or removing trees) go through the `shutil` standard library
  module.

### The lint and typecheck gateways

Python 3.14 is the single baseline for every Python tree in this repository: the
`lading` package, `tests`, `scripts`, and any module used by a GitHub Actions
workflow or action. `PYTHON_BASELINE` in the Makefile is the one place that
version is written, and Ruff's `target-version`, Pylint's `py-version`, the
interpreters behind `uv tool run`, and `ty --python-version` all read from it.
Say `>=3.14` in a script block for the same reason: a script that pins its own
older floor is a second source of truth that drifts.

The same gate covers scripts as it covers the package, so a new helper script
is expected to satisfy `make check-fmt`, `make lint`, and `make typecheck`
before it is committed:

- Ruff, Pylint (built-in checks) and a df12 Pylint pass run over every listed
  source. A script outside those roots is not linted, so add the tree to
  `PYTHON_SOURCE_ROOTS` rather than leaving it ungated.
- Interrogate runs over `DOCSTRING_TARGETS` in the Makefile (`lading`, `tests`,
  `scripts` and `docs`), not over `PYTHON_SOURCE_ROOTS`, so add a new tree to
  both lists. Its command line carries no nested-definition exemption.
- The df12 `C9102` rule requires an `assert` to carry a failure message that
  names the violated expectation. Write the message for a tired teammate
  reading the failure at 3am:
  `assert exit_code == 0, "the uploader must report success after gh exits zero"`,
  never `"failed"`.
- `C9112` requires `from __future__ import annotations` to be absent, because
  annotations are already lazy at the 3.14 baseline. There is no exemption: a
  pytest-bdd step module that annotates a parameter with a typing-only import
  imports that name at runtime instead, because collection resolves a step's
  annotations through the defining module's globals and a `TYPE_CHECKING`-only
  name would raise `NameError` before the step ever runs.

Suppressions are the last resort. A `TYPE_CHECKING`-only import that an
annotation genuinely needs at runtime is imported at runtime instead; a
re-export spelled as an assignment is spelled as a `from … import … as …`.
Narrow, reasoned configuration in `pyproject.toml` or the Makefile is
acceptable where a rule cannot model the boundary; a blanket `# noqa` or a
repository-wide allowance is not.

### Cyclopts CLI pattern (environment‑first)

Employ Cyclopts when a script requires parameters, particularly under CI with
`INPUT_*` variables.

```python
from __future__ import annotations

from pathlib import Path
from typing import Optional, Annotated

import cyclopts
from cyclopts import App, Parameter
from cuprum import ExecutionContext, Program, ProgramCatalogue, scoped, sh

# Map INPUT_<PARAM> → function parameter without additional glue
app = App(config=cyclopts.config.Env("INPUT_", command=False))


@app.default
def default(
    *,
    # Required parameters
    bin_name: Annotated[str, Parameter(required=True)],
    version: Annotated[str, Parameter(required=True)],
    # Optional scalars
    package_name: Optional[str] = None,
    target: Optional[str] = None,
    outdir: Optional[Path] = None,
    dry_run: bool = False,
    # Lists (whitespace/newline separated by default)
    formats: list[str] | None = None,
    man_paths: Annotated[
        list[Path] | None,
        Parameter(env_var="INPUT_MAN_PATHS"),
    ] = None,
    deb_depends: list[str] | None = None,
    rpm_depends: list[str] | None = None,
):
    name = package_name or bin_name

    project_root = Path(__file__).resolve().parents[1]
    build_dir = (outdir or (project_root / "dist")) / name

    if dry_run:
        print({
            "name": name,
            "version": version,
            "target": target,
            "formats": formats,
            "man_paths": [str(p) for p in (man_paths or [])],
            "deb_depends": deb_depends,
            "rpm_depends": rpm_depends,
            "build_dir": str(build_dir),
        })
        return

    build_dir.mkdir(parents=True, exist_ok=True)
    catalogue = ProgramCatalogue.from_programs("tofu", name="deploy")
    tofu = Program("tofu")
    # ``cwd`` is an execution parameter, not a command flag: it selects the
    # directory the process runs in. It must therefore name a directory that
    # already holds the tool's own inputs -- ``build_dir`` above is this
    # script's *output* directory, so planning there would find no
    # configuration. Point it at the OpenTofu root module instead.
    tofu_root = project_root / "infra"
    with scoped(catalogue=catalogue):
        sh.make(tofu, catalogue=catalogue)("plan").run_sync(
            context=ExecutionContext(cwd=tofu_root),
        )


def main():
    """CLI Entrypoint"""
    app()
```

Guidance:

- Parameter names should be descriptive and stable. Where a legacy flag name
  must remain available, add an alias:

  ```python
  package_name: Annotated[Optional[str], Parameter(aliases=["--name"])] = None
  ```

- Where a specific delimiter is required for an environment list (for example,
  comma‑separated `formats`), specify it per parameter:

  ```python
  formats: Annotated[list[str] | None, Parameter(env_var_split=",")] = None
  ```

- Per‑parameter environment names can be pinned for backwards compatibility:

  ```python
  config_out: Annotated[
      Optional[Path],
      Parameter(env_var="INPUT_CONFIG_PATH"),
  ] = None
  ```

### Result values, streams, and exit codes

Cyclopts 4 changed what `app()` does with a command's return value. Its default
`result_action` is `print_non_int_sys_exit`: a non-`int` result is rendered
through Rich and printed, and the app then calls `sys.exit`. A returned `int`
becomes the exit status. That default suits a script whose only caller is the
shell, but it takes the process boundary away from the script.

Choose one of two patterns deliberately.

**Shell-only script.** Return `None` and print what you need yourself. The
default action leaves `None` alone, so the script keeps control of its own
formatting and the exit status stays `0` unless an exception escapes.

**Script with an outer boundary.** When the script is imported by tests, called
in-process, or must emit machine-readable output, set
`result_action="return_value"` and own printing and exit codes in an outer
`main()`:

```python
app = App(
    config=cyclopts.config.Env("INPUT_", command=False),
    result_action="return_value",
)


def main() -> int:
    result = app()
    if result is None:
        return 0
    if isinstance(result, bool):
        # bool subclasses int, so test it first. Cyclopts maps a bool result
        # to success when true and failure when false; match that.
        return 0 if result else 1
    if isinstance(result, int):
        return result
    print(result)  # once, unwrapped, on stdout
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

Check `bool` before `int`: Python makes `bool` a subclass of `int`, so a `True`
result would otherwise exit with status `1` and a `False` result with status
`0`, reversing the meaning. Cyclopts's own `print_non_int_sys_exit` performs
the same check first, exiting `0` for `True` and `1` for `False`.

The second pattern is what `lading` itself uses; see
[ADR-011](adrs/adr-0011-cyclopts-4-cli-result-and-diagnostic-boundary.md) for
the full contract and its exit-code table.

Whichever pattern applies, the stream split is the same:

- **stdout** carries help, usage, and command output.
- **stderr** carries diagnostics: unknown commands, invalid values, and missing
  required options. Cyclopts writes these to its `error_console`, which
  defaults to stderr.

Do not merge the streams in tests. Assert a diagnostic on stderr and assert
that it is absent from stdout, so a regression that duplicated it fails. Rich
adds ANSI colour and a box-drawn panel whose width follows the terminal, so
normalize captured diagnostics before matching text rather than asserting on
the raw bytes.

## cuprum: typed command execution

Cuprum provides allowlist-based command execution with built-in observability.
Programs must be registered in a catalogue before they can be executed,
preventing accidental shell access.

These examples are written against `cuprum==0.2.0b3`, which is what the
repository pins and what both `scripts/release_gh.py` and lading's production
command runner use. Every form below was measured against that installed
version; the earlier `Catalogue` class and the `sh.scoped(CATALOGUE)`
positional form do not exist in it. The
[vendored users' guide](cuprum-users-guide.md) documents the whole published
surface, and the [vendored migration guide](cuprum-v0-2-0-migration-guide.md)
lists what changed from 0.1.x and from each beta.

For application code, the production adapter in
`lading/runtime/subprocess_runner.py` is the worked example: it composes
`normalize_environment` and `c_locale_env` into an `ExecutionContext` with
`EnvMode.REPLACE`, echoes through a text facade, and selects `BoundedDelivery`
so a stalled console cannot hold the run past its deadline.

### Shared vs local catalogues

For application code within `lading/`, use the shared catalogue defined in
`lading/utils/commands.py`. This centralizes the list of allowed programs and
ensures consistent access control across the codebase:

```python
from cuprum import scoped
from lading.utils.commands import LADING_CATALOGUE

with scoped(catalogue=LADING_CATALOGUE):
    # All lading code uses the shared catalogue
    ...
```

For standalone scripts and tests, define a local catalogue scoped to that
file's requirements. This keeps scripts self-contained and avoids coupling to
the main application. Build it with `Program` objects, an explicit project name
and, where one exists, a documentation pointer:

```python
# In a standalone script or test file
from cuprum import Program, ProgramCatalogue

GH = Program("gh")
RELEASE_CATALOGUE = ProgramCatalogue.from_programs(
    GH,
    name="lading-release",
    documentation_locations=("docs/developers-guide.md#publishing-a-release",),
)
```

Prefer `ProgramCatalogue.from_programs` with `Program` objects, `name=` and
`documentation_locations=` over bare string program names with a derived
project name: the objects are checkable at the call site, and the explicit
metadata survives the factory call. `noise_rules` defaults to `()` and is
omitted unless a logger must drop matching output lines.

### Catalogue and allowlisting

```python
from cuprum import Program, ProgramCatalogue, scoped, sh

# Define allowed programs for this script
GIT = Program("git")
CATALOGUE = ProgramCatalogue.from_programs(GIT, name="script")

# Commands can only be constructed within a scoped catalogue, and the
# catalogue must be named -- the first positional parameter of scoped() is a
# ScopeConfig, not a catalogue.
with scoped(catalogue=CATALOGUE):
    git = sh.make(GIT, catalogue=CATALOGUE)
    result = git("--no-pager", "log", "-1", "--pretty=%H").run_sync()
    last_commit = result.stdout.strip()
```

`scoped()` accepts exactly one of a `ScopeConfig` positionally or a catalogue
by keyword. Passing a catalogue positionally does not raise a clear error; it
fails later inside the scope with an attribute error. Always name the catalogue.

### Capturing output and handling failures

```python
from cuprum import Program, ProgramCatalogue, RunOutputOptions, scoped, sh

CATALOGUE = ProgramCatalogue.from_programs("git", "grep", name="script")
GIT, GREP = Program("git"), Program("grep")

with scoped(catalogue=CATALOGUE):
    git = sh.make(GIT, catalogue=CATALOGUE)

    # run_sync() returns CommandResult with exit_code, stdout, stderr
    result = git("status").run_sync(output=RunOutputOptions(capture=True))
    if result.exit_code != 0:
        # handle gracefully; result.stderr is available for logging
        ...

    # Pipelines via the | operator. Every stage must be in the catalogue.
    log_cmd = git("--no-pager", "log", "--oneline")
    grep_cmd = sh.make(GREP, catalogue=CATALOGUE)("fix")
    shortlog = (log_cmd | grep_cmd).run_sync().stdout
```

Capture is on by default; state `RunOutputOptions(capture=True)` only where the
call's whole point is to keep the diagnostic, as `release_gh` does. The flat
`run_sync(capture=...)` keyword was removed and raises `TypeError`.

### Working directory and environment management

`cwd` and `env` are **not** builder arguments. Keyword arguments passed to the
builder become command-line flags, so `git("tag", cwd=repo_dir)` builds
`git tag --cwd=<path>` and runs in the ambient directory. Both settings belong
on an `ExecutionContext`, passed as `context=` to `run_sync()`:

```python
from pathlib import Path
from cuprum import ExecutionContext, Program, ProgramCatalogue, scoped, sh

CATALOGUE = ProgramCatalogue.from_programs("git", name="script")
GIT = Program("git")
repo_dir = Path(__file__).resolve().parents[1]

with scoped(catalogue=CATALOGUE):
    git = sh.make(GIT, catalogue=CATALOGUE)

    # Working directory via the execution context
    result = git("tag", "--list").run_sync(context=ExecutionContext(cwd=repo_dir))
    tags = result.stdout

    # Environment overrides take the same route
    result = git("config", "user.name", "CI").run_sync(
        context=ExecutionContext(
            env={"GIT_AUTHOR_NAME": "CI", "GIT_AUTHOR_EMAIL": "ci@example.org"},
        ),
    )
```

When only a working directory is needed, `ScopeConfig(cwd=...)` is not the
route either -- the scope's environment overlay is
`ScopeConfig(env_overlay=...)` and it overlays rather than replaces. Use
`ExecutionContext` per call.

### Keyword arguments as flags

Cuprum transforms keyword arguments into `--flag=value` format automatically,
with underscores converted to hyphens. This is the default for every keyword,
so reserve it for real flags:

```python
from cuprum import Program, ProgramCatalogue, scoped, sh

CATALOGUE = ProgramCatalogue.from_programs("cargo", name="script")
CARGO = Program("cargo")

with scoped(catalogue=CATALOGUE):
    cargo = sh.make(CARGO, catalogue=CATALOGUE)
    # Correct: a boolean flag goes in as a bare positional.
    result = cargo("build", "--release", target="x86_64-unknown-linux-gnu").run_sync()

    # Counter-example, not runnable: the keyword form builds `--release=True`,
    # which cargo rejects.
    # cargo("build", release=True, target="x86_64-unknown-linux-gnu").run_sync()
```

Pass a boolean flag as a bare positional (`cargo("build", "--release")`) when
the tool expects `--release` rather than `--release=True`.

### Observability hooks

An observe hook is a plain callable that receives one `ExecEvent` carrying a
`phase`; `sh.observe()` registers it for the enclosing scope:

```python
import logging
from cuprum import ExecEvent, Program, ProgramCatalogue, scoped, sh

LOGGER = logging.getLogger(__name__)
CATALOGUE = ProgramCatalogue.from_programs("cargo", name="script")
CARGO = Program("cargo")


def log_exec(event: ExecEvent) -> None:
    if event.phase == "exit":
        LOGGER.info("Completed with exit code %s", event.exit_code)
    else:
        LOGGER.debug("%s: %s", event.phase, event.argv)


with scoped(catalogue=CATALOGUE):
    with sh.observe(log_exec):
        sh.make(CARGO, catalogue=CATALOGUE)("check").run_sync()
```

`ExecEvent.phase` is the `ExecPhase` literal: `plan`, `start`, `stdout`,
`stderr`, `stdin`, `stdin_error`, `exit`, `timeout`, `teardown_error`,
`capture_eof_grace_expired`, and `pipeline_fail_fast`. A hook that matches
exhaustively on the phase should catch its own exceptions, so that a later
phase value cannot fail the run it was meant to observe.

### Async execution

For I/O-bound workflows, Cuprum supports async execution:

```python
import asyncio
from cuprum import ExecutionContext, Program, ProgramCatalogue, scoped, sh

CATALOGUE = ProgramCatalogue.from_programs("cargo", name="script")
CARGO = Program("cargo")


async def run_checks():
    with scoped(catalogue=CATALOGUE):
        cargo = sh.make(CARGO, catalogue=CATALOGUE)
        # Async execution with run()
        result = await cargo("check", "--all-targets").run()
        return result.exit_code == 0


asyncio.run(run_checks())
```

## pathlib: robust path manipulation

### Project roots, joins, and ensuring directories

```python
from __future__ import annotations
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DIST = PROJECT_ROOT / "dist"
(DIST / "artefacts").mkdir(parents=True, exist_ok=True)

# Portable joins and normalization
cfg = PROJECT_ROOT.joinpath("config", "release.toml").resolve()
```

### Reading / writing files and atomic updates

```python
from pathlib import Path
import tempfile

f = Path("./dist/version.txt")

# Text I/O
f.write_text("1.2.3\n", encoding="utf-8")
version = f.read_text(encoding="utf-8").strip()

# Atomic write pattern (tmp → replace)
with tempfile.NamedTemporaryFile(
    "w",
    delete=False,
    dir=f.parent,
    encoding="utf-8",
) as tmp:
    tmp.write("new-contents\n")
    tmp_path = Path(tmp.name)

tmp_path.replace(f)  # atomic on POSIX
```

### Globbing, filtering, and safe deletion

```python
from pathlib import Path

# Recursive glob
md_files = sorted(Path("docs").glob("**/*.md"))

# Filter by suffix / size
small_md = [p for p in md_files if p.stat().st_size < 4096 and p.suffix == ".md"]

# Safe deletion (ignore missing)
try:
    (Path("build") / "temp.bin").unlink()
except FileNotFoundError:
    pass
```

## Cyclopts + cuprum + pathlib together (reference script)

```python
#!/usr/bin/env -S uv run python
# /// script
# requires-python = ">=3.14"
# dependencies = ["cyclopts>=4.25.3", "cuprum", "cmd-mox"]
# ///

from __future__ import annotations
from pathlib import Path
from typing import Optional, Annotated

import cyclopts
from cyclopts import App, Parameter
from cuprum import ExecutionContext, Program, ProgramCatalogue, scoped, sh

CATALOGUE = ProgramCatalogue.from_programs("git", name="reference")
GIT = Program("git")

app = App(config=cyclopts.config.Env("INPUT_", command=False))


@app.default
def main(
    *,
    bin_name: Annotated[str, Parameter(required=True)],
    version: Annotated[str, Parameter(required=True)],
    formats: list[str] | None = None,
    outdir: Optional[Path] = None,
    dry_run: bool = False,
):
    project_root = Path(__file__).resolve().parents[1]
    dist = (outdir or (project_root / "dist")) / bin_name
    dist.mkdir(parents=True, exist_ok=True)

    if not dry_run:
        with scoped(catalogue=CATALOGUE):
            git = sh.make(GIT, catalogue=CATALOGUE)
            git("tag", f"v{version}").run_sync(
                context=ExecutionContext(cwd=project_root),
            )

    print({
        "bin_name": bin_name,
        "version": version,
        "formats": formats or [],
        "dist": str(dist),
    })


if __name__ == "__main__":
    app()
```

## Testing expectations

- Automated coverage via `pytest` is required for every script. Fixtures from
  `pytest-mock` support Python‑level mocking; `cmd-mox` simulates external
  executables without touching the host system.
- Behavioural flows that map cleanly to scenarios should adopt Behaviour‑Driven
  Development (BDD) via `pytest-bdd` so that intent is captured in
  human‑readable Given/When/Then narratives.
- Tests reside in `scripts/tests/`, mirroring script names. For example,
  `scripts/bootstrap_doks.py` pairs with `scripts/tests/test_bootstrap_doks.py`.
- Where scripts rely on environment variables, both happy paths and failure
  modes must be asserted; tests should demonstrate graceful error handling
  rather than opaque stack traces.

### Mocking Python dependencies (pytest-mock) and environment (monkeypatch)

```python
import os
from pathlib import Path
from cyclopts.testing import invoke
from scripts.package import app


def test_reads_env_and_defaults(monkeypatch, tmp_path):
    # Arrange env for Cyclopts
    monkeypatch.setenv("INPUT_BIN_NAME", "demo")
    monkeypatch.setenv("INPUT_VERSION", "1.2.3")
    monkeypatch.setenv("INPUT_FORMATS", "deb rpm")  # whitespace or newlines

    # Exercise
    result = invoke(app, [])

    # Assert
    assert result.exit_code == 0
    assert '"version": "1.2.3"' in result.stdout


def test_patch_python_dependency(mocker):
    # Example: patch a helper function used by the script
    from scripts import helpers

    mocker.patch_object(helpers, "compute_checksum", return_value="deadbeef")
    assert helpers.compute_checksum(b"abc") == "deadbeef"
```

### Mocking external executables with cmd-mox (record → replay → verify)

Enable the plugin in `conftest.py`:

```python
pytest_plugins = ("cmd_mox.pytest_plugin",)
```

```python
from cuprum import Program, ProgramCatalogue, scoped, sh

CATALOGUE = ProgramCatalogue.from_programs("git", name="script")
GIT = Program("git")


def test_git_tag_happy_path(cmd_mox, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    # Mock external command behaviour
    cmd_mox.mock("git").with_args("tag", "v1.2.3").returns(exit_code=0)

    # Run the code under test while shims are active
    cmd_mox.replay()
    with scoped(catalogue=CATALOGUE):
        sh.make(GIT, catalogue=CATALOGUE)("tag", "v1.2.3").run_sync()
    cmd_mox.verify()


def test_git_tag_failure_surface_error(cmd_mox, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    cmd_mox.mock("git").with_args("tag", "v1.2.3").returns(exit_code=1, stderr="denied")

    cmd_mox.replay()
    with scoped(catalogue=CATALOGUE):
        result = sh.make(GIT, catalogue=CATALOGUE)("tag", "v1.2.3").run_sync()
        assert result.exit_code == 1
        assert "denied" in result.stderr
    cmd_mox.verify()
```

### Spies and passthrough capture (turn real calls into fixtures)

```python
from cuprum import Program, ProgramCatalogue, scoped, sh

CATALOGUE = ProgramCatalogue.from_programs("echo", name="script")
ECHO = Program("echo")


def test_spy_and_record(cmd_mox, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)

    # Spy records actual usage; passthrough runs the real command
    spy = cmd_mox.spy("echo").passthrough()

    cmd_mox.replay()
    with scoped(catalogue=CATALOGUE):
        sh.make(ECHO, catalogue=CATALOGUE)("hello world").run_sync()
    cmd_mox.verify()

    # Inspect what happened
    spy.assert_called()
    assert spy.call_count == 1
    args = spy.invocations[0].argv[1:]
    assert args == ["hello world"]
```

## Operational guidelines

- Scripts must be idempotent. Re‑running should converge state without
  destructive side effects. Guard conditions (for example, checking the secrets
  manager for existing secrets) should precede writes or rotations.
- Pure functions that accept configuration objects are preferred over global
  state so that tests can exercise logic deterministically.
- Exit codes should follow UNIX conventions: `0` for success, non‑zero for
  actionable failures. Human‑friendly error messages should highlight
  remediation steps.
- Dependencies must remain minimal. Any new package should be added to the `uv`
  block and the rationale documented within the script or companion tests.

## Migration guidance (Typer → Cyclopts)

1. Dependencies: replace Typer with Cyclopts in the script's `uv` block.
2. Entry point: replace `app = typer.Typer(...)` with `app = App(...)` and
   configure `Env("INPUT_", command=False)` where environment variables are
   authoritative in CI.
3. Parameters: replace `typer.Option(...)` with annotations and
   `Parameter(...)`. Mark required options with `required=True`. Map any
   non‑matching environment names via `env_var=...`.
4. Lists: remove custom split/trim code. Use list‑typed parameters; add
   `env_var_split=","` where a non‑whitespace delimiter is required.
5. Compatibility: retain legacy flag names using `aliases=["--old-name"]`.
6. Bash glue: delete argument arrays and conditional appends in GitHub
   Actions. Export `INPUT_*` environment variables and call `uv run` on the
   script.
7. Result handling: decide whether the script is shell-only or owns an outer
   boundary, as described in
   [Result values, streams, and exit codes](#result-values-streams-and-exit-codes).
   Typer's `typer.Exit` becomes a returned `int` or a raised `SystemExit`; do
   not rely on Cyclopts's default Rich rendering for output a caller parses.

## Migration guidance (plumbum → cuprum)

**Important semantic change:** Plumbum raises `ProcessExecutionError` on
non-zero exit codes by default, whereas Cuprum's `run_sync()` always returns a
`CommandResult` without raising. Code that relied on exception handling for
failure detection must be rewritten to check `result.exit_code` explicitly.
This shift improves predictability but requires careful attention when porting
existing error handling logic.

1. Dependencies: replace `plumbum` with `cuprum` in `pyproject.toml` or the
   script's `uv` block.
2. Define a catalogue: create a `ProgramCatalogue` from `Program` constants
   listing all executables the script requires.
3. Scope execution: wrap command construction in
   `with scoped(catalogue=CATALOGUE):`, naming the catalogue.
4. Command construction: replace `local["git"]["args"]` with
   `sh.make(GIT, catalogue=CATALOGUE)("args")`.
5. Execution: replace `command()` with `command.run_sync()` and access
   `result.stdout`, `result.stderr`, `result.exit_code`. Working directory and
   environment go on an `ExecutionContext` passed as `context=`, not as builder
   keywords.
6. Non‑raising execution: replace `.run(retcode=None)` patterns with
   `run_sync()` and check `result.exit_code` explicitly. Note that this is now
   the default behaviour, not a special case.
7. Working directory: replace the `with local.cwd(path):` context manager with
   `run_sync(context=ExecutionContext(cwd=path))`.
8. Environment: replace `with local.env(VAR=value):` with
   `run_sync(context=ExecutionContext(env={"VAR": value}))`.
9. Pipelines: the `|` operator works identically; ensure both commands are
   constructed via `sh.make()`.
10. Error handling: replace `CommandNotFound` with cuprum's
    `UnknownProgramError`; replace `ProcessExecutionError` with exit code
    checks on `CommandResult`.

## CI wiring: GitHub Actions (Cyclopts‑first)

```yaml
- name: Build
  shell: bash
  working-directory: ${{ inputs.project-dir }}
  env:
    INPUT_BIN_NAME: ${{ inputs.bin-name }}
    INPUT_VERSION: ${{ inputs.version }}
    INPUT_FORMATS: ${{ inputs.formats }}               # multiline or space‑sep
    INPUT_OUTDIR: ${{ inputs.outdir }}
  run: |
    set -euo pipefail
    uv run "${GITHUB_ACTION_PATH}/scripts/package.py"
```

## Notes and gotchas

- Newline‑separated lists are preferred for CI inputs to avoid shell quoting
  issues across platforms.
- Cuprum's `run_sync()` always returns a `CommandResult`; check `exit_code`
  explicitly rather than relying on exceptions for non‑zero exits.
- Production code should present friendly error messages; tests may assert raw
  behaviours (non‑zero exits, stderr contents) via `cmd-mox`.
- On Windows, newline‑separated lists are recommended for `list[Path]` to
  sidestep `;`/`:` semantics.
- Cuprum's catalogue must include all programs used by the script; attempting
  to construct a command for an unregistered program raises
  `UnknownProgramError`.

This document should be referenced when introducing or updating automation
scripts to maintain a consistent developer experience across the repository.
