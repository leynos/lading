r"""Construction and parsing for the remote release-tag probe.

The probe is one ``git ls-remote`` invocation, so its argv, its stall bound and
deadline, and the parsing of its records live together here rather than inside
the Git adapter. The environment policies live in
:mod:`lading.commands.publish_provenance_environment`. Keeping these units
separate also keeps the adapter module within the file-size ceiling.

Parsing splits on ``\n`` only. :meth:`str.splitlines` also splits on characters
such as U+2028, which Git accepts in a ref name; a tag containing one would be
reported missing even though the remote returned it.

Examples
--------
>>> build_remote_probe_command("origin", "v1.0.0")[-2:]
('refs/tags/v1.0.0', 'refs/tags/v1.0.0^{}')
>>> select_remote_oid("abc123\trefs/tags/v1.0.0\n", "v1.0.0")
'abc123'
"""

import typing as typ

# ``git`` reads its http.* settings from ``-c`` before the subcommand, so the
# stall bound applies to the probe without touching the operator's config.
LOW_SPEED_ARGUMENTS: typ.Final[tuple[str, ...]] = (
    "-c",
    "http.lowSpeedLimit=1000",
    "-c",
    "http.lowSpeedTime=30",
)
# Whole-invocation deadline for the remote probe. The HTTP low-speed settings
# bound a stalled transfer, and this bounds everything else, including a remote
# that stops answering after a successful handshake.
REMOTE_PROBE_TIMEOUT_SECONDS: typ.Final[float] = 60.0


def build_remote_probe_command(remote: str, tag: str) -> tuple[str, ...]:
    """Return the argv for one remote release-tag probe.

    Both the tag ref and its peeled form are requested: Git emits the peeled
    line for an annotated tag only when the peeled pattern is also supplied,
    and the peeled commit is what the local side resolves too.

    Parameters
    ----------
    remote : str
        Configured remote name to address.
    tag : str
        Short tag name, without the ``refs/tags/`` prefix.

    Returns
    -------
    tuple[str, ...]
        Complete ``git ls-remote`` argv, including the stall bound.
    """
    tag_ref = f"refs/tags/{tag}"
    return (
        "git",
        *LOW_SPEED_ARGUMENTS,
        "ls-remote",
        "--exit-code",
        "--tags",
        remote,
        tag_ref,
        f"{tag_ref}^{{}}",
    )


def select_remote_oid(stdout: str, tag: str) -> str | None:
    """Return the exact remote OID for ``tag`` from ``git ls-remote`` output.

    Parameters
    ----------
    stdout : str
        Captured ``git ls-remote`` output.
    tag : str
        Short tag name, without the ``refs/tags/`` prefix.

    Returns
    -------
    str | None
        The peeled commit OID when the remote listed it, otherwise the tag
        ref's own OID, otherwise :data:`None` when the exact ref was absent.
    """
    tag_ref = f"refs/tags/{tag}"
    peeled_ref = f"{tag_ref}^{{}}"
    exact_refs = {tag_ref, peeled_ref}
    candidates: dict[str, str] = {}
    for line in stdout.split("\n"):
        oid, _, refname = line.partition("\t")
        if oid and refname in exact_refs:
            candidates[refname] = oid
    # An annotated tag lists both records; the peeled OID is the commit the tag
    # ultimately names, which is what the local side resolves too.
    return candidates.get(peeled_ref) or candidates.get(tag_ref)


__all__ = [
    "LOW_SPEED_ARGUMENTS",
    "REMOTE_PROBE_TIMEOUT_SECONDS",
    "build_remote_probe_command",
    "select_remote_oid",
]
