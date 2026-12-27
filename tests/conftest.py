"""Make the tests independent of the machine they run on.

Set at import, before any test module imports typer, which reads its variables only once.
"""

from __future__ import annotations

import os

# The git store commits as whoever runs it. CI and cloud machines have no git identity, and
# the owner's own git settings (signing, hooks) must not affect the tests.
os.environ.update(
    GIT_AUTHOR_NAME="netexplore tests",
    GIT_AUTHOR_EMAIL="tests@example.invalid",
    GIT_COMMITTER_NAME="netexplore tests",
    GIT_COMMITTER_EMAIL="tests@example.invalid",
    GIT_CONFIG_GLOBAL=os.devnull,
    GIT_CONFIG_SYSTEM=os.devnull,
)

# Any of these makes typer colour its help text, which splits option names with escape codes.
for name in ("GITHUB_ACTIONS", "FORCE_COLOR", "PY_COLORS"):
    os.environ.pop(name, None)
