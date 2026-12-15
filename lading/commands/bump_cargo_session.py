"""Carry one isolated Cargo process environment through a bump run.

A bump runs ``cargo metadata`` and ``cargo update``. Both inherit whatever
``CARGO_HOME``, wrapper variables, and registry tokens the operator's shell
exports, so an ambient setting can redirect Cargo's cache, install a
``credential-process``, or point a source at an attacker's registry. This
module owns a single replacement environment for the whole run: a private
``CARGO_HOME`` outside the checkout, a private temporary directory, a ``PATH``
filtered of checkout entries, and none of the inherited Cargo, Rust wrapper,
registry, or Git configuration variables except the restrictive
``CARGO_NET_OFFLINE`` switch.

The session wraps the runner rather than replacing it. Every Cargo invocation
it sees receives the replacement mapping and is preceded by a freshness recheck
of the trust decision, so a configuration file that changes between discovery
and regeneration is caught before the next launch. It never mutates
:data:`os.environ` and never bypasses the caller's own runner or its catalogue.

Examples
--------
>>> from pathlib import Path
>>> environment = build_cargo_environment(
...     workspace_root=Path("/workspace"),
...     cargo_home=Path("/tmp/bump-home"),
...     temporary_dir=Path("/tmp/bump-tmp"),
...     base={"PATH": "/usr/bin", "HOME": "/home/op", "CARGO_TOKEN": "secret"},
... )
>>> environment["CARGO_HOME"]
'/tmp/bump-home'
>>> "CARGO_TOKEN" in environment
False
"""

import collections.abc as cabc
import contextlib
import dataclasses as dc
import logging
import os
import tempfile
from pathlib import Path

from lading.commands.bump_cargo_trust import CargoTrustSnapshot, require_fresh_trust
from lading.runtime import CaptureControls, CommandRunner, subprocess_runner
from lading.utils.confinement import BumpPreflightError

__all__ = [
    "CargoSession",
    "build_cargo_environment",
    "filter_path",
    "open_session",
]

_LOGGER = logging.getLogger(__name__)

#: Ambient variables that must never reach a confined Cargo child: toolchain and
#: wrapper selectors, cache and credential locations, dynamic loader overrides,
#: and Git configuration. ``CARGO_HOME`` is set explicitly afterwards.
_DROPPED_PREFIXES: tuple[str, ...] = (
    "CARGO_",
    "RUST",
    "RUSTUP_",
    "SCCACHE_",
    "GIT_",
    "LD_PRELOAD",
    "LD_LIBRARY_PATH",
    "DYLD_",
)
#: Ambient variables preserved even though they match a dropped prefix, because
#: the child needs them to locate a toolchain or reach the network. They carry no
#: credential or process-execution setting: `CARGO_NET_OFFLINE` only forbids
#: network access; `RUSTUP_HOME` locates the installed toolchain; the proxy and
#: CA variables let a legitimate network fetch trust its TLS peers. Anything that
#: could select a wrapper or inject a command stays dropped.
_KEPT_EXCEPTIONS: tuple[str, ...] = (
    "CARGO_NET_OFFLINE",
    "RUSTUP_HOME",
    "RUSTUP_TOOLCHAIN",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "CURL_CA_BUNDLE",
)
#: Variables a child needs to launch at all, plus locale, which the runtime
#: adapter would otherwise inherit from a possibly hostile parent.
_KEPT_EXACT: tuple[str, ...] = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "TMPDIR",
    "TMP",
    "TEMP",
    "SystemRoot",
    "SYSTEMROOT",
    "COMSPEC",
    "PATHEXT",
    "WINDIR",
    "LOCALAPPDATA",
    "APPDATA",
    "USERPROFILE",
    "LANG",
    "LANGUAGE",
    "LC_ALL",
)


@dc.dataclass(frozen=True, slots=True)
class CargoSession:
    """The isolated Cargo environment for one bump run.

    Attributes
    ----------
    workspace_root : Path
        Canonical workspace root, used to filter the ``PATH`` and as Cargo's
        working directory.
    cargo_home : Path
        Private Cargo home for the run, outside the checkout.
    temporary_dir : Path
        Private temporary directory for the run, outside the checkout.
    environ : cabc.Mapping[str, str]
        The exact environment every Cargo invocation receives.
    trust : CargoTrustSnapshot
        The trust decision that must stay fresh before each launch.
    base_runner : CommandRunner
        The caller's runner, wrapped to confine Cargo invocations.
    """

    workspace_root: Path
    cargo_home: Path
    temporary_dir: Path
    environ: cabc.Mapping[str, str]
    trust: CargoTrustSnapshot
    base_runner: CommandRunner

    @property
    def runner(self) -> CommandRunner:
        """The session-confined runner for bump-owned Cargo invocations.

        Returns
        -------
        CommandRunner
            A runner that replaces the environment and rechecks trust for Cargo
            and delegates every other program to the base runner untouched.
        """
        return _SessionRunner(base_runner=self.base_runner, session=self)


def build_cargo_environment(
    *,
    workspace_root: Path,
    cargo_home: Path,
    temporary_dir: Path,
    base: cabc.Mapping[str, str],
) -> dict[str, str]:
    """Return the replacement environment for one Cargo invocation.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root. ``PATH`` entries resolving inside it are
        dropped so a checkout cannot supply a shim.
    cargo_home : Path
        Private Cargo home the child must use.
    temporary_dir : Path
        Private temporary directory the child must use.
    base : cabc.Mapping[str, str]
        Ambient environment to filter.

    Returns
    -------
    dict[str, str]
        The replacement mapping: allowlisted platform variables, the private
        Cargo home and temporary directory, preserved offline switch, and a
        filtered ``PATH``.

    Examples
    --------
    >>> build_cargo_environment(
    ...     workspace_root=Path("/ws"),
    ...     cargo_home=Path("/h"),
    ...     temporary_dir=Path("/t"),
    ...     base={"PATH": "/usr/bin:/ws/bin", "CARGO_TOKEN": "x"},
    ... )["PATH"]
    '/usr/bin'
    """
    environment = {
        name: base[name]
        for name in _KEPT_EXACT
        if name in base and not _is_dropped(name)
    }
    environment.update({name: base[name] for name in _KEPT_EXCEPTIONS if name in base})
    environment["PATH"] = filter_path(environment.get("PATH", ""), workspace_root)
    environment["CARGO_HOME"] = str(cargo_home)
    environment["TMPDIR"] = str(temporary_dir)
    return environment


def filter_path(path_value: str, workspace_root: Path) -> str:
    """Return ``path_value`` without empty, relative, or checkout entries.

    Parameters
    ----------
    path_value : str
        A ``PATH``-style value.
    workspace_root : Path
        Canonical workspace root whose entries must not supply a program.

    Returns
    -------
    str
        The filtered value.

    Examples
    --------
    >>> filter_path("/usr/bin::relative:/ws/bin", Path("/ws"))
    '/usr/bin'
    """
    resolved_root = workspace_root.resolve()
    kept: list[str] = []
    for entry in path_value.split(os.pathsep):
        if not entry:
            continue
        candidate = Path(entry)
        if not candidate.is_absolute():
            continue
        if _is_within(candidate.resolve(), resolved_root):
            continue
        kept.append(entry)
    return os.pathsep.join(kept)


def _is_within(candidate: Path, root: Path) -> bool:
    """Return whether ``candidate`` is ``root`` or beneath it."""
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def _is_dropped(name: str) -> bool:
    """Return whether the ambient variable ``name`` must not reach the child."""
    return any(name.startswith(prefix) for prefix in _DROPPED_PREFIXES)


@dc.dataclass(frozen=True, slots=True)
class _SessionRunner:
    """A ``CommandRunner`` that confines Cargo to one session's environment."""

    base_runner: CommandRunner
    session: CargoSession

    def __call__(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Run ``command``, confining and rechecking Cargo invocations."""
        if not _is_cargo(command):
            return self.base_runner(command, cwd=cwd, env=env, controls=controls)
        require_fresh_trust(self.session.trust)
        return self.base_runner(
            command,
            cwd=self.session.workspace_root if cwd is None else cwd,
            env=self.session.environ,
            controls=controls,
        )


def _is_cargo(command: cabc.Sequence[str]) -> bool:
    """Return whether ``command`` names a Cargo invocation."""
    if not command:
        return False
    return Path(command[0]).name in {"cargo", "cargo.exe"}


@contextlib.contextmanager
def open_session(
    workspace_root: Path,
    trust: CargoTrustSnapshot,
    *,
    base_runner: CommandRunner | None = None,
    base: cabc.Mapping[str, str] | None = None,
) -> cabc.Generator[CargoSession]:
    """Create a private Cargo session and yield it, cleaning up on exit.

    Parameters
    ----------
    workspace_root : Path
        Canonical workspace root.
    trust : CargoTrustSnapshot
        The trust decision that must stay fresh before each launch.
    base_runner : CommandRunner | None
        The caller's selected runner. ``None`` uses the production subprocess
        adapter.
    base : cabc.Mapping[str, str] | None
        Ambient environment to filter. ``None`` reads :data:`os.environ` once,
        here, rather than leaving the child to inherit it later.

    Yields
    ------
    CargoSession
        The session, with its private directories removed when the block exits.

    Raises
    ------
    BumpPreflightError
        If the private directories cannot be created outside the checkout.
    """  # ruff: ignore[docstring-extraneous-exception]  # raised by _select_temp_parent
    ambient = dict(os.environ) if base is None else dict(base)
    parent = _select_temp_parent(workspace_root)
    # ``ignore_cleanup_errors`` keeps a failure to remove the private tree from
    # masking the bump's real outcome: cleanup runs in a context manager's
    # ``__exit__``, and a raising directory listing there would replace the
    # exception that aborted the bump (or a successful summary) with a cleanup
    # error. The tree is outside the checkout and holds no credentials, so a
    # leftover directory is harmless.
    with tempfile.TemporaryDirectory(
        prefix="lading-bump-", dir=parent, ignore_cleanup_errors=True
    ) as root_directory:
        base_dir = Path(root_directory).resolve()
        # Recheck after allocation: the chosen parent could have been swapped
        # for a symlink into the checkout between selection and creation.
        _require_outside_workspace(base_dir, workspace_root)
        cargo_home = base_dir / "cargo-home"
        temporary_dir = base_dir / "tmp"
        cargo_home.mkdir()
        temporary_dir.mkdir()
        environ = build_cargo_environment(
            workspace_root=workspace_root,
            cargo_home=cargo_home,
            temporary_dir=temporary_dir,
            base=ambient,
        )
        _LOGGER.info(
            "Cargo session: isolated CARGO_HOME=%s temporary_dir=%s",
            cargo_home,
            temporary_dir,
        )
        yield CargoSession(
            workspace_root=workspace_root,
            cargo_home=cargo_home,
            temporary_dir=temporary_dir,
            environ=environ,
            trust=trust,
            base_runner=subprocess_runner if base_runner is None else base_runner,
        )


def _select_temp_parent(workspace_root: Path) -> Path:
    """Return a writable temporary parent outside the checkout.

    Choosing the parent before allocating keeps a checkout-local ``TMPDIR``
    from defeating the session: the containment check would otherwise reject a
    directory ``tempfile`` had already created inside the workspace. Each
    candidate is measured against the checkout and writability; the first that
    qualifies is returned.

    Returns
    -------
    Path
        An existing, writable directory outside ``workspace_root``.

    Raises
    ------
    BumpPreflightError
        If no candidate directory lies outside the checkout and is writable.
    """
    resolved_root = workspace_root.resolve()
    # These are search roots for a writable parent, not files written through a
    # fixed path: the session then allocates a fresh private directory beneath
    # one of them with tempfile, which is the secure creation step.
    fallbacks = (
        Path(tempfile.gettempdir()),
        Path("/var/tmp"),  # ruff: ignore[hardcoded-temp-file]  # search root
        Path("/tmp"),  # ruff: ignore[hardcoded-temp-file]  # search root
    )
    for candidate in fallbacks:
        if not candidate.is_dir():
            continue
        resolved = candidate.resolve()
        if _is_within(resolved, resolved_root):
            continue
        if not os.access(resolved, os.W_OK | os.X_OK):
            continue
        return resolved
    message = (
        "no writable temporary directory lies outside the workspace root "
        f"{workspace_root}; set TMPDIR to a writable directory outside the "
        "checkout so the bump can create its private Cargo home"
    )
    raise BumpPreflightError(message)


def _require_outside_workspace(base_dir: Path, workspace_root: Path) -> None:
    """Reject a session temporary directory inside the checkout.

    The private Cargo home must not sit inside the workspace: a later walk, or
    Cargo itself, would then treat it as workspace content, and the trust
    preflight's ancestor scan would see it. ``_select_temp_parent`` chooses an
    external parent before allocation, so this is a defensive recheck.

    Raises
    ------
    BumpPreflightError
        If ``base_dir`` lies inside ``workspace_root``.
    """
    try:
        inside = _is_within(base_dir, workspace_root.resolve())
    except OSError:  # pragma: no cover - resolution should not fail here
        inside = False
    if inside:
        message = (
            "the bump session's temporary directory must lie outside the "
            f"workspace root {workspace_root}: {base_dir}"
        )
        raise BumpPreflightError(message)
