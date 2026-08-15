import json
import subprocess
from unittest.mock import MagicMock, patch

from ci_status import get_ci_status


class TestGetCiStatus:
    @patch("ci_status.subprocess.run")
    def test_returns_only_failing_checks(self, mock_run):
        checks = [
            {
                "name": "lint",
                "state": "SUCCESS",
                "link": "l1",
                "description": "",
                "bucket": "pass",
            },
            {
                "name": "test",
                "state": "FAILURE",
                "link": "l2",
                "description": "2 failed",
                "bucket": "fail",
            },
        ]
        mock_run.return_value = MagicMock(returncode=0, stdout=json.dumps(checks))
        result = get_ci_status(repo_root="/repo")
        assert result == [
            {
                "name": "test",
                "state": "FAILURE",
                "link": "l2",
                "description": "2 failed",
            }
        ]

    @patch("ci_status.subprocess.run")
    def test_all_passing_returns_empty_list(self, mock_run):
        checks = [
            {
                "name": "lint",
                "state": "SUCCESS",
                "link": "l1",
                "description": "",
                "bucket": "pass",
            }
        ]
        mock_run.return_value = MagicMock(returncode=0, stdout=json.dumps(checks))
        assert get_ci_status(repo_root="/repo") == []

    @patch("ci_status.subprocess.run")
    def test_no_open_pr_returns_none(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="")
        assert get_ci_status(repo_root="/repo") is None

    @patch("ci_status.subprocess.run")
    def test_gh_not_installed_returns_none(self, mock_run):
        mock_run.side_effect = FileNotFoundError()
        assert get_ci_status(repo_root="/repo") is None

    @patch("ci_status.subprocess.run")
    def test_timeout_returns_none(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="gh", timeout=10)
        assert get_ci_status(repo_root="/repo") is None

    @patch("ci_status.subprocess.run")
    def test_invalid_json_returns_none(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="not json")
        assert get_ci_status(repo_root="/repo") is None

    @patch("ci_status.subprocess.run")
    def test_non_list_json_returns_none(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0, stdout=json.dumps({"not": "a list"})
        )
        assert get_ci_status(repo_root="/repo") is None

    @patch("ci_status.subprocess.run")
    def test_old_gh_version_logs_distinguishable_warning(self, mock_run, caplog):
        mock_run.return_value = MagicMock(
            returncode=1, stdout="", stderr="unknown flag: --json"
        )
        with caplog.at_level("WARNING"):
            result = get_ci_status(repo_root="/repo")
        assert result is None
        assert "gh" in caplog.text and "--json" in caplog.text

    @patch("ci_status.subprocess.run")
    def test_no_open_pr_does_not_log_warning(self, mock_run, caplog):
        mock_run.return_value = MagicMock(
            returncode=1, stdout="", stderr="no pull requests found"
        )
        with caplog.at_level("WARNING"):
            result = get_ci_status(repo_root="/repo")
        assert result is None
        assert caplog.text == ""
