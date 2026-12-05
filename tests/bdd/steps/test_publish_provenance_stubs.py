"""Git doubles for the release-provenance publish scenario.

They describe a tagged, pushed release whose remote probe reports the tag
missing, so the enabled live-publish scenario fails on the remote tag rather
than on any earlier step. They live apart from
:mod:`tests.bdd.steps.test_publish_infrastructure` so that command-stubbing
module stays within the repository's file-size ceiling, and they carry plain
``(exit code, stdout)`` pairs so this module imports nothing from it.
"""

PROVENANCE_TAG = "v0.1.0"
PROVENANCE_OID = "0" * 40

# Each value is ``(exit code, stdout)``. ``ls-remote`` reserves exit 2 for "the
# remote matched nothing".
PROVENANCE_GIT_RESPONSES: dict[tuple[str, ...], tuple[int, str]] = {
    ("git", "remote"): (0, "origin\n"),
    ("git", "config", "--get", "core.sshCommand"): (1, ""),
    ("git", "check-ref-format", f"refs/tags/{PROVENANCE_TAG}"): (0, ""),
    (
        "git",
        "for-each-ref",
        "--format=%(refname)",
        f"refs/tags/{PROVENANCE_TAG}",
    ): (0, f"refs/tags/{PROVENANCE_TAG}\n"),
    (
        "git",
        "rev-parse",
        "--verify",
        "--quiet",
        f"refs/tags/{PROVENANCE_TAG}^{{commit}}",
    ): (0, f"{PROVENANCE_OID}\n"),
    (
        "git",
        "rev-parse",
        "--verify",
        "--quiet",
        "HEAD^{commit}",
    ): (0, f"{PROVENANCE_OID}\n"),
    (
        "git",
        "-c",
        "http.lowSpeedLimit=1000",
        "-c",
        "http.lowSpeedTime=30",
        "ls-remote",
        "--exit-code",
        "--tags",
        "origin",
        f"refs/tags/{PROVENANCE_TAG}",
        f"refs/tags/{PROVENANCE_TAG}^{{}}",
    ): (2, ""),
}

__all__ = ["PROVENANCE_GIT_RESPONSES", "PROVENANCE_OID", "PROVENANCE_TAG"]
