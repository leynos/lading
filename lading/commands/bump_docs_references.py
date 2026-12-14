r"""Find previous-version references a documentation bump leaves behind.

The documentation pass rewrites version strings inside TOML fences and, when
configured, inside Cargo commands. It deliberately leaves release URLs, prose,
and YAML or JSON snippets alone, because some of those describe history that
must not move. The gap this module closes is the silent one: after the pass,
nothing told the operator that references remained.

The scan runs over the proposed text, so an occurrence the rewrite already
edited is gone and only genuine survivors are reported. A line the reader has
acknowledged with ``<!-- lading: no-bump -->`` is skipped; see
:mod:`lading.commands.bump_docs_markers`.

Examples
--------
>>> from lading.commands.bump_docs_references import remaining_references
>>> text = "Docs for v1.0.0.\nNow at 2.0.0.\n"
>>> [(ref.line, ref.version) for ref in remaining_references(text, ("1.0.0",))]
[(1, '1.0.0')]
"""

import collections.abc as cabc
import dataclasses as dc
import re
import typing as typ

from lading.commands.bump_docs_markers import exempt_line_numbers
from lading.utils.text import source_lines

if typ.TYPE_CHECKING:  # pragma: no cover - typing helpers only
    from markdown_it.token import Token

__all__ = ["LineReference", "remaining_references"]

# A version is matched as a whole token. The look-behind refuses to start in the
# middle of a longer version or word (``11.0.0``, ``x1.0.0``). The look-ahead
# admits sentence punctuation after the token but refuses a digit, letter, or
# underscore (``1.0.01``), a pre-release or build-metadata extension
# (``1.0.0-rc1``), and a fourth numeric component (``1.0.0.1``), because each
# names a different release.
_LEADING_GUARD = r"(?<![0-9A-Za-z_+.-])"
_TRAILING_GUARD = r"(?![0-9A-Za-z_]|[-+][0-9A-Za-z]|\.\d)"


@dc.dataclass(frozen=True, slots=True)
class LineReference:
    """One surviving reference to a previous version.

    Attributes
    ----------
    line : int
        1-based line number in the proposed documentation text.
    version : str
        The previous version the line names, without any ``v`` prefix.
    """

    line: int
    version: str


def _version_pattern(version: str) -> re.Pattern[str]:
    """Return the whole-token matcher for ``version``.

    Returns
    -------
    re.Pattern[str]
        A pattern matching the bare or ``v``-prefixed version, from either case,
        without accepting a longer token that merely contains it.
    """
    return re.compile(f"{_LEADING_GUARD}[vV]?{re.escape(version)}{_TRAILING_GUARD}")


def remaining_references(
    markdown_text: str,
    previous_versions: cabc.Iterable[str],
    tokens: cabc.Sequence[Token] | None = None,
) -> tuple[LineReference, ...]:
    r"""Return the surviving references to ``previous_versions``.

    Parameters
    ----------
    markdown_text
        The proposed documentation text, after the rewrite.
    previous_versions
        Version strings to look for. An empty string is ignored because it
        would match every position.
    tokens
        The document's MarkdownIt tokens, when the caller already parsed it.
        Supplying them avoids a second parse of the same text.

    Returns
    -------
    tuple[LineReference, ...]
        One reference per matching line and version, sorted by line and then
        version. Lines acknowledged with the ``no-bump`` marker are omitted.

    Examples
    --------
    >>> text = "```yaml\nexpected-version: 1.0.0\n```\n"
    >>> remaining_references(text, ("1.0.0",))
    (LineReference(line=2, version='1.0.0'),)
    """
    versions = sorted({version for version in previous_versions if version})
    patterns = tuple((version, _version_pattern(version)) for version in versions)
    exempt = exempt_line_numbers(markdown_text, tokens)
    references: list[LineReference] = []
    for index, line in enumerate(source_lines(markdown_text)):
        if index in exempt:
            continue
        references.extend(
            LineReference(line=index + 1, version=version)
            for version, pattern in patterns
            if pattern.search(line) is not None
        )
    return tuple(references)
