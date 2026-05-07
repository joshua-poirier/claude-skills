from normalize_diff import parse_acceptance_criteria


class TestParseAcceptanceCriteria:
    """Test acceptance criteria parsing from issue markdown."""

    def test_parse_acceptance_criteria_with_heading(self):
        """Extract criteria from section with heading."""
        body = """## Acceptance Criteria

- [ ] First requirement
- [ ] Second requirement
- [ ] Third requirement
"""
        result = parse_acceptance_criteria(body)
        assert result == [
            "First requirement",
            "Second requirement",
            "Third requirement",
        ]

    def test_parse_acceptance_criteria_stops_at_next_heading(self):
        """Stop extracting at next ## heading."""
        body = """## Acceptance Criteria

- [ ] First
- [ ] Second

## Implementation Notes

- [ ] This should not be included
"""
        result = parse_acceptance_criteria(body)
        assert result == ["First", "Second"]

    def test_parse_acceptance_criteria_no_heading(self):
        """Extract top-level criteria if no heading exists."""
        body = """- [ ] Standalone criterion 1
- [ ] Standalone criterion 2

Some other text."""
        result = parse_acceptance_criteria(body)
        assert result == ["Standalone criterion 1", "Standalone criterion 2"]

    def test_parse_acceptance_criteria_empty_body(self):
        """Return empty list for body with no criteria."""
        body = """Just a regular issue with no acceptance criteria."""
        result = parse_acceptance_criteria(body)
        assert result == []

    def test_parse_acceptance_criteria_with_whitespace(self):
        """Handle criteria with various whitespace."""
        body = """## Acceptance Criteria
- [ ]   Item with extra spaces
- [ ] Normal item
"""
        result = parse_acceptance_criteria(body)
        assert len(result) == 2
        assert "Item with extra spaces" in result
        assert "Normal item" in result

    def test_parse_acceptance_criteria_case_insensitive_lowercase(self):
        """Handle case-insensitive heading (lowercase)."""
        body = """## acceptance criteria
- [ ] Item 1
- [ ] Item 2

## Other Section
- [ ] This should not be included
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Item 1", "Item 2"]

    def test_parse_acceptance_criteria_case_insensitive_uppercase(self):
        """Handle case-insensitive heading (UPPERCASE)."""
        body = """## ACCEPTANCE CRITERIA
- [ ] Uppercase item 1
- [ ] Uppercase item 2

## NOTES
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Uppercase item 1", "Uppercase item 2"]

    def test_parse_acceptance_criteria_heading_with_suffix(self):
        """Match heading with suffix variations like (v1)."""
        body = """## Acceptance Criteria (v1)
- [ ] Item with heading variation

## Other
Other content
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Item with heading variation"]

    def test_parse_acceptance_criteria_heading_with_colon(self):
        """Match heading with colon suffix."""
        body = """## Acceptance Criteria:
- [ ] Item with colon heading

## Other
Other content
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Item with colon heading"]

    def test_parse_acceptance_criteria_pre_heading_items_ignored_when_heading_exists(  # noqa: E501
        self,
    ):
        """Pre-heading items NOT collected when heading is present."""
        body = """- [ ] Pre-heading item 1
- [ ] Pre-heading item 2

## Acceptance Criteria
- [ ] Actual acceptance item

## Other
Some content
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Actual acceptance item"]

    def test_parse_acceptance_criteria_pre_heading_items_collected_without_heading(  # noqa: E501
        self,
    ):
        """Pre-heading items ARE collected when NO heading exists."""
        body = """Some introduction
- [ ] Item without heading 1
- [ ] Item without heading 2

## Some Other Section
Not acceptance criteria
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Item without heading 1", "Item without heading 2"]

    def test_parse_acceptance_criteria_excludes_checked_items(self):
        """Checked items ([x], [X]) are excluded from results."""
        body = """## Acceptance Criteria
- [ ] Unchecked item
- [x] Checked item (should be excluded)
- [X] Also checked (should be excluded)
- [ ] Another unchecked item
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Unchecked item", "Another unchecked item"]

    def test_parse_acceptance_criteria_mixed_case_checked_items(self):
        """Both lowercase [x] and uppercase [X] are excluded."""
        body = """## Acceptance Criteria
- [x] lowercase checked
- [X] uppercase checked
- [ ] unchecked one
- [ ] unchecked two
"""
        result = parse_acceptance_criteria(body)
        assert result == ["unchecked one", "unchecked two"]

    def test_parse_acceptance_criteria_empty_string(self):
        """Handle None/empty string input."""
        result = parse_acceptance_criteria("")
        assert result == []

    def test_parse_acceptance_criteria_only_heading_no_items(self):
        """Heading exists but no checklist items under it."""
        body = """## Acceptance Criteria

No checklist items here.

## Other Section
"""
        result = parse_acceptance_criteria(body)
        assert result == []

    def test_parse_acceptance_criteria_multiple_sections(self):
        """Extract only from acceptance criteria section when multiple similar
        sections exist."""
        body = """## Requirements
- [ ] Requirement 1
- [ ] Requirement 2

## Acceptance Criteria
- [ ] Criteria A
- [ ] Criteria B

## Testing
- [ ] Test item
"""
        result = parse_acceptance_criteria(body)
        assert result == ["Criteria A", "Criteria B"]

    def test_parse_acceptance_criteria_items_with_special_characters(self):
        """Handle items containing special characters and punctuation."""
        body = """## Acceptance Criteria
- [ ] Validate user@email.com format (RFC 5322)
- [ ] Handle edge-case: user_name+tag@domain.co.uk
- [ ] Support OAuth2/OpenID Connect flows
"""
        result = parse_acceptance_criteria(body)
        assert len(result) == 3
        assert "Validate user@email.com format (RFC 5322)" in result
        assert "Handle edge-case: user_name+tag@domain.co.uk" in result
        assert "Support OAuth2/OpenID Connect flows" in result

    def test_parse_acceptance_criteria_items_with_code_formatting(self):
        """Handle items containing inline code."""
        body = """## Acceptance Criteria
- [ ] Implement `parse_diff()` function
- [ ] Add `snippet_fingerprint()` utility
- [ ] Use `diff_snippet()` for extraction
"""
        result = parse_acceptance_criteria(body)
        assert len(result) == 3
        assert "Implement `parse_diff()` function" in result

    def test_parse_acceptance_criteria_mixed_content_after_section(self):
        """Properly handle mixed markdown content after heading."""
        body = """## Acceptance Criteria

- [ ] Item one
- [ ] Item two

Some paragraph text between items.

- [ ] Item three

## Next Section
Content
"""
        result = parse_acceptance_criteria(body)
        # The function should extract all [ ] items in the section until next heading
        assert len(result) == 3
        assert "Item one" in result
        assert "Item two" in result
        assert "Item three" in result

    def test_parse_acceptance_criteria_whitespace_only_lines(self):
        """Handle sections with blank lines and whitespace."""
        body = """## Acceptance Criteria

- [ ] First

- [ ] Second


- [ ] Third
"""
        result = parse_acceptance_criteria(body)
        assert result == ["First", "Second", "Third"]

    def test_parse_acceptance_criteria_leading_whitespace_on_items(self):
        """Items with leading whitespace (indentation) are also captured."""
        body = """## Acceptance Criteria
- [ ] Proper item
  - [ ] This is indented
- [ ] Another proper item
"""
        result = parse_acceptance_criteria(body)
        # strips leading whitespace before "- [ ]", so indented items are captured
        assert "Proper item" in result
        assert "This is indented" in result
        assert "Another proper item" in result

    def test_parse_acceptance_criteria_description_section_before(self):
        """Sections before acceptance criteria don't interfere."""
        body = """## Description
This is the PR description.

## Acceptance Criteria
- [ ] AC1
- [ ] AC2

## Related Issues
#123, #456
"""
        result = parse_acceptance_criteria(body)
        assert result == ["AC1", "AC2"]

    def test_parse_acceptance_criteria_complex_markdown_document(self):
        """Handle complex realistic issue body."""
        body = """# Feature: Add User Authentication

## Description
Implement JWT-based authentication for the API.

## Acceptance Criteria

- [ ] Create authentication middleware
- [ ] Add JWT token generation
- [ ] Implement token validation
- [ ] Add refresh token support
- [ ] Write comprehensive tests

## Implementation Details

### Phase 1
Some details here

### Phase 2
More details

## Testing Plan
- Unit tests for each component
- Integration tests
- Manual testing

## Related
- Closes #123
- Related to #456
"""
        result = parse_acceptance_criteria(body)
        assert len(result) == 5
        assert "Create authentication middleware" in result
        assert "Add JWT token generation" in result
        assert "Implement token validation" in result
        assert "Add refresh token support" in result
        assert "Write comprehensive tests" in result
