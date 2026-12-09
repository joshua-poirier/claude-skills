from detect_iac_ci import detect_iac_ci

# --- helpers (same pattern as test_detect_iac.py) ---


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


# --- True cases: both conditions met ---


def test_tf_and_workflow_with_terraform_string():
    files = [
        _file("infra/main.tf"),
        _file(".github/workflows/deploy.yml", ["- uses: hashicorp/setup-terraform@v3"]),
    ]
    assert detect_iac_ci(_payload(files)) is True


def test_tf_and_workflow_with_terraform_run_step():
    files = [
        _file("infra/main.tf"),
        _file(".github/workflows/ci.yml", ["  run: terraform plan -out=tfplan"]),
    ]
    assert detect_iac_ci(_payload(files)) is True


def test_tfvars_and_workflow_with_setup_terraform():
    files = [
        _file("env/prod.tfvars"),
        _file(
            ".github/workflows/apply.yml", ["        uses: hashicorp/setup-terraform"]
        ),
    ]
    assert detect_iac_ci(_payload(files)) is True


def test_tf_json_and_workflow():
    files = [
        _file("infra/resource.tf.json"),
        _file(".github/workflows/plan.yaml", ["run: terraform init"]),
    ]
    assert detect_iac_ci(_payload(files)) is True


def test_case_insensitive_terraform_reference():
    files = [
        _file("main.tf"),
        _file(".github/workflows/ci.yml", ["  run: TERRAFORM plan"]),
    ]
    assert detect_iac_ci(_payload(files)) is True


def test_multiple_tf_files_one_matching_workflow():
    files = [
        _file("modules/vpc/main.tf"),
        _file("modules/iam/main.tf"),
        _file(".github/workflows/ci.yml", ["uses: hashicorp/setup-terraform@v2"]),
    ]
    assert detect_iac_ci(_payload(files)) is True


# --- False cases: only one condition met ---


def test_tf_only_no_workflow():
    assert detect_iac_ci(_payload([_file("infra/main.tf")])) is False


def test_workflow_only_no_tf():
    files = [_file(".github/workflows/ci.yml", ["run: terraform plan"])]
    assert detect_iac_ci(_payload(files)) is False


def test_workflow_without_terraform_reference():
    files = [
        _file("infra/main.tf"),
        _file(
            ".github/workflows/ci.yml", ["run: npm test", "uses: actions/checkout@v4"]
        ),
    ]
    assert detect_iac_ci(_payload(files)) is False


def test_workflow_outside_github_workflows_dir():
    files = [
        _file("infra/main.tf"),
        _file("ci/deploy.yml", ["run: terraform apply"]),
    ]
    assert detect_iac_ci(_payload(files)) is False


def test_workflow_not_yaml_extension():
    files = [
        _file("infra/main.tf"),
        _file(".github/workflows/Makefile", ["terraform plan"]),
    ]
    assert detect_iac_ci(_payload(files)) is False


def test_empty_files_list():
    assert detect_iac_ci(_payload([])) is False


def test_non_tf_iac_file_with_workflow_returns_false():
    # Pulumi and CloudFormation do not satisfy the tf-file condition
    files = [
        _file("Pulumi.yaml"),
        _file(".github/workflows/ci.yml", ["run: terraform plan"]),
    ]
    assert detect_iac_ci(_payload(files)) is False
