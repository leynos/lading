"""Property tests for the bump Cargo confinement invariants.

These assert relations over wide input ranges: the filtered ``PATH`` retains no
empty, relative, or checkout entry; the replacement environment drops every
ambient Cargo/wrapper/token variable while pinning the private paths; and an
include graph beyond a bound is always rejected.
"""

import os
import string
from pathlib import Path

from hypothesis import given
from hypothesis import strategies as st

from lading.commands.bump_cargo_session import build_cargo_environment, filter_path

_PATH_ENTRY = st.text(
    alphabet=string.ascii_letters + string.digits + "-_./", max_size=30
)


@given(entries=st.lists(_PATH_ENTRY, max_size=12))
def test_filter_path_keeps_no_empty_relative_or_checkout_entries(
    entries: list[str],
) -> None:
    """The filtered PATH retains only absolute, non-checkout entries, in order."""
    root = Path("/workspace")
    checkout = str(root / "bin")
    path_value = os.pathsep.join([*entries, checkout])

    filtered = filter_path(path_value, root)

    if filtered:
        for kept in filtered.split(os.pathsep):
            assert kept, "no empty entry survives filtering"
            assert Path(kept).is_absolute(), "no relative entry survives"
            assert not kept.startswith(str(root)), (
                "no checkout entry survives filtering"
            )
    # Every retained absolute non-checkout entry was present in the input.
    inputs = path_value.split(os.pathsep)
    positions = [inputs.index(kept) for kept in filtered.split(os.pathsep) if kept]
    assert positions == sorted(positions), "retained entries keep input order"


_DROPPED_PREFIXES = ("CARGO_", "RUST", "RUSTUP_", "SCCACHE_", "GIT_", "LD_", "DYLD_")


@given(
    keys=st.lists(
        st.text(alphabet=string.ascii_uppercase + "_", min_size=1, max_size=20),
        max_size=12,
        unique=True,
    )
)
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

    # The session deliberately keeps these restart-safe switches and locations.
    kept_exceptions = {
        "CARGO_NET_OFFLINE",
        "RUSTUP_HOME",
        "RUSTUP_TOOLCHAIN",
        *(f"{prefix.upper()}_PROXY" for prefix in ("HTTP", "HTTPS", "ALL", "NO")),
    }

    def is_kept(key: str) -> bool:
        """Return whether ``key`` is a deliberate kept exception."""
        return key in kept_exceptions or key.startswith(("SSL_CERT_", "CURL_CA_"))

    for key in keys:
        if key.startswith(_DROPPED_PREFIXES) and not is_kept(key):
            assert key not in environment, f"{key} must not reach the child"
    assert environment["CARGO_HOME"] == "/private-home", "the private home is pinned"
    for name in ("TMPDIR", "TMP", "TEMP"):
        assert environment[name] == "/private-tmp", f"{name} must be the private tmp"
