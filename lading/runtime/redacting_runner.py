r"""A command runner that hides registry credentials from what it relays.

:func:`redacting_runner` wraps the production subprocess adapter with a
:class:`~lading.utils.secret_scope.SecretScope`: the values the entry point
resolved, and the explicit handle through which the runner hides the tokens
each command brings (its environment's, and its own Cargo home's credentials
file). It is selected only for a digest-checked run (``--expect-digests``);
every other run uses the plain runner, whatever the environment holds.

The secrets are hidden from what lading *shows*: the mirrored console output,
the logged command line and environment, and spawn errors. The captured streams
it returns are exactly what the child wrote, because lading parses them (for
example ``cargo metadata`` JSON). A message built from captured output must be
redacted before it is shown, with the scope's :meth:`SecretScope.redact` or the
other helpers of :mod:`lading.utils.secret_scope`.

Examples
--------
>>> from lading.utils.secret_scope import SecretScope
>>> runner = redacting_runner(SecretScope(("s3cret",)))
>>> from lading.runtime.runner import CaptureControls
>>> runner(  # doctest: +SKIP
...     ["echo", "token s3cret"], controls=CaptureControls(echo_stdout=False)
... )
(0, 'token s3cret\\n', '')
"""

import collections.abc as cabc
import dataclasses as dc
import os
import typing as typ
from pathlib import Path

if os.name != "nt":
    import pwd

from lading.runtime.command_context import CommandContext
from lading.runtime.credentials import (
    read_credential_files,
    warn_about_credential_files,
)
from lading.runtime.runner import CaptureControls
from lading.runtime.subprocess_runner import run_logged
from lading.utils.redaction import registry_token_values

if typ.TYPE_CHECKING:
    from lading.runtime.runner import CommandRunner
    from lading.utils.secret_scope import SecretScope


_IS_WINDOWS = os.name == "nt"


def unix_account_cargo_home() -> Path | None:
    """Find the current Unix account's Cargo directory independently of HOME.

    Returns
    -------
    Path | None
        The native Cargo home when the user database supplies one.
    """
    if os.name == "nt":
        return None
    try:
        home = pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        return None
    return Path(home) / ".cargo" if home else None


def has_ambiguous_home(
    environment: cabc.Mapping[str, str], *, is_windows: bool
) -> bool:
    """Whether old and current Cargo disagree on an explicitly empty HOME."""
    if is_windows:
        return False
    return (
        "HOME" in environment
        and not environment["HOME"]
        and not environment.get("CARGO_HOME")
    )


@dc.dataclass(frozen=True, slots=True)
class CargoCredentialHomes:
    """Resolve where a checked command could read its Cargo credentials.

    Current Unix Cargo ignores an empty HOME. Older versions appended
    ``.cargo`` to it and opened that relative path in the command directory.
    Both directories are inspected only in that ambiguous case.
    """

    inherited: Path | None
    account: Path | None = None
    inherited_legacy: bool = False
    is_windows: bool = _IS_WINDOWS

    def for_command(
        self, cwd: Path | None, env: cabc.Mapping[str, str] | None
    ) -> tuple[Path, ...]:
        """Return the candidate credential homes for one command.

        Returns
        -------
        tuple[Path, ...]
            Resolved directories to inspect before the command starts.
        """
        default = self.inherited if env is None else self.account or self.inherited
        selected = invocation_cargo_home(default, cwd, env, is_windows=self.is_windows)
        legacy = (
            self.inherited_legacy
            if env is None
            else has_ambiguous_home(env, is_windows=self.is_windows)
        )
        return _credential_candidates(selected, cwd, legacy=legacy)


def _credential_candidates(
    selected: Path | None, cwd: Path | None, *, legacy: bool
) -> tuple[Path, ...]:
    """Include the old Cargo location when the selected home is ambiguous."""
    paths = () if selected is None else (selected,)
    if not legacy:
        return paths
    old = Path(".cargo") if cwd is None else cwd / ".cargo"
    return tuple(dict.fromkeys((*paths, old)))


def invocation_cargo_home(
    default: Path | None,
    cwd: Path | None,
    env: cabc.Mapping[str, str] | None,
    *,
    is_windows: bool = _IS_WINDOWS,
) -> Path | None:
    """Return the Cargo home one command runs with, as seen from lading.

    The command's own ``CARGO_HOME`` wins over ``default`` (the entry point's).
    Otherwise current Cargo appends ``.cargo`` to the non-empty Unix
    ``HOME`` or Windows ``USERPROFILE``. The caller supplies the fallback
    for an absent or empty setting. Join relative homes to
    the command's working directory.

    Parameters
    ----------
    default : Path | None
        The entry point's resolved Cargo home.
    cwd : Path | None
        Working directory of the command.
    env : Mapping[str, str] | None
        The command's explicit environment, if supplied.
    is_windows : bool
        Use the Windows profile lookup rule instead of the Unix rule.

    Returns
    -------
    Path | None
        The home to read credentials from, or ``None`` when there is none.

    Examples
    --------
    >>> invocation_cargo_home(Path("chome"), Path("/w/member"), None)
    PosixPath('/w/member/chome')
    >>> invocation_cargo_home(None, Path("/w"), {"CARGO_HOME": "/opt/cargo"})
    PosixPath('/opt/cargo')
    >>> invocation_cargo_home(
    ...     Path("/root/.cargo"), None, {"HOME": "/home/ci"}, is_windows=False
    ... )
    PosixPath('/home/ci/.cargo')
    """
    home = _environment_cargo_home(env or {}, is_windows=is_windows) or default
    if home is None or cwd is None:
        return home
    return cwd / home


def _environment_cargo_home(
    env: cabc.Mapping[str, str], *, is_windows: bool
) -> Path | None:
    """Return the Cargo home a command's own environment names, if any."""
    variables = (
        {key.upper(): value for key, value in env.items()} if is_windows else env
    )
    if configured := variables.get("CARGO_HOME"):
        return Path(configured)
    if is_windows:
        profile = variables.get("USERPROFILE")
        return Path(profile) / ".cargo" if profile else None
    home = variables.get("HOME")
    return Path(home) / ".cargo" if home else None


def redacting_runner(
    scope: SecretScope, *, cargo_home: CargoCredentialHomes | Path | None = None
) -> CommandRunner:
    """Return a runner whose relayed output and logs never show the scope's secrets.

    Parameters
    ----------
    scope : SecretScope
        The secrets to hide, usually the scope
        :func:`~lading.utils.secret_scope.use_secrets` opened
        around the command. Before each command starts, the registry tokens
        in its own ``env`` and in the credentials file of the Cargo home it
        runs with are added to it, so they are hidden from that command's
        output and, through the scope, from later messages.
    cargo_home : CargoCredentialHomes | Path | None
        The home resolver, or the entry point's inherited home alone.

    Returns
    -------
    CommandRunner
        A runner with the subprocess adapter's behaviour, except that the
        console mirror, logged command line and spawn errors hide the secrets.
        The captured streams it returns are unaltered, so a message built from
        them must be redacted with the active redaction helpers before it is
        shown.
    """
    homes = (
        cargo_home
        if isinstance(cargo_home, CargoCredentialHomes)
        else CargoCredentialHomes(cargo_home)
    )

    def run(
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Execute ``command`` through the subprocess adapter."""
        active_controls = controls or CaptureControls()
        scope.hide(registry_token_values(env or {}, is_windows=homes.is_windows))
        found = read_credential_files(homes.for_command(cwd, env))
        scope.hide(found.tokens)
        warn_about_credential_files(found.failures, secrets=scope.secrets)
        context = CommandContext(
            cwd=cwd,
            env=env,
            echo_stdout=active_controls.echo_stdout,
            echo_stderr=active_controls.echo_stderr,
            timeout=active_controls.timeout,
            max_capture_chars=active_controls.max_capture_chars,
            secrets=scope.secrets,
        )
        return run_logged(command, context)

    return run
