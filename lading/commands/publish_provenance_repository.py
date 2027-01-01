"""Git-backed port and adapter for the release-provenance check.

This module holds the Git adapter for release provenance:
:class:`CargoReleaseProvenanceRepository` implements the
:class:`~lading.commands.publish_provenance_port.ReleaseProvenanceRepository`
port, bound to a :class:`~lading.runtime.CommandRunner` at the composition
root. The policy that decides what the evidence means lives in
:mod:`lading.commands.publish_provenance`; keeping the wiring here leaves that
module free of process concerns.

Git's own vocabulary stays inside this adapter. The port speaks of a head
commit and a tag's commit, and the ``rev-parse`` revision syntax that names
them appears only here.

Two invariants make the evidence trustworthy:

* every ref lookup is exact. ``git for-each-ref refs/tags/<tag>`` matches by
  prefix, and ``git ls-remote <pattern>`` matches by tail, so both outputs are
  filtered by full ref name before they are believed.
* diagnostics are bounded and sanitized. A remote may be aliased to a URL with
  embedded credentials, so userinfo is stripped and the detail is truncated
  before it can reach an exception or a log line.

Only the remote probe is non-interactive and time-bounded. A local ``rev-parse``
cannot hang, and applying a network timeout to it would misreport a slow
filesystem as a provenance failure. The probe's deadline covers the whole
invocation, not just connection setup: the runner terminates and reaps the
child when it expires, so a remote that accepts the connection and then stalls
cannot hold a release open indefinitely.

Examples
--------
```python
from pathlib import Path

from lading.runtime import subprocess_runner

repository = CargoReleaseProvenanceRepository(
    runner=subprocess_runner, workspace_root=Path(".")
)
repository.head_commit()
```
"""

import collections.abc as cabc
import dataclasses as dc
import typing as typ
from pathlib import Path

from lading.commands.publish_provenance_diagnostics import (
    MAX_DETAIL_CHARS as MAX_DETAIL_CHARS,
)
from lading.commands.publish_provenance_diagnostics import (
    MAX_DETAIL_LINES as MAX_DETAIL_LINES,
)
from lading.commands.publish_provenance_diagnostics import sanitize_detail
from lading.commands.publish_provenance_environment import (
    git_environment,
    remote_probe_environment,
)
from lading.commands.publish_provenance_port import (
    GitOperationalError as GitOperationalError,
)
from lading.commands.publish_provenance_port import (
    ReleaseProvenanceRepository as ReleaseProvenanceRepository,
)
from lading.commands.publish_provenance_remote import (
    REMOTE_PROBE_TIMEOUT_SECONDS,
    build_remote_probe_command,
    select_remote_oid,
)
from lading.runtime import (
    CaptureControls,
    CommandDrainError,
    CommandPreparationError,
    CommandSpawnError,
    CommandTimeoutError,
)
from lading.utils.process import append_detail, command_detail

if typ.TYPE_CHECKING:
    from lading.runtime import CommandRunner

# ``git check-ref-format`` exits 1 for a name it rejects; every other non-zero
# status is the tool failing rather than answering.
_CHECKS_REF_FORMAT_REJECTED = 1
# ``git ls-remote --exit-code`` reserves 2 for "the remote matched nothing".
_LS_REMOTE_NO_MATCH = 2
# Bound on captured output for the remote probe: a helper that writes at
# line rate for the whole deadline must not grow the process's memory by the
# full volume. The probe only needs the first records, and a truncated
# diagnostic is sanitized and bounded anyway.
MAX_CAPTURED_CHARS: typ.Final[int] = 64 * 1024
# ``git config --get`` exits 1 when the key is simply absent.
_CONFIG_KEY_ABSENT = 1
# ``git rev-parse --verify --quiet`` exits 1 for a revision it cannot resolve,
# including a ref that does not peel to a commit; every other non-zero status
# is the tool failing rather than answering.
_REV_PARSE_UNRESOLVED = 1


def _raise_operational_error(
    action: str, exit_code: int, stdout: str, stderr: str
) -> typ.NoReturn:
    """Raise a bounded, sanitized error for an unexpected Git failure.

    Module-level rather than a method so the type checker and Ruff both see the
    ``NoReturn`` contract at every call site.
    """  # ruff: ignore[undocumented-raised-exception] - raised through a helper pydoclint cannot trace
    detail = sanitize_detail(command_detail(stdout, stderr))
    message = append_detail(f"Git failed to {action} (exit code {exit_code})", detail)
    raise GitOperationalError(message)


@dc.dataclass(frozen=True, slots=True)
class CargoReleaseProvenanceRepository:
    """Git-backed adapter for the release-provenance port.

    Attributes
    ----------
    runner : CommandRunner
        Command runner used for every Git invocation.
    workspace_root : Path
        Directory every Git command runs in; the repository it discovers is the
        one whose ``HEAD`` and tags are verified.
    env : Mapping[str, str] | None, default None
        Base environment for the invocations. :data:`None` snapshots
        :data:`os.environ` at call time, so the adapter never pins a stale
        environment captured at construction.
    """

    runner: CommandRunner
    workspace_root: Path
    env: cabc.Mapping[str, str] | None = None

    def is_valid_tag_ref(self, tag: str) -> bool:
        """Return whether ``tag`` is a valid Git tag name.

        Parameters
        ----------
        tag : str
            Short tag name, without the ``refs/tags/`` prefix.

        Returns
        -------
        bool
            :data:`True` when Git accepts ``refs/tags/<tag>`` as a ref name.

        Raises
        ------
        GitOperationalError
            If ``git check-ref-format`` fails for a reason other than rejecting
            the name.
        """  # ruff: ignore[extraneous-docstring-exception] - raised through a helper pydoclint cannot trace
        exit_code, stdout, stderr = self._run(
            ("git", "check-ref-format", f"refs/tags/{tag}"),
            action="validate the release tag name",
        )
        if exit_code == 0:
            return True
        if exit_code == _CHECKS_REF_FORMAT_REJECTED:
            return False
        _raise_operational_error(
            "validate the release tag name", exit_code, stdout, stderr
        )

    def has_local_tag(self, tag: str) -> bool:
        """Return whether the repository carries exactly this tag.

        Parameters
        ----------
        tag : str
            Short tag name under test.

        Returns
        -------
        bool
            :data:`True` when a tag with exactly this name exists locally.

        Raises
        ------
        GitOperationalError
            If ``git for-each-ref`` exits unsuccessfully.
        """  # ruff: ignore[extraneous-docstring-exception] - raised through a helper pydoclint cannot trace
        exit_code, stdout, stderr = self._run(
            (
                "git",
                "for-each-ref",
                "--format=%(refname)",
                f"refs/tags/{tag}",
            ),
            action="look up the local release tag",
        )
        if exit_code != 0:
            _raise_operational_error(
                "look up the local release tag", exit_code, stdout, stderr
            )
        expected = f"refs/tags/{tag}"
        # Split on the record delimiter only: ``str.splitlines`` also splits on
        # U+2028 and friends, which Git accepts in a ref name.
        names = set(stdout.split("\n"))
        return expected in names

    def is_configured_remote(self, remote: str) -> bool:
        """Return whether ``remote`` names a remote configured in the repository.

        Parameters
        ----------
        remote : str
            Candidate remote name.

        Returns
        -------
        bool
            :data:`True` when ``git remote`` lists exactly this name.

        Raises
        ------
        GitOperationalError
            If ``git remote`` exits unsuccessfully.
        """  # ruff: ignore[extraneous-docstring-exception] - raised through a helper pydoclint cannot trace
        exit_code, stdout, stderr = self._run(
            ("git", "remote"),
            action="list the configured remotes",
        )
        if exit_code != 0:
            _raise_operational_error(
                "list the configured remotes", exit_code, stdout, stderr
            )
        return remote in set(stdout.split("\n"))

    def head_commit(self) -> str | None:
        """Return the commit ``HEAD`` names, or ``None``.

        Returns
        -------
        str | None
            The commit object ID, or :data:`None` when ``HEAD`` does not resolve
            to a commit.

        Raises
        ------
        GitOperationalError
            If the probe itself fails.
        """  # ruff: ignore[extraneous-docstring-exception] - raised through a helper pydoclint cannot trace
        return self._peeled_commit("HEAD")

    def tag_commit(self, tag: str) -> str | None:
        """Return the commit the local tag names, or ``None``.

        Parameters
        ----------
        tag : str
            Short tag name under test.

        Returns
        -------
        str | None
            The peeled commit object ID, or :data:`None` when the tag does not
            name a commit.

        Raises
        ------
        GitOperationalError
            If the probe itself fails.
        """  # ruff: ignore[extraneous-docstring-exception] - raised through a helper pydoclint cannot trace
        return self._peeled_commit(f"refs/tags/{tag}")

    def _peeled_commit(self, revision: str) -> str | None:
        """Return the commit ``revision`` peels to, or ``None``.

        Git's revision syntax stays inside the adapter: the port exposes
        ``head_commit`` and ``tag_commit``, and this helper is the one place
        that turns either into a ``rev-parse`` invocation.

        Returns
        -------
        str | None
            The commit object ID, or :data:`None` when ``revision`` does not
            resolve to a commit.
        """
        exit_code, stdout, stderr = self._run(
            ("git", "rev-parse", "--verify", "--quiet", f"{revision}^{{commit}}"),
            action=f"resolve {revision} to a commit",
            controls=CaptureControls(echo_stderr=False),
        )
        if exit_code == 0:
            oid = stdout.strip()
            return oid or None
        if exit_code == _REV_PARSE_UNRESOLVED:
            return None
        _raise_operational_error(
            f"resolve {revision} to a commit", exit_code, stdout, stderr
        )

    def remote_tag_oid(self, remote: str, tag: str) -> str | None:
        """Return the commit OID ``tag`` names on ``remote``, or ``None``.

        Parameters
        ----------
        remote : str
            Configured Git remote name; never a URL.
        tag : str
            Short tag name, without the ``refs/tags/`` prefix.

        Returns
        -------
        str | None
            The peeled commit object ID when the remote has the tag, otherwise
            :data:`None` when the remote answered and does not have it.

        Raises
        ------
        GitOperationalError
            If the remote is unreachable or the probe exits unsuccessfully for
            any reason other than reporting no matching ref.
        """
        exit_code, stdout, stderr = self._run(
            build_remote_probe_command(remote, tag),
            action=f"probe the {remote!r} remote for the release tag",
            env=self._remote_environment(),
            controls=CaptureControls(
                echo_stderr=False,
                timeout=REMOTE_PROBE_TIMEOUT_SECONDS,
                max_capture_chars=MAX_CAPTURED_CHARS,
            ),
        )
        if exit_code == 0:
            if len(stdout) >= MAX_CAPTURED_CHARS or len(stderr) >= MAX_CAPTURED_CHARS:
                # The capture cap stops appending rather than signalling
                # truncation, and a record cut at an unlucky offset could look
                # like the exact tag. Fail closed instead of trusting it.
                message = (
                    f"Probing the {remote!r} remote produced more output than "
                    f"the {MAX_CAPTURED_CHARS}-character capture limit, so the "
                    "release tag cannot be verified."
                )
                raise GitOperationalError(message)
            return select_remote_oid(stdout, tag)
        # --exit-code reserves 2 for "the remote answered and matched nothing";
        # every other status means the probe itself failed.
        if exit_code == _LS_REMOTE_NO_MATCH:
            return None
        _raise_operational_error(
            f"probe the {remote!r} remote for the release tag",
            exit_code,
            stdout,
            stderr,
        )

    def _environment(self) -> dict[str, str]:
        """Return the environment for one invocation of ``workspace_root``."""
        return git_environment(self.env)

    def _operator_ssh_configured(self) -> bool:
        """Return whether the repository configures ``core.sshCommand``.

        Returns
        -------
        bool
            :data:`True` when the setting has a value.

        Raises
        ------
        GitOperationalError
            If ``git config`` fails for a reason other than reporting that the
            setting is absent, so a broken configuration cannot silently switch
            the probe to a default SSH command.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by the helper it calls
        exit_code, stdout, stderr = self._run(
            ("git", "config", "--get", "core.sshCommand"),
            action="read core.sshCommand",
            controls=CaptureControls(echo_stderr=False),
        )
        if exit_code == _CONFIG_KEY_ABSENT:
            return False
        if exit_code != 0:
            _raise_operational_error("read core.sshCommand", exit_code, stdout, stderr)
        return bool(stdout.strip())

    def _remote_environment(self) -> dict[str, str]:
        """Return the non-interactive environment for the remote probe."""
        return remote_probe_environment(
            self._environment(),
            operator_ssh_configured=self._operator_ssh_configured(),
        )

    def _run(
        self,
        command: cabc.Sequence[str],
        *,
        action: str,
        env: cabc.Mapping[str, str] | None = None,
        controls: CaptureControls | None = None,
    ) -> tuple[int, str, str]:
        """Invoke ``command`` without mirroring stdout, translating failures."""
        quiet = CaptureControls(echo_stdout=False)
        effective_controls = (
            quiet if controls is None else dc.replace(controls, echo_stdout=False)
        )
        try:
            return self.runner(
                command,
                cwd=self.workspace_root,
                env=self._environment() if env is None else env,
                controls=effective_controls,
            )
        except (
            CommandDrainError,
            CommandPreparationError,
            CommandSpawnError,
            CommandTimeoutError,
            ValueError,
        ) as exc:
            message = append_detail(
                f"Git failed to {action}", sanitize_detail(str(exc))
            )
            raise GitOperationalError(message) from exc


__all__ = [
    "MAX_DETAIL_CHARS",
    "MAX_DETAIL_LINES",
    "CargoReleaseProvenanceRepository",
    "GitOperationalError",
    "sanitize_detail",
]
