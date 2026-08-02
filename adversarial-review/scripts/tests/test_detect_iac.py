from detect_iac import detect_iac, detect_iac_prompt_modified

# --- helpers ---


def _payload(files):
    return {"base_ref": "origin/main", "round": 1, "files": files}


def _file(path, hunk_lines=None):
    return {
        "path": path,
        "side": "new",
        "hunks": [
            {
                "start_line": 1,
                "end_line": max(1, len(hunk_lines or [])),
                "content": hunk_lines or ["line"],
            }
        ],
        "renamed_from": None,
    }


# --- Terraform ---


def test_tf_extension_detected():
    assert detect_iac(_payload([_file("terraform/main.tf")])) is True


def test_tfvars_extension_detected():
    assert detect_iac(_payload([_file("env/prod.tfvars")])) is True


def test_tf_json_extension_detected():
    assert detect_iac(_payload([_file("infra/resource.tf.json")])) is True


# --- Pulumi ---


def test_pulumi_yaml_root_detected():
    assert detect_iac(_payload([_file("pulumi.yaml")])) is True


def test_pulumi_yaml_nested_detected():
    assert detect_iac(_payload([_file("infra/pulumi.yaml")])) is True


def test_pulumi_yaml_capital_p_root_detected():
    assert detect_iac(_payload([_file("Pulumi.yaml")])) is True


def test_pulumi_yaml_capital_p_nested_detected():
    assert detect_iac(_payload([_file("infra/Pulumi.yaml")])) is True


def test_pulumi_stack_config_detected():
    assert detect_iac(_payload([_file("Pulumi.prod.yaml")])) is True


# --- CloudFormation ---


def test_cf_yaml_with_template_format_version_detected():
    lines = ["AWSTemplateFormatVersion: '2010-09-09'", "Resources:"]
    assert detect_iac(_payload([_file("stack.yaml", lines)])) is True


def test_cf_yaml_with_aws_type_marker_detected():
    lines = ["  Type: AWS::S3::Bucket"]
    assert detect_iac(_payload([_file("template.yaml", lines)])) is True


def test_cf_json_with_template_format_version_detected():
    lines = ['"AWSTemplateFormatVersion": "2010-09-09"']
    assert detect_iac(_payload([_file("cloudformation.json", lines)])) is True


def test_cf_json_with_type_marker_no_afv_detected():
    lines = ['  "Type": "AWS::S3::Bucket"']
    assert detect_iac(_payload([_file("resources.json", lines)])) is True


# --- Non-IaC ---


def test_python_file_not_detected():
    assert detect_iac(_payload([_file("src/main.py")])) is False


def test_yaml_without_cf_markers_not_detected():
    lines = ["name: my-app", "version: 1.0"]
    assert detect_iac(_payload([_file(".github/workflows/ci.yaml", lines)])) is False


def test_json_without_cf_markers_not_detected():
    lines = ['{"key": "value"}']
    assert detect_iac(_payload([_file("config.json", lines)])) is False


def test_empty_files_list_returns_false():
    assert detect_iac(_payload([])) is False


def test_multiple_files_one_is_tf():
    files = [_file("src/main.py"), _file("infra/network.tf")]
    assert detect_iac(_payload(files)) is True


def test_multiple_files_none_is_iac():
    files = [_file("src/main.py"), _file("README.md")]
    assert detect_iac(_payload(files)) is False


# --- reviewer-iac.md prompt-modified trigger ---


def test_reviewer_iac_prompt_file_detected():
    files = [_file("adversarial-review/agents/reviewer-iac.md")]
    assert detect_iac_prompt_modified(_payload(files)) is True


def test_reviewer_iac_ci_prompt_file_not_detected():
    # reviewer-iac-ci.md is a distinct reviewer/prompt — must not match.
    files = [_file("adversarial-review/agents/reviewer-iac-ci.md")]
    assert detect_iac_prompt_modified(_payload(files)) is False


def test_other_agent_prompt_file_not_detected():
    files = [_file("adversarial-review/agents/reviewer-generalist.md")]
    assert detect_iac_prompt_modified(_payload(files)) is False


def test_reviewer_iac_prompt_wrong_directory_not_detected():
    files = [_file("some/other/path/reviewer-iac.md")]
    assert detect_iac_prompt_modified(_payload(files)) is False


def test_reviewer_iac_prompt_alongside_tf_file_still_true():
    files = [_file("adversarial-review/agents/reviewer-iac.md"), _file("infra/main.tf")]
    assert detect_iac_prompt_modified(_payload(files)) is True


def test_empty_files_prompt_modified_returns_false():
    assert detect_iac_prompt_modified(_payload([])) is False


def test_reviewer_iac_prompt_deletion_not_detected():
    # Pure deletion: normalize_diff.py represents it as {"path": <old path>,
    # "side": "old", ...} — there are no changed lines left to check AWS
    # claims against, so deletion must not trigger prompt-content mode.
    files = [
        {
            "path": "adversarial-review/agents/reviewer-iac.md",
            "side": "old",
            "hunks": [],
            "renamed_from": None,
        }
    ]
    assert detect_iac_prompt_modified(_payload(files)) is False


def test_reviewer_iac_prompt_rename_detected():
    # Rename + content edit in the same commit: normalize_diff.py sets
    # `path` to the NEW path and stashes the old path in `renamed_from`.
    files = [
        {
            "path": "adversarial-review/agents/reviewer-iac-renamed.md",
            "side": "new",
            "hunks": [{"start_line": 1, "end_line": 1, "content": ["line"]}],
            "renamed_from": "adversarial-review/agents/reviewer-iac.md",
        }
    ]
    assert detect_iac_prompt_modified(_payload(files)) is True


def test_prompt_modified_still_excludes_iac_ci_sibling_after_delegation():
    # Regression guard for the detect_prompt_modified.py refactor (issue #302):
    # the wrapper must still exclude the iac_ci sibling.
    files = [_file("adversarial-review/agents/reviewer-iac-ci.md")]
    assert detect_iac_prompt_modified(_payload(files)) is False
