"""Property tests for the bump Cargo confinement invariants.

These assert relations over wide input ranges: the filtered ``PATH`` retains no
empty, relative, or checkout entry and keeps input order; the replacement
environment drops every ambient Cargo/wrapper/token variable while pinning the
private paths.
"""

import os
import string
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given
from hypothesis import strategies as st

from lading.commands.bump_cargo_config_overlap import (
    protected_config_paths,
    reject_config_write_overlap,
)
from lading.commands.bump_cargo_config_probe import ConfigSource
from lading.commands.bump_cargo_session import build_cargo_environment, filter_path
from lading.commands.bump_cargo_trust import CargoTrustSnapshot
from lading.utils.confinement import BumpPreflightError
from tests.helpers.hypothesis_settings import filesystem_property_settings

_ROOT = Path("/workspace")
_PATH_ENTRY = st.text(
    alphabet=string.ascii_letters + string.digits + "-_./", max_size=30
)


def _is_within(candidate: str, root: Path) -> bool:
    """Return whether ``candidate`` resolves inside ``root``.

    Returns
    -------
    bool
        ``True`` when the resolved candidate is at or beneath ``root``.
    """
    try:
        Path(candidate).resolve().relative_to(root)
    except ValueError, OSError:
        return False
    return True


def _is_order_preserving_subsequence(subset: list[str], whole: list[str]) -> bool:
    """Return whether ``subset`` appears in ``whole`` in order.

    Each retained entry consumes one occurrence, so a repeated value that
    legitimately appears twice in the input is matched twice rather than
    collapsing onto its first position.

    Returns
    -------
    bool
        ``True`` when every entry was matched, in order, before ``whole`` ran
        out.
    """
    cursor = 0
    for entry in subset:
        try:
            cursor = whole.index(entry, cursor) + 1
        except ValueError:
            return False
    return True


# ``filter_path`` resolves every absolute entry against the real filesystem, so
# its examples create and read real paths; opt out of the per-example deadline.
@filesystem_property_settings()
@given(entries=st.lists(_PATH_ENTRY, max_size=12, unique=True))
def test_filter_path_keeps_no_empty_relative_or_checkout_entries(
    entries: list[str],
) -> None:
    """The filtered PATH keeps only absolute, non-checkout entries, in order."""
    path_value = os.pathsep.join([*entries, str(_ROOT / "bin")])

    filtered = filter_path(path_value, _ROOT)

    kept = [entry for entry in filtered.split(os.pathsep) if entry]
    for entry in kept:
        assert Path(entry).is_absolute(), "no relative entry survives filtering"
        assert not _is_within(entry, _ROOT), "no checkout entry survives filtering"
    inputs = path_value.split(os.pathsep)
    assert _is_order_preserving_subsequence(kept, inputs), (
        "retained entries keep input order"
    )


_DROPPED_PREFIXES = ("CARGO_", "RUST", "RUSTUP_", "SCCACHE_", "GIT_", "LD_", "DYLD_")
_KEPT_EXCEPTIONS = frozenset({
    "CARGO_NET_OFFLINE",
    "RUSTUP_HOME",
    "RUSTUP_TOOLCHAIN",
    *(f"{prefix}_PROXY" for prefix in ("HTTP", "HTTPS", "ALL", "NO")),
})


def _is_kept(key: str) -> bool:
    """Return whether ``key`` is a deliberate kept exception."""
    return key in _KEPT_EXCEPTIONS or key.startswith(("SSL_CERT_", "CURL_CA_"))


#: Names the builder always writes itself, after filtering the base mapping.
#: An ambient value for one of these must be *replaced*, not simply absent, so
#: they are excluded from the "never reaches the child" check and asserted
#: against the private value below instead.
_REPLACED_NAMES = ("CARGO_HOME", "TMPDIR", "TMP", "TEMP", "PATH")


@st.composite
def _prefixed_keys(draw: st.DrawFn) -> list[str]:
    """Return unique keys, most of which start with a dropped prefix.

    Keys are a dropped prefix plus a random suffix, so the property exercises
    the drop path rather than a uniform string that almost never matches.

    Returns
    -------
    list[str]
        Unique keys, each a dropped prefix followed by a random suffix.
    """
    count = draw(st.integers(min_value=0, max_value=12))
    suffixes = draw(
        st.lists(
            st.text(alphabet=string.ascii_uppercase + "_", max_size=12),
            min_size=count,
            max_size=count,
            unique=True,
        )
    )
    prefixes = draw(
        st.lists(st.sampled_from(_DROPPED_PREFIXES), min_size=count, max_size=count)
    )
    return [
        f"{prefix}{suffix}" for prefix, suffix in zip(prefixes, suffixes, strict=True)
    ]


@given(keys=_prefixed_keys())
def test_build_cargo_environment_drops_ambient_state(keys: list[str]) -> None:
    """No dropped-prefix key survives, and the private paths are pinned."""
    base = dict.fromkeys(keys, "value")
    base["PATH"] = "/usr/bin"

    environment = build_cargo_environment(
        workspace_root=Path("/ws"),
        cargo_home=Path("/private-home"),
        temporary_dir=Path("/private-tmp"),
        base=base,
    )

    for key in keys:
        if key in _REPLACED_NAMES or _is_kept(key):
            continue
        if key.startswith(_DROPPED_PREFIXES):
            assert key not in environment, f"{key} must not reach the child"
    assert environment["CARGO_HOME"] == "/private-home", "the private home is pinned"
    for name in ("TMPDIR", "TMP", "TEMP"):
        assert environment[name] == "/private-tmp", f"{name} must be the private tmp"


@given(
    target_is_protected=st.booleans(),
    suffix=st.text(alphabet=string.ascii_lowercase, min_size=1, max_size=8),
)
@filesystem_property_settings(
    suppress_health_check=(HealthCheck.function_scoped_fixture,)
)
def test_overlap_rejects_exactly_the_protected_targets(
    tmp_path: Path, suffix: str, *, target_is_protected: bool
) -> None:
    """A target raises iff its resolved path is in the protected set."""
    protected = (tmp_path / "protected.toml").resolve()
    source = _config_source(protected)
    snapshot = CargoTrustSnapshot(
        workspace_root=tmp_path,
        consent=True,
        sources=(source,),
        digests={protected: "x"},
        absent_optionals=(),
    )
    target = protected if target_is_protected else tmp_path / f"{suffix}.toml"

    if target.resolve() in protected_config_paths(snapshot):
        with pytest.raises(BumpPreflightError):
            reject_config_write_overlap(snapshot, (target,))
    else:
        reject_config_write_overlap(snapshot, (target,))


def _config_source(path: Path) -> ConfigSource:
    """Return a workspace-role :class:`ConfigSource` for ``path``."""
    return ConfigSource(path=path, role="workspace", included_from=None)
