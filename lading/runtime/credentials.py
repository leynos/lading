r"""Read registry token values from Cargo's credentials file.

``cargo login`` stores tokens in ``$CARGO_HOME/credentials.toml`` (or the legacy
extensionless ``credentials``) under ``registry.token`` for crates.io and
``registries.<name>.token`` for others. Cargo sends them without lading
seeing them, but a build script or a failing command can still print one, so
the entry point adds them to the values it hides from subprocess output.

The reader returns both the known tokens and any file failures. Callers can
report a failure after combining the known tokens with values they already
have. A failure names the path and exception type without retaining the file
contents. Credentials a Cargo provider fetches on demand never pass through
lading, so they cannot be found here.

Examples
--------
>>> import tempfile
>>> from pathlib import Path
>>> with tempfile.TemporaryDirectory() as directory:
...     home = Path(directory)
...     _ = (home / "credentials.toml").write_text(
...         '[registry]\ntoken = "abc"\n[registries.x]\ntoken = "def"\n',
...         encoding="utf-8",
...     )
...     read_credential_files(home).tokens
('abc', 'def')
"""

import collections.abc as cabc
import dataclasses as dc
import logging
import stat
import tomllib
from pathlib import Path

from lading.toml_coerce import optional_string_field
from lading.utils.redaction import ordered_secrets, redact_text

LOGGER = logging.getLogger(__name__)
_CREDENTIAL_FILES = ("credentials", "credentials.toml")


def _token_of(table: object) -> str:
    """Return ``table``'s ``token`` string, or ``""`` when it has none."""
    return optional_string_field(table, "token") or ""


def _tokens_in(document: cabc.Mapping[str, object]) -> list[str]:
    """Return every ``registry.token`` and ``registries.<name>.token`` value."""
    tables: list[object] = [document.get("registry")]
    registries = document.get("registries")
    if isinstance(registries, cabc.Mapping):
        tables.extend(registries.values())
    return [token for table in tables if (token := _token_of(table))]


@dc.dataclass(frozen=True, slots=True)
class CredentialFileFailure:
    """A failed credential-file read without exception text or file contents."""

    path: Path = dc.field(repr=False)
    error_type: str


@dc.dataclass(frozen=True, slots=True)
class CredentialFileRead:
    """Tokens collected from readable files and failures encountered."""

    tokens: tuple[str, ...] = dc.field(repr=False)
    failures: tuple[CredentialFileFailure, ...] = ()


def read_credential_files(
    cargo_home: Path | tuple[Path, ...] | None,
) -> CredentialFileRead:
    """Read the applicable Cargo credential files without logging.

    Parameters
    ----------
    cargo_home : Path | tuple[Path, ...] | None
        Cargo's home, candidate homes when older and current Cargo disagree,
        or ``None`` when no home is known.

    Returns
    -------
    CredentialFileRead
        Distinct tokens, longest first, and any unreadable or malformed files.
        Missing files are ignored.
    """
    homes = (cargo_home,) if isinstance(cargo_home, Path) else cargo_home or ()
    paths = (home / name for home in homes for name in _CREDENTIAL_FILES)
    values: set[str] = set()
    failures: list[CredentialFileFailure] = []
    for path in paths:
        try:
            # Cargo credentials should be regular files. In particular, a
            # direct read would block if a named pipe occupied the path.
            if not stat.S_ISREG(path.stat().st_mode):
                failures.append(CredentialFileFailure(path, "NotRegularFile"))
                continue
            document = tomllib.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            failures.append(CredentialFileFailure(path, type(exc).__name__))
            continue
        values.update(_tokens_in(document))
    return CredentialFileRead(ordered_secrets(values), tuple(failures))


def warn_about_credential_files(
    failures: cabc.Iterable[CredentialFileFailure], *, secrets: cabc.Sequence[str]
) -> None:
    """Report file failures once the caller has assembled its redaction set."""
    for failure in failures:
        LOGGER.warning(
            "Ignoring unreadable Cargo credentials file %s (%s)",
            redact_text(str(failure.path), secrets),
            failure.error_type,
        )
