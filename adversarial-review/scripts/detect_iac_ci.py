import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

_TERRAFORM_REF = re.compile(r"terraform", re.IGNORECASE)


def detect_iac_ci(diff_payload: "DiffPayload") -> bool:
    """Return True when the diff contains both a Terraform file and a CI workflow that references Terraform."""
    has_tf = False
    has_ci_workflow = False

    for file_entry in diff_payload.get("files", []):
        path: str = file_entry.get("path") or ""
        if not has_tf and _is_terraform_file(path):
            has_tf = True
        if not has_ci_workflow and _is_terraform_ci_workflow(path, file_entry):
            has_ci_workflow = True
        if has_tf and has_ci_workflow:
            return True

    return False


def _is_terraform_file(path: str) -> bool:
    return (
        path.endswith(".tf")
        or path.endswith(".tfvars")
        or path.endswith(".tf.json")
    )


def _is_terraform_ci_workflow(path: str, file_entry: dict) -> bool:
    if not path.startswith(".github/workflows/"):
        return False
    if not (path.endswith(".yml") or path.endswith(".yaml")):
        return False
    for hunk in file_entry.get("hunks", []):
        for line in hunk.get("content", []):
            if _TERRAFORM_REF.search(line):
                return True
    return False
