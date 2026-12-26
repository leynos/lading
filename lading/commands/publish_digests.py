r"""Read, validate, and compare the archive digests behind ``--expect-digests``.

A release workflow can package the workspace in a job that holds no registry
credential, record each archive's SHA-256 with ``sha256sum``, and ask a later,
credentialed ``lading publish`` to check the ``cargo package`` archive before
upload. Cargo packages again during ``cargo publish``. Lading compares that
archive after Cargo returns, so an upload mismatch is detected after upload.
This module parses the ``sha256sum``-format text, checks it against the plan,
and names the archive files. The filesystem adapter is
:mod:`lading.commands.publish_digest_files`.

Every failure here is an :class:`~lading.commands.publish_errors.ExpectedDigestsError`
raised before lading stages, packages, or uploads anything, so a typo in the
file never costs a verify build.

Examples
--------
>>> text = f"{'ab' * 32}  alpha-0.1.0.crate\n\n"
>>> parse_digest_text(text, source="digests.txt")["alpha-0.1.0.crate"][:4]
'abab'
>>> archive_filename("alpha", "0.1.0")
'alpha-0.1.0.crate'
"""

import dataclasses as dc
import re
import typing as typ

from lading.commands.publish_errors import ExpectedDigestsError

if typ.TYPE_CHECKING:
    import collections.abc as cabc

    from lading.commands.publish_plan import PublishPlan
    from lading.workspace import WorkspaceCrate

# ``sha256sum`` text mode writes the digest, two spaces, then the name. Crate
# archive names never contain whitespace, so a name that does is malformed.
_ENTRY_PATTERN = re.compile(r"(?P<digest>[0-9A-Fa-f]{64})  (?P<name>\S+)")
_ARCHIVE_SUFFIX = ".crate"


def archive_filename(name: str, version: str) -> str:
    """Return the archive name Cargo gives a crate: ``<name>-<version>.crate``.

    Parameters
    ----------
    name : str
        The crate's package name.
    version : str
        The crate's version.

    Returns
    -------
    str
        The file name of the packaged archive.

    Examples
    --------
    >>> archive_filename("wireframe_testing", "0.4.0-alpha1")
    'wireframe_testing-0.4.0-alpha1.crate'
    """
    return f"{name}-{version}{_ARCHIVE_SUFFIX}"


def crate_archive_filename(crate: WorkspaceCrate) -> str:
    """Return the archive file name for ``crate``."""
    return archive_filename(crate.name, crate.version)


@dc.dataclass(frozen=True, slots=True)
class ExpectedDigests:
    """The digests a caller expects each publishable archive to have.

    Attributes
    ----------
    source : str
        Where the digests came from, for use in messages.
    digests : Mapping[str, str]
        Lowercase SHA-256 hex digests keyed by archive file name.

    Examples
    --------
    >>> expected = ExpectedDigests("d.txt", {"alpha-0.1.0.crate": "0" * 64})
    >>> expected.digest_for_filename("alpha-0.1.0.crate") == "0" * 64
    True
    """

    source: str
    digests: cabc.Mapping[str, str]

    def digest_for_filename(self, filename: str) -> str:
        """Return the expected digest for ``filename``.

        Returns
        -------
        str
            The lowercase SHA-256 hex digest.

        :func:`validate_against_plan` guarantees every publishable crate has an
        entry before any archive is checked, so a missing one is a bug and
        surfaces as :class:`KeyError`.
        """
        return self.digests[filename]

    def digest_for(self, crate: WorkspaceCrate) -> str:
        """Return the expected digest for ``crate``'s archive."""
        return self.digest_for_filename(crate_archive_filename(crate))


def _describe_lines(prefix: str, lines: cabc.Sequence[int]) -> str:
    """Identify offending line numbers without quoting the input."""
    shown = ", ".join(f"line {number}" for number in lines)
    return f"{prefix}: {shown}"


def _scan_entries(
    text: str,
) -> tuple[dict[str, str], list[int], list[int]]:
    """Split ``text`` into digests, malformed lines, and repeated names."""
    digests: dict[str, str] = {}
    malformed: list[int] = []
    repeated: list[int] = []
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.rstrip("\r")
        if not line.strip():
            continue
        entry = _ENTRY_PATTERN.fullmatch(line)
        if entry is None:
            malformed.append(number)
        elif entry["name"] in digests:
            repeated.append(number)
        else:
            digests[entry["name"]] = entry["digest"].lower()
    return digests, malformed, repeated


def parse_digest_text(text: str, *, source: str) -> dict[str, str]:
    """Parse ``sha256sum``-format ``text`` into digests keyed by file name.

    Blank lines are ignored. Every other line must be ``<64 hex digits>``, two
    spaces, then a file name. A file named twice is rejected even when both
    lines agree, because the file is meant to be the output of one run.

    Parameters
    ----------
    text : str
        The file's contents.
    source : str
        Where ``text`` came from, for use in error messages.

    Returns
    -------
    dict[str, str]
        Lowercase digests keyed by file name.

    Raises
    ------
    ExpectedDigestsError
        If any line is malformed or any name repeats. The message lists every
        offending line, not only the first.

    Examples
    --------
    >>> parse_digest_text("", source="d.txt")
    {}
    >>> try:
    ...     parse_digest_text("not a digest", source="d.txt")
    ... except ExpectedDigestsError as exc:
    ...     print(str(exc).startswith("Malformed digest entries in d.txt"))
    ...     print(str(exc).endswith("line 1"))
    True
    True
    """
    digests, malformed, repeated = _scan_entries(text)
    problems: list[str] = []
    if malformed:
        problems.append(
            _describe_lines(
                f"Malformed digest entries in {source} "
                "(expected '<64 hex digits>  <name>-<version>.crate')",
                malformed,
            )
        )
    if repeated:
        problems.append(
            _describe_lines(f"Duplicate digest entries in {source}", repeated)
        )
    if problems:
        raise ExpectedDigestsError("\n".join(problems))
    return digests


def format_digest_text(digests: cabc.Mapping[str, str]) -> str:
    r"""Render ``digests`` in the format :func:`parse_digest_text` reads.

    Parameters
    ----------
    digests : Mapping[str, str]
        SHA-256 hex digests keyed by archive file name, in the order to write.

    Returns
    -------
    str
        One ``sha256sum`` text-mode line per entry, each ending in a newline.

    Examples
    --------
    >>> format_digest_text({"alpha-0.1.0.crate": "0" * 64}).endswith(
    ...     "  alpha-0.1.0.crate\n"
    ... )
    True
    """
    return "".join(f"{digest}  {name}\n" for name, digest in digests.items())


def validate_against_plan(expected: ExpectedDigests, plan: PublishPlan) -> None:
    """Require the digests to cover exactly the crates the plan will publish.

    A missing entry would leave a crate's upload unchecked, and an extra one
    means the caller recorded something other than what this run will
    publish, so either is refused before anything is staged.

    Parameters
    ----------
    expected : ExpectedDigests
        The parsed digests.
    plan : PublishPlan
        The publication plan; only its publishable crates are compared.

    Raises
    ------
    ExpectedDigestsError
        If a publishable crate has no entry, or an entry names an archive that
        is not one of the plan's. The message lists every discrepancy.

    Examples
    --------
    >>> from types import SimpleNamespace
    >>> crate = SimpleNamespace(name="a", version="1.0.0")
    >>> plan = SimpleNamespace(publishable=(crate,))
    >>> validate_against_plan(ExpectedDigests("d", {"a-1.0.0.crate": "0" * 64}), plan)
    >>> try:
    ...     validate_against_plan(ExpectedDigests("d", {}), plan)
    ... except ExpectedDigestsError as exc:
    ...     print(str(exc).endswith("no entry for a-1.0.0.crate"))
    True
    """
    planned = [crate_archive_filename(crate) for crate in plan.publishable]
    missing = [name for name in planned if name not in expected.digests]
    extra_count = len(set(expected.digests) - set(planned))
    problems = [f"no entry for {name}" for name in missing]
    if extra_count:
        label = "entry" if extra_count == 1 else "entries"
        problems.append(f"{extra_count} digest {label} outside the plan")
    if problems:
        message = (
            f"Expected digests in {expected.source} do not match the publish "
            f"plan: {'; '.join(problems)}"
        )
        raise ExpectedDigestsError(message)


_CRATES_IO = "crates-io"


def require_crates_io_crates(
    plan: PublishPlan, *, option: str = "--expect-digests"
) -> None:
    """Refuse a plan holding a crate whose manifest cannot publish to crates.io.

    A crate whose ``publish`` key lists registries without ``crates-io`` is
    meant for another registry, whose archives lading cannot record or check.

    Parameters
    ----------
    plan : PublishPlan
        The publication plan.
    option : str
        The command-line option the refusal names.

    Raises
    ------
    ExpectedDigestsError
        Naming each such crate and the registries its manifest allows.
    """
    elsewhere = [
        f"{crate.name} (publish = {list(crate.publish_registries)})"
        for crate in plan.publishable
        if crate.publish_registries and _CRATES_IO not in crate.publish_registries
    ]
    if elsewhere:
        message = (
            f"{option} supports crates.io only, but these crates are "
            f"limited to other registries: {', '.join(elsewhere)}"
        )
        raise ExpectedDigestsError(message)
