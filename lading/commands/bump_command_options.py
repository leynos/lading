"""Cargo options that consume the following command-line token.

The command rewriter must not mistake an option's value for a positional crate
specification. These sets are transcribed from ``cargo add --help``, ``cargo
install --help``, and ``cargo binstall --help``. ``--version`` and ``--vers``
are handled separately because their value may be rewritten. An option with an
attached value (``--opt=value``) is one token and is therefore never mistaken
for a positional.
"""

import typing as typ

__all__ = ["VALUE_OPTIONS"]

VALUE_OPTIONS: typ.Final[dict[str, frozenset[str]]] = {
    "add": frozenset({
        "--base",
        "--branch",
        "--color",
        "--config",
        "--features",
        "-F",
        "--git",
        "--manifest-path",
        "-m",
        "--package",
        "-p",
        "--path",
        "--registry",
        "--rename",
        "--rev",
        "--tag",
        "--target",
        "-Z",
    }),
    "install": frozenset({
        "--bin",
        "--branch",
        "--color",
        "--config",
        "--example",
        "--features",
        "-F",
        "--git",
        "--index",
        "-j",
        "--jobs",
        "--manifest-path",
        "-m",
        "--message-format",
        "--path",
        "--profile",
        "--registry",
        "--rev",
        "--root",
        "--tag",
        "--target",
        "--target-dir",
        "-Z",
    }),
    "binstall": frozenset({
        "--bin",
        "--bin-dir",
        "--branch",
        "--color",
        "--config",
        "--disable-strategies",
        "--features",
        "-F",
        "--git",
        "--github-token",
        "--index",
        "--install-path",
        "--log-level",
        "--manifest-path",
        "--maximum-resolution-timeout",
        "--min-tls-version",
        "--pkg-fmt",
        "--pkg-url",
        "--rate-limit",
        "--registry",
        "--rev",
        "--root",
        "--root-certificates",
        "--settings",
        "--strategies",
        "--tag",
        "--target",
        "--targets",
        "-Z",
    }),
}
