"""Integration tests for the release-provenance check against real Git.

Issue #379: these tests exercise the Git adapter and the provenance policy
through the real subprocess runner, a real repository, and a bare file remote
named ``origin``. Mocked ``ls-remote`` output cannot show that a *lightweight*
tag and an *annotated* tag are reported differently, or that an exact pattern
plus its peeled form is what makes the remote's commit OID visible.
"""

import dataclasses as dc
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from lading import config as config_module
from lading.commands import publish_provenance, publish_provenance_manifest
from lading.commands.publish_errors import PublishProvenanceError
from lading.commands.publish_provenance_repository import (
    CargoReleaseProvenanceRepository,
)
from lading.runtime import subprocess_runner
from lading.workspace import WorkspaceCrate, WorkspaceGraph

pytestmark = pytest.mark.timeout(60)

_GIT = shutil.which("git") or "/usr/bin/git"
TAG = "v0.1.0"


@dc.dataclass(frozen=True, slots=True)
class _Repository:
    """A work repository, its isolated home, and a bound provenance adapter."""

    work: Path
    home: Path
    adapter: CargoReleaseProvenanceRepository

    def git(self, *arguments: str) -> str:
        """Run Git in the work repository and return its stdout."""
        return _git(self.work, *arguments, home=self.home)


def _git_env(home: Path) -> dict[str, str]:
    """Return a Git environment isolated from the operator's configuration."""
    git_directory = str(Path(_GIT).parent)
    return {
        # The adapter invokes the bare name ``git``, so the directory the
        # fixture discovered must be on PATH as well as the usual fallbacks.
        "PATH": os.pathsep.join((git_directory, "/usr/bin", "/bin")),
        "HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": "lading",
        "GIT_AUTHOR_EMAIL": "lading@example.com",
        "GIT_COMMITTER_NAME": "lading",
        "GIT_COMMITTER_EMAIL": "lading@example.com",
        "GIT_TERMINAL_PROMPT": "0",
    }


def _git(repo: Path, *arguments: str, home: Path) -> str:
    """Run ``git`` in ``repo`` with ``home`` as the only configuration source."""
    # ruff: ignore[subprocess-without-shell-equals-true] - fixed argv, fixture setup
    completed = subprocess.run(
        (_GIT, *arguments),
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        env=_git_env(home),
    )
    return completed.stdout


def _repository(tmp_path: Path) -> _Repository:
    """Create a work repository pushed to a bare file remote named ``origin``."""
    home = tmp_path / "home"
    home.mkdir()
    remote = tmp_path / "origin.git"
    work = tmp_path / "work"
    work.mkdir()
    _git(tmp_path, "init", "--quiet", "--bare", str(remote), home=home)
    _git(work, "init", "--quiet", home=home)
    (work / "Cargo.toml").write_text(
        '[workspace.package]\nversion = "0.1.0"\n', encoding="utf-8"
    )
    _git(work, "add", "Cargo.toml", home=home)
    _git(work, "commit", "--quiet", "-m", "initial", home=home)
    _git(work, "remote", "add", "origin", str(remote), home=home)
    _git(work, "push", "--quiet", "origin", "HEAD:refs/heads/main", home=home)
    adapter = CargoReleaseProvenanceRepository(
        runner=subprocess_runner, workspace_root=work, env=_git_env(home)
    )
    return _Repository(work=work, home=home, adapter=adapter)


def _workspace(root: Path) -> WorkspaceGraph:
    """Return a one-crate workspace graph carrying the release version."""
    crate = WorkspaceCrate(
        name="alpha",
        version="0.1.0",
        manifest_path=root / "Cargo.toml",
        root_path=root,
        publish=True,
        readme_is_workspace=False,
        dependencies=(),
    )
    return WorkspaceGraph(workspace_root=root, crates=(crate,))


def _configuration(remote: str = "origin") -> config_module.LadingConfig:
    """Return a configuration requiring release provenance on ``remote``."""
    return config_module.LadingConfig(
        publish=config_module.PublishConfig(
            strip_patches="all",
            provenance=config_module.ProvenanceConfig(require_tag=True, remote=remote),
        )
    )


def _verify(repository: _Repository, *, remote: str = "origin") -> None:
    """Run the tag-side provenance policy against the real repository."""
    release = publish_provenance.verify_release_provenance(
        repository.work,
        _configuration(remote),
        version_source=publish_provenance_manifest.CargoManifestVersionSource(
            repository.work
        ),
        repository=repository.adapter,
    )
    publish_provenance.verify_crate_versions(
        _workspace(repository.work), _configuration(remote), release.version
    )


def test_lightweight_tag_at_head_is_verified(tmp_path: Path) -> None:
    """A pushed lightweight tag names the ``HEAD`` commit on the remote."""
    repository = _repository(tmp_path)
    head = repository.adapter.head_commit()
    repository.git("tag", TAG)
    repository.git("push", "--quiet", "origin", f"refs/tags/{TAG}")

    assert head is not None, "the work repository must have a commit at HEAD"
    assert repository.adapter.has_local_tag(TAG) is True, (
        "the local tag must be found by its exact ref name"
    )
    assert repository.adapter.remote_tag_oid("origin", TAG) == head, (
        "a lightweight tag's remote OID must be the tagged commit"
    )
    _verify(repository)


def test_annotated_tag_at_head_is_verified(tmp_path: Path) -> None:
    """An annotated tag's peeled remote OID is the commit it names."""
    repository = _repository(tmp_path)
    head = repository.adapter.head_commit()
    repository.git("tag", "--annotate", TAG, "--message", "release")
    repository.git("push", "--quiet", "origin", f"refs/tags/{TAG}")

    assert head is not None, "the work repository must have a commit at HEAD"
    annotated_oid = repository.git("rev-parse", f"refs/tags/{TAG}").strip()
    assert annotated_oid != head, "an annotated tag must point at a tag object"
    assert repository.adapter.remote_tag_oid("origin", TAG) == head, (
        "the peeled remote OID must be the tagged commit, not the tag object"
    )
    _verify(repository)


def test_nested_annotated_tag_at_head_is_verified(tmp_path: Path) -> None:
    """A tag of a tag peels through to the same commit on the remote."""
    repository = _repository(tmp_path)
    head = repository.adapter.head_commit()
    repository.git("tag", "--annotate", "inner", "--message", "inner")
    repository.git("tag", "--annotate", TAG, "--message", "outer", "inner")
    repository.git("push", "--quiet", "origin", "refs/tags/inner", f"refs/tags/{TAG}")

    assert head is not None, "the work repository must have a commit at HEAD"
    assert repository.adapter.remote_tag_oid("origin", TAG) == head, (
        "a nested tag must peel through to the tagged commit"
    )
    _verify(repository)


def test_path_shaped_remote_is_refused_even_when_it_has_the_tag(
    tmp_path: Path,
) -> None:
    """A repository path that carries the tag is not a configured remote."""
    repository = _repository(tmp_path)
    head = repository.adapter.head_commit()
    repository.git("tag", TAG)
    repository.git("push", "--quiet", "origin", f"refs/tags/{TAG}")
    mirror = repository.work / "mirror.git"
    _git(tmp_path, "init", "--quiet", "--bare", str(mirror), home=repository.home)
    repository.git("push", "--quiet", str(mirror), f"refs/tags/{TAG}")

    assert head is not None, "the work repository must have a commit at HEAD"
    assert repository.adapter.is_configured_remote("mirror.git") is False, (
        "a path is not a configured remote name"
    )
    with pytest.raises(PublishProvenanceError, match="is not a remote configured"):
        _verify(repository, remote="mirror.git")


def test_inherited_repository_location_does_not_redirect_the_probe(
    tmp_path: Path,
) -> None:
    """An inherited ``GIT_DIR`` must not substitute another repository's evidence."""
    repository = _repository(tmp_path)
    head = repository.adapter.head_commit()
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "--quiet", home=repository.home)
    (other / "marker").write_text("other\n", encoding="utf-8")
    _git(other, "add", "marker", home=repository.home)
    _git(other, "commit", "--quiet", "-m", "other", home=repository.home)
    other_head = _git(other, "rev-parse", "HEAD", home=repository.home).strip()
    env = dict(_git_env(repository.home))
    env["GIT_DIR"] = str(other / ".git")
    env["GIT_WORK_TREE"] = str(other)
    redirected = CargoReleaseProvenanceRepository(
        runner=subprocess_runner, workspace_root=repository.work, env=env
    )

    resolved = redirected.head_commit()

    assert head is not None, "the work repository must have a commit at HEAD"
    assert other_head != head, "the two repositories must differ"
    assert resolved == head, "the probe must inspect the workspace repository"


def test_unpushed_tag_is_refused_as_absent_from_the_remote(tmp_path: Path) -> None:
    """A tag that exists only locally cannot prove public provenance."""
    repository = _repository(tmp_path)
    repository.git("tag", TAG)

    assert repository.adapter.has_local_tag(TAG) is True, (
        "the tag must exist locally for this case to be meaningful"
    )
    assert repository.adapter.remote_tag_oid("origin", TAG) is None, (
        "an unpushed tag must be absent from the remote"
    )
    with pytest.raises(PublishProvenanceError, match="was not found on remote"):
        _verify(repository)


def test_tag_moved_away_from_head_is_refused(tmp_path: Path) -> None:
    """A tag left behind by a later commit does not prove the published tree."""
    repository = _repository(tmp_path)
    repository.git("tag", TAG)
    repository.git("push", "--quiet", "origin", f"refs/tags/{TAG}")
    repository.git("commit", "--quiet", "--allow-empty", "-m", "later")

    with pytest.raises(PublishProvenanceError, match="points at"):
        _verify(repository)


def test_remote_tag_pointing_elsewhere_is_refused(tmp_path: Path) -> None:
    """Moving the local tag without pushing it is refused, naming both commits."""
    repository = _repository(tmp_path)
    repository.git("tag", TAG)
    repository.git("push", "--quiet", "origin", f"refs/tags/{TAG}")
    repository.git("commit", "--quiet", "--allow-empty", "-m", "later")
    repository.git("tag", "--force", TAG)
    head = repository.adapter.head_commit()
    remote = repository.adapter.remote_tag_oid("origin", TAG)

    assert head is not None, "the moved tag must name a commit"
    assert remote is not None, "the remote still carries the original tag"
    assert remote != head, "the two tags must name different commits"
    with pytest.raises(PublishProvenanceError, match=f"names commit {remote}"):
        _verify(repository)
