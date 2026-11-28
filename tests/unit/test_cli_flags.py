"""Unit tests for ``lading.cli`` publish flag forwarding.

Covers the nullable publish flags the CLI resolves:
``--allow-unpublished-workspace-deps`` and
``--sccache-stats``/``--sccache-stats-json``. The ``bump`` flags are covered by
``test_cli_bump_flags``.
"""

import dataclasses as dc
import typing as typ
from pathlib import Path

import pytest

from lading import cli
from tests.helpers.cli_workspace import make_workspace
