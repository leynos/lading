"""Then steps that pin the live publish credential check."""

from pytest_bdd import parsers, then

from .cli_run_types import CliRunResult
from .test_publish_infrastructure import PreflightTestContext


@then(parsers.parse("the publish CLI exits with code {expected:d}"))
def then_publish_cli_exit_code(cli_run: CliRunResult, expected: int) -> None:
    """Assert the publish subprocess terminated with ``expected``.

    Parameters
    ----------
    cli_run : CliRunResult
        Captured result of the ``lading publish`` subprocess.
    expected : int
        Exit code the scenario requires.
    """
    assert cli_run["returncode"] == expected, (
        f"the publish CLI must exit with code {expected}, "
        f"but exited with {cli_run['returncode']}:\n{cli_run['stderr']}"
    )


@then(parsers.parse('the publish stderr contains "{expected}"'))
def then_publish_stderr_contains(cli_run: CliRunResult, expected: str) -> None:
    """Assert ``expected`` appears in the publish subprocess's stderr.

    Parameters
    ----------
    cli_run : CliRunResult
        Captured result of the ``lading publish`` subprocess.
    expected : str
        Text the scenario requires.
    """
    assert expected in cli_run["stderr"], (
        f"publish stderr must mention {expected!r}, but captured:\n{cli_run['stderr']}"
    )


@then(parsers.parse('the publish stderr does not contain "{unexpected}"'))
def then_publish_stderr_does_not_contain(
    cli_run: CliRunResult, unexpected: str
) -> None:
    """Assert ``unexpected`` is absent from the publish subprocess's stderr.

    Parameters
    ----------
    cli_run : CliRunResult
        Captured result of the ``lading publish`` subprocess.
    unexpected : str
        Text the scenario forbids.
    """
    assert unexpected not in cli_run["stderr"], (
        f"publish stderr must not contain {unexpected!r}, but captured:\n"
        f"{cli_run['stderr']}"
    )


@then("the cargo check pre-flight double was not called")
def then_cargo_check_not_called(preflight_test_context: PreflightTestContext) -> None:
    """Assert the pre-flight never started after the credential failure.

    Parameters
    ----------
    preflight_test_context : PreflightTestContext
        Context bundling the cmd-mox doubles and the invocation recorder.
    """
    invocations = preflight_test_context.recorder.by_label("cargo::check")
    assert invocations == [], (
        "the credential check must fail before cargo check is invoked"
    )
