"""Acceptance tests for #632 (epic_runner.py finish: link, summary, drift, web check)."""

import json
from pathlib import Path

import epic_runner
import epic_state
import pytest
from epic_runner import Deps

CTX = ".context/epic-pickup"
MARKER = Path(CTX) / "epic-621.web-check"
URLS = {631: "https://github.com/o/r/pull/631", 632: "https://github.com/o/r/pull/632"}


class Fake:
    def __init__(self):
        self.states = {}
        self.extensions = "github/gh-stack\n"
        self.link_error = None
        self.current = "start-branch"
        self.calls = []
        self.token = "PASS"
        self.web_calls = 0

    def shell(self, cmd):
        self.calls.append(cmd)
        if cmd[:3] == ["gh", "pr", "view"]:
            return self.states.get(cmd[3], "OPEN") + "\n"
        if cmd[:3] == ["gh", "extension", "list"]:
            return self.extensions
        if cmd[:3] == ["gh", "stack", "link"] and self.link_error:
            raise RuntimeError(self.link_error)
        if cmd[:3] == ["gh", "issue", "view"]:
            return "Web check: #900\n"
        if cmd[:3] == ["git", "rev-parse", "--abbrev-ref"]:
            return self.current + "\n"
        if cmd[:2] == ["git", "checkout"]:
            self.current = cmd[-1]
        return ""

    def web_check(self, task, table, scripts_dir):
        self.web_calls += 1
        table.write_text("| step | result |\n")
        if isinstance(self.token, Exception):
            raise self.token
        return self.token

    def linked(self):
        return [c for c in self.calls if c[:3] == ["gh", "stack", "link"]]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scripts = tmp_path / "tp/1.0/scripts"
    scripts.mkdir(parents=True)
    (scripts / "pickup_runner.py").write_text("p.add_argument('--new')\n")
    skill = tmp_path / ".claude/skills/web-check"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("x\n")
    return tmp_path


def finish(fake, order=(631, 632), urls=None, seed=True):
    urls = urls or URLS
    Path("plan.json").write_text(
        json.dumps({"epic": 621, "repo": "o/r", "order": list(order)})
    )
    if seed:
        epic_state.init(CTX, 621, list(order))
        for t in order:
            epic_state.mark_complete(CTX, 621, t, f"{t}-slug", urls[t])
    deps = Deps(
        run_shell=fake.shell,
        drift_run=lambda cmd: (0, ""),
        web_check=fake.web_check,
        skill_glob=str(Path.cwd() / "tp/*/skills/ticket-pickup/SKILL.md"),
    )
    (Path.cwd() / "tp/1.0/skills/ticket-pickup").mkdir(parents=True, exist_ok=True)
    (Path.cwd() / "tp/1.0/skills/ticket-pickup/SKILL.md").write_text("--base <ref>\n")
    return epic_runner.run(
        "plan.json", node_timeout=None, session_limit=25, weekly_limit=5, deps=deps
    )


def test_single_pr_skips_link(env):
    # single PR (`skipped — single PR`)
    fake = Fake()
    result, code = finish(fake, order=(631,))
    assert code == 0
    assert result["stack_link"] == "Stack link: skipped — single PR"
    assert fake.linked() == []


def test_extension_missing_skips_link(env):
    # extension missing
    fake = Fake()
    fake.extensions = ""
    result, code = finish(fake)
    assert code == 0
    assert "extension missing" in result["stack_link"]
    assert fake.linked() == []


def test_closed_pr_skips_link(env):
    # one PR closed
    fake = Fake()
    fake.states[URLS[632]] = "CLOSED"
    result, code = finish(fake)
    assert code == 0
    assert "only 1/2 PRs are open" in result["stack_link"]
    assert fake.linked() == []


def test_invalid_url_skips_link(env):
    # an invalid URL
    fake = Fake()
    bad = {631: URLS[631], 632: "https://evil.example/x; rm -rf /"}
    result, code = finish(fake, urls=bad)
    assert code == 0
    assert "invalid PR URL" in result["stack_link"]
    assert fake.linked() == []


def test_link_failure_does_not_halt(env):
    # a link failure that doesn't halt
    fake = Fake()
    fake.link_error = "gh exit 9"
    result, code = finish(fake)
    assert (result["status"], code) == ("done", 0)
    assert result["stack_link"].startswith("Stack link: skipped")
    assert Path(result["summary"]).exists()


def test_happy_path_links(env):
    # supports the link-failure contrast: all open and extension present links
    fake = Fake()
    result, code = finish(fake)
    assert (result["stack_link"], code) == ("Stack link: linked", 0)
    assert fake.linked()


@pytest.mark.parametrize(
    "token, marker",
    [("PASS", True), ("FAIL", False), (RuntimeError("boom"), False)],
)
def test_web_check_marker(env, token, marker):
    # web check `PASS` writes the marker while `FAIL` and an error write none
    fake = Fake()
    fake.token = token
    result, code = finish(fake)
    assert (result["status"], code) == ("done", 0)
    assert MARKER.exists() is marker


@pytest.mark.parametrize("token", ["PASS", "FAIL", RuntimeError("boom")])
def test_starting_ref_restored(env, token):
    # the starting ref is restored on every path
    fake = Fake()
    fake.token = token
    finish(fake)
    assert fake.web_calls == 1
    assert fake.current == "start-branch"


def test_resume_reruns_finish_idempotently(env):
    # resume after a crash re-runs the finish idempotently
    fake = Fake()
    first, code1 = finish(fake)
    summary = Path(first["summary"]).read_text()
    state = epic_state.load(CTX, 621)
    state["runner"] = {"state": "running"}
    epic_state.save(CTX, 621, state)
    second, code2 = finish(fake, seed=False)
    assert (code1, code2) == (0, 0)
    assert second["status"] == "done"
    assert Path(second["summary"]).read_text() == summary
    assert fake.web_calls == 1
