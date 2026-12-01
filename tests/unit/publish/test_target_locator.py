"""Unit tests for :class:`~lading.commands.publish_target_dir.CargoTargetLocator`."""

import json
import typing as typ
from pathlib import Path

import pytest

from lading.commands.publish_errors import ArchiveUnavailableError
from lading.commands.publish_target_dir import (
    CargoOutputDirectories,
    CargoTargetLocator,
    select_fresh_archive,
)
from lading.utils.secret_scope import use_secrets

if typ.TYPE_CHECKING:
    import collections.abc as cabc


class _Cargo:
    """A runner double answering ``cargo metadata`` and counting its calls."""

    def __init__(self, stdout: str = "", exit_code: int = 0) -> None:
        """Answer every call with ``stdout`` unless it is the default."""
        self.stdout = stdout
        self.exit_code = exit_code
        self.cwds: list[Path | None] = []

    def __call__(
        self,
        command: cabc.Sequence[str],
        *,
        cwd: Path | None = None,
        env: cabc.Mapping[str, str] | None = None,
        echo_stdout: bool = True,
    ) -> tuple[int, str, str]:
        """Record the directory, never echo, and answer."""
        del command, env
        assert echo_stdout is False, "the metadata document must not be echoed"
        self.cwds.append(cwd)
        target = {"target_directory": f"/targets/{cwd.name if cwd else 'none'}"}
        return self.exit_code, self.stdout or json.dumps(target), "stderr text"


def test_each_crate_root_is_asked_once_and_remembered() -> None:
    """The lookup is cached per root, and roots do not share answers."""
    cargo = _Cargo()
    locator = CargoTargetLocator(cargo)

    first = locator.load_and_cache(Path("/ws/alpha"))
    again = locator.load_and_cache(Path("/ws/alpha"))
    other = locator.load_and_cache(Path("/ws/beta"))

    assert (
        first
        == again
        == CargoOutputDirectories(Path("/targets/alpha"), Path("/targets/alpha"))
    ), "the same root gives one answer, and absent build_directory falls back to target"
    assert other.target == Path("/targets/beta"), "another root has its own target"
    assert cargo.cwds == [Path("/ws/alpha"), Path("/ws/beta")], "one call per root"


@pytest.mark.parametrize(
    "stdout",
    ["not json", "{}", "[]", '{"target_directory": 3}'],
    ids=["not_json", "no_key", "not_object", "not_a_path"],
)
def test_unusable_cargo_metadata_is_reported(stdout: str) -> None:
    """A target directory that cannot be read stops the run with a reason."""
    locator = CargoTargetLocator(_Cargo(stdout))

    with pytest.raises(ArchiveUnavailableError, match="target directory"):
        locator.load_and_cache(Path("/ws/alpha"))


def test_multiple_fresh_publish_candidates_are_ambiguous(tmp_path: Path) -> None:
    """Fresh files in both layouts cannot establish which one Cargo sent."""
    directories = CargoOutputDirectories(
        tmp_path / "artifacts", tmp_path / "intermediates"
    )
    paths = directories.archive_paths("alpha-0.1.0.crate", publishing=True)
    before = tuple((path, None) for path in paths)
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test archive")

    with pytest.raises(ArchiveUnavailableError, match="multiple possible archives"):
        select_fresh_archive(before)


def test_locator_uses_the_supplied_redaction_outside_ambient_scope() -> None:
    """The adapter formats diagnostics with its explicit dependency."""
    output = "  illustrative phrase  "
    locator = CargoTargetLocator(
        _Cargo(exit_code=101, stdout="{}"), lambda _text: output
    )
    with (
        use_secrets(("illustrative phrase",)),
        pytest.raises(ArchiveUnavailableError) as failed,
    ):
        locator.load_and_cache(Path("/ws/sample"))

    assert str(failed.value).endswith("illustrative phrase"), (
        "only the supplied transform should determine the adapter's message"
    )


def test_failed_metadata_with_valid_output_cannot_supply_directories() -> None:
    """A valid document only counts when Cargo reports success."""
    crate = Path("/ws/alpha")
    cargo = _Cargo(exit_code=101)
    locator = CargoTargetLocator(cargo)

    with pytest.raises(ArchiveUnavailableError, match="cargo metadata exited 101"):
        locator.load_and_cache(crate)

    cargo.exit_code = 0
    assert locator.load_and_cache(crate).target == Path("/targets/alpha"), (
        "a failed answer must not be cached"
    )
