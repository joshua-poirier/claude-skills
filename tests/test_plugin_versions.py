"""Release invariants: every plugin.json must version-bump on each release.

Regression guard for issue #168 — plugin.json versions were frozen at 0.1.0
while pyproject advanced to 1.36.0, so the version-pinned plugin cache never
refreshed and the adversarial-review IaC roster never reached installs.
"""

from __future__ import annotations

import functools
import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


@functools.cache  # safe: no test mutates pyproject.toml
def _pyproject() -> dict[str, Any]:
    try:
        return tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    except OSError as exc:
        pytest.fail(f"Cannot read pyproject.toml: {exc}")
    except tomllib.TOMLDecodeError as exc:
        pytest.fail(f"Cannot parse pyproject.toml: {exc}")


@functools.cache  # safe: no test mutates plugin.json files
def _plugin_json_paths() -> tuple[Path, ...]:
    # Intentionally matches only top-level plugins (<name>/.claude-plugin/plugin.json).
    # If a plugin is ever nested deeper, add it to version_variables and
    # update this glob.
    return tuple(sorted(REPO_ROOT.glob("*/.claude-plugin/plugin.json")))


def test_plugin_json_files_exist() -> None:
    paths = _plugin_json_paths()
    assert paths, "no plugin.json files found under */.claude-plugin/"


def test_every_plugin_version_matches_pyproject() -> None:
    pyproject = _pyproject()
    expected = pyproject.get("project", {}).get("version")
    assert expected is not None, "pyproject.toml missing [project].version"
    mismatches: list[str] = []
    for path in _plugin_json_paths():
        rel = path.relative_to(REPO_ROOT)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except OSError as exc:
            mismatches.append(f"{rel}: read error — {exc}")
            continue
        except json.JSONDecodeError as exc:
            mismatches.append(f"{rel}: malformed JSON — {exc}")
            continue
        if not isinstance(data, dict):
            mismatches.append(
                f"{rel}: JSON root is not an object (got {type(data).__name__})"
            )
            continue
        version = data.get("version")
        if version is None:
            mismatches.append(f'{rel}: missing "version" key')
            continue
        if version != expected:
            mismatches.append(f"{rel}: {version!r} != pyproject {expected!r}")
    assert not mismatches, "plugin.json version drift:\n" + "\n".join(mismatches)


def test_every_plugin_json_registered_in_version_variables() -> None:
    semrel = _pyproject().get("tool", {}).get("semantic_release")
    assert semrel is not None, "pyproject.toml missing [tool.semantic_release]"
    registered = {
        entry.split(":", 1)[0] for entry in semrel.get("version_variables", [])
    }
    missing: list[str] = []
    for path in _plugin_json_paths():
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel not in registered:
            missing.append(rel)
    assert not missing, (
        "plugin.json files missing from [tool.semantic_release].version_variables "
        "— they will NOT be version-bumped on release:\n" + "\n".join(missing)
    )


# Acceptance-criteria lock for #168: the adversarial-review IaC roster and the
# controller gating that dispatches the IaC reviewers must remain in the artifact.
ADV_AGENTS = REPO_ROOT / "adversarial-review" / "agents"
CONTROLLER_SKILL = (
    REPO_ROOT / "adversarial-review" / "skills" / "review-loop-controller" / "SKILL.md"
)


def test_iac_agents_present() -> None:
    if not ADV_AGENTS.is_dir():
        pytest.fail(f"ADV_AGENTS path does not exist: {ADV_AGENTS}")
    for name in ("reviewer-iac.md", "reviewer-iac-ci.md", "post-apply-generalist.md"):
        assert (ADV_AGENTS / name).is_file(), f"missing agent: {name}"


def test_controller_has_iac_gating() -> None:
    assert CONTROLLER_SKILL.is_file(), (
        f"controller skill file missing: {CONTROLLER_SKILL}"
    )
    text = CONTROLLER_SKILL.read_text(encoding="utf-8")
    for token in ("iac_detected", "iac_ci_detected"):
        assert token in text, f"controller missing gating token: {token}"
