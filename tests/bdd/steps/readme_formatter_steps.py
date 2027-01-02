"""BDD steps for the formatter hook run on adopted READMEs.

The stand-in formatter is a real script run through the CLI's command runner,
so the scenario needs no Markdown tool and no network.
"""

import sys
import typing as typ
from pathlib import Path

from cmd_mox import CmdMox
from pytest_bdd import given, parsers, then, when
from tomlkit import dumps, parse, table

from .cli_run_types import CliRunResult

_STAND_IN_FORMATTER: typ.Final[str] = """\
import sys
import textwrap
from pathlib import Path

width, target = int(sys.argv[1]), Path(sys.argv[2])
lines = target.read_text(encoding="utf-8").splitlines()
wrapped = [
    textwrap.fill(line, width, break_long_words=False, break_on_hyphens=False)
    for line in lines
]
target.write_text("\\n".join(wrapped) + "\\n", encoding="utf-8")
"""


@given(
    parsers.parse("a stand-in formatter wraps adopted READMEs at {width:d} columns"),
)
def given_stand_in_formatter(
    cmd_mox: CmdMox, workspace_directory: Path, tmp_path: Path, width: int
) -> None:
    """Configure a wrapping script as ``bump.readme.format_command``."""
    script = tmp_path / "stand_in_formatter.py"
    script.write_text(_STAND_IN_FORMATTER, encoding="utf-8")
    cmd_mox.spy(sys.executable).passthrough()
    config_path = workspace_directory / "lading.toml"
    document = parse(config_path.read_text(encoding="utf-8"))
    readme = table()
    readme.add("format_command", [sys.executable, str(script), str(width)])
    document.setdefault("bump", table()).add("readme", readme)
    config_path.write_text(dumps(document), encoding="utf-8")


@given(
    parsers.parse(
        "the workspace README has a line that rewriting pushes past {width:d} columns"
    ),
)
def given_readme_line_at_the_limit(workspace_directory: Path, width: int) -> None:
    """Write a link line that fits exactly until ``../`` is prefixed."""
    link = "[guide](docs/guide.md)"
    padding = ("word " * width)[: width - len(link) - 1].rstrip()
    line = f"{padding} {link}".rjust(width, "x")
    (workspace_directory / "README.md").write_text(
        f"# Workspace README\n\n{line}\n", encoding="utf-8"
    )


@when(
    parsers.parse("I invoke lading bump {version} a second time"),
    target_fixture="second_bump",
)
def when_bump_again(
    version: str, workspace_directory: Path, repo_root: Path
) -> tuple[bytes, CliRunResult]:
    """Record the adopted README, then bump the same workspace again."""
    from .test_common_steps import _run_cli

    adopted = (workspace_directory / "crates" / "alpha" / "README.md").read_bytes()
    return adopted, _run_cli(
        repo_root, workspace_directory, "bump", version, "--trust-readme-formatter"
    )


@then(parsers.parse('the crate "{crate}" README stays within {width:d} columns'))
def then_readme_within_width(workspace_directory: Path, crate: str, width: int) -> None:
    """Assert the adopted README holds the formatter's output."""
    text = (workspace_directory / "crates" / crate / "README.md").read_text(
        encoding="utf-8"
    )
    assert "../../docs/guide.md" in text, "the link must have been rewritten"
    assert max(map(len, text.splitlines())) <= width, (
        f"the adopted README must be wrapped at {width} columns:\n{text}"
    )


@then(parsers.parse('the crate "{crate}" README has not been adopted'))
def then_readme_not_adopted(workspace_directory: Path, crate: str) -> None:
    """Assert a refused bump did not write the workspace README to the crate."""
    readme = workspace_directory / "crates" / crate / "README.md"
    text = readme.read_text(encoding="utf-8") if readme.exists() else ""
    assert "docs/guide.md" not in text, f"the README was rewritten:\n{text}"


@then("the second bump leaves the adopted README untouched")
def then_second_bump_is_a_no_op(
    workspace_directory: Path, second_bump: tuple[bytes, CliRunResult]
) -> None:
    """Assert the re-bump neither rewrote nor reported the adopted README."""
    adopted, run = second_bump
    assert run["returncode"] == 0, f"the second bump failed:\n{run['stderr']}"
    assert "(readme)" not in run["stdout"], "a formatted copy is already current"
    readme = workspace_directory / "crates" / "alpha" / "README.md"
    assert readme.read_bytes() == adopted, "the adopted README must not change"
