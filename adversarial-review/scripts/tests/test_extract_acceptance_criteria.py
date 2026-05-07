import json
import subprocess  # nosec B404
from unittest.mock import MagicMock, patch

from extract_acceptance_criteria import (
    extract_linked_issue_number,
    fetch_issue_body,
    get_acceptance_criteria,
)


class TestExtractLinkedIssueNumber:
    """Test extraction of linked issue numbers from commit messages."""

    def test_extract_issue_closes_keyword(self):
        """Extract issue number with 'Closes' keyword."""
        commits = "Fix bug\n\nCloses #123"
        result = extract_linked_issue_number(commits)
        assert result == 123

    def test_extract_issue_fixes_keyword(self):
        """Extract issue number with 'Fixes' keyword."""
        commits = "Implement feature\n\nFixes #456"
        result = extract_linked_issue_number(commits)
        assert result == 456

    def test_extract_issue_refs_keyword(self):
        """Extract issue number with 'Refs' keyword."""
        commits = "Update docs\n\nRefs #789"
        result = extract_linked_issue_number(commits)
        assert result == 789

    def test_extract_issue_case_insensitive_lowercase(self):
        """Pattern matching is case-insensitive (lowercase)."""
        commits = "closes #111"
        result = extract_linked_issue_number(commits)
        assert result == 111

    def test_extract_issue_case_insensitive_mixed(self):
        """Pattern matching is case-insensitive (mixed case)."""
        commits = "CLOSES #222\nFIXES #333"
        result = extract_linked_issue_number(commits)
        assert result == 222  # First match wins

    def test_extract_issue_with_colon_and_space(self):
        """Handle 'Closes: #123' format with colon and space."""
        commits = "Fix issue\n\nCloses: #999"
        result = extract_linked_issue_number(commits)
        # Pattern expects whitespace not colon, so this won't match
        assert result is None

    def test_extract_issue_with_multiple_spaces(self):
        """Handle multiple spaces between keyword and hash."""
        commits = "Feature\n\nFixes  #444"
        result = extract_linked_issue_number(commits)
        assert result == 444

    def test_extract_issue_first_match_wins(self):
        """Return first match when multiple references exist."""
        commits = "Closes #100\n\nAlso Fixes #200\nRefs #300"
        result = extract_linked_issue_number(commits)
        assert result == 100

    def test_extract_issue_no_match_returns_none(self):
        """Return None when no issue reference found."""
        commits = "Just a regular commit message\nwith no issue reference"
        result = extract_linked_issue_number(commits)
        assert result is None

    def test_extract_issue_empty_string(self):
        """Return None for empty string."""
        result = extract_linked_issue_number("")
        assert result is None

    def test_extract_issue_none_input(self):
        """Handle None input gracefully."""
        result = extract_linked_issue_number(None)
        assert result is None


class TestFetchIssueBody:
    """Test fetching issue body via gh CLI."""

    @patch("subprocess.run")
    def test_fetch_issue_body_success(self, mock_run: MagicMock):
        """Successfully fetch issue body."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = json.dumps({"body": "Issue description"})
        mock_run.return_value = mock_result

        result = fetch_issue_body(123)
        assert result == "Issue description"
        mock_run.assert_called_once_with(
            ["gh", "issue", "view", "123", "--json", "body"],
            capture_output=True,
            text=True,
            timeout=5,
        )

    @patch("subprocess.run")
    def test_fetch_issue_body_gh_not_found(self, mock_run: MagicMock):
        """Return None when gh command not found."""
        mock_run.side_effect = FileNotFoundError()
        result = fetch_issue_body(123)
        assert result is None

    @patch("subprocess.run")
    def test_fetch_issue_body_non_zero_exit(self, mock_run: MagicMock):
        """Return None when gh returns non-zero exit code."""
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_run.return_value = mock_result

        result = fetch_issue_body(123)
        assert result is None

    @patch("subprocess.run")
    def test_fetch_issue_body_invalid_json(self, mock_run: MagicMock):
        """Return None when JSON response is invalid."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "invalid json"
        mock_run.return_value = mock_result

        result = fetch_issue_body(123)
        assert result is None

    @patch("subprocess.run")
    def test_fetch_issue_body_timeout(self, mock_run: MagicMock):
        """Return None when gh command times out."""
        mock_run.side_effect = subprocess.TimeoutExpired("gh", 5)
        result = fetch_issue_body(123)
        assert result is None

    @patch("subprocess.run")
    def test_fetch_issue_body_os_error(self, mock_run: MagicMock):
        """Return None on generic OS error."""
        mock_run.side_effect = OSError("Permission denied")
        result = fetch_issue_body(123)
        assert result is None

    @patch("subprocess.run")
    def test_fetch_issue_body_missing_body_field(self, mock_run: MagicMock):
        """Return None when response JSON has no body field."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = json.dumps({"title": "Issue title"})
        mock_run.return_value = mock_result

        result = fetch_issue_body(123)
        assert result is None


class TestGetAcceptanceCriteria:
    """Test extraction of acceptance criteria from linked issue."""

    @patch("extract_acceptance_criteria.fetch_issue_body")
    def test_get_acceptance_criteria_success(self, mock_fetch: MagicMock):
        """Successfully extract criteria from issue."""
        issue_body = """## Acceptance Criteria
- [ ] Item 1
- [ ] Item 2
"""
        mock_fetch.return_value = issue_body

        result = get_acceptance_criteria(123)
        assert result == ["Item 1", "Item 2"]

    @patch("extract_acceptance_criteria.fetch_issue_body")
    def test_get_acceptance_criteria_fetch_fails(self, mock_fetch: MagicMock):
        """Return None when fetch fails."""
        mock_fetch.return_value = None
        result = get_acceptance_criteria(123)
        assert result is None

    @patch("extract_acceptance_criteria.fetch_issue_body")
    def test_get_acceptance_criteria_no_criteria_in_body(self, mock_fetch: MagicMock):
        """Return None when body has no criteria."""
        issue_body = "Just a regular issue with no acceptance criteria."
        mock_fetch.return_value = issue_body

        result = get_acceptance_criteria(123)
        assert result is None
