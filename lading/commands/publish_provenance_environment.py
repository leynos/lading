"""Environment construction for the release-provenance Git probes.

Two policies live here so the Git adapter only binds them to a runner:

* every probe is stripped of inherited repository-location variables, because
  ``cwd`` does not override them and evidence would otherwise come from a
  repository the operator's environment selects;
* the remote probe is non-interactive. Git's own prompting is disabled, and
  OpenSSH gets batch mode only when the operator has configured no SSH command
  of their own, so a private remote's identity settings survive.

Examples
--------
>>> sorted(git_environment({"GIT_DIR": "/elsewhere", "PATH": "/usr/bin"}))
['GIT_NO_LAZY_FETCH', 'PATH']
>>> remote_probe_environment({"PATH": "/usr/bin"}, operator_ssh_configured=False)[
...     "GIT_TERMINAL_PROMPT"
... ]
'0'
"""

import collections.abc as cabc
import os
import typing as typ

# Inherited variables that redirect Git at another repository. ``cwd`` does not
# override them, so evidence for the workspace would otherwise come from
# whichever repository the operator's environment points at.
REPOSITORY_LOCATION_VARIABLES: typ.Final[tuple[str, ...]] = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_COMMON_DIR",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_NAMESPACE",
    "GIT_SHALLOW_FILE",
    "GIT_PREFIX",
)
# Git's own prompting, and Git Credential Manager's, are disabled for the
# probe. OpenSSH is handled separately: see :func:`remote_probe_environment`.
REMOTE_ENVIRONMENT: typ.Final[dict[str, str]] = {
    "GIT_TERMINAL_PROMPT": "0",
    # Overridden rather than deleted: an inherited graphical password helper
    # would run before Git checks GIT_TERMINAL_PROMPT. An empty value fails the
    # prompt closed instead of displaying it.
    "GIT_ASKPASS": "",
    "GCM_INTERACTIVE": "never",
}
# A partial clone fetches a missing object from its promisor remote on demand,
# so a local lookup could reach the network and wait indefinitely. This switch
# makes Git answer from the local object store only.
NO_LAZY_FETCH_VARIABLE: typ.Final[str] = "GIT_NO_LAZY_FETCH"
NON_INTERACTIVE_SSH_COMMAND: typ.Final[str] = "ssh -o BatchMode=yes"


def git_environment(base: cabc.Mapping[str, str] | None = None) -> dict[str, str]:
    """Return ``base`` without inherited repository-location variables.

    Lazy fetching is disabled as well. A partial clone fetches a missing object
    from its promisor remote on demand, so a local ``rev-parse`` would reach the
    network and could wait indefinitely — the opposite of what a local probe is
    for. With the fetch disabled, an object this clone does not have is
    reported as unresolved, which is the honest answer: provenance cannot be
    proved from an incomplete clone.

    Parameters
    ----------
    base : cabc.Mapping[str, str] | None
        Environment to copy; :data:`None` snapshots :data:`os.environ`.

    Returns
    -------
    dict[str, str]
        A fresh mapping safe to hand to a Git invocation rooted at the
        workspace.
    """
    env = dict(os.environ if base is None else base)
    for name in REPOSITORY_LOCATION_VARIABLES:
        env.pop(name, None)
    env[NO_LAZY_FETCH_VARIABLE] = "1"
    return env


def remote_probe_environment(
    base: cabc.Mapping[str, str],
    *,
    operator_ssh_configured: bool,
) -> dict[str, str]:
    """Return ``base`` prepared for the non-interactive remote probe.

    Parameters
    ----------
    base : cabc.Mapping[str, str]
        Environment from :func:`git_environment`.
    operator_ssh_configured : bool
        Whether the repository sets ``core.sshCommand``. When it does, the
        default SSH command is not applied, because ``GIT_SSH_COMMAND`` would
        override it.

    Returns
    -------
    dict[str, str]
        A fresh mapping with Git's prompting disabled and, when the operator
        has pinned no SSH command, OpenSSH batch mode enabled. Host-key
        verification is never disabled.
    """
    env = dict(base)
    env.update(REMOTE_ENVIRONMENT)
    operator_ssh = env.get("GIT_SSH_COMMAND") or env.get("GIT_SSH")
    if not operator_ssh and not operator_ssh_configured:
        env["GIT_SSH_COMMAND"] = NON_INTERACTIVE_SSH_COMMAND
    return env


__all__ = [
    "NON_INTERACTIVE_SSH_COMMAND",
    "NO_LAZY_FETCH_VARIABLE",
    "REMOTE_ENVIRONMENT",
    "REPOSITORY_LOCATION_VARIABLES",
    "git_environment",
    "remote_probe_environment",
]
