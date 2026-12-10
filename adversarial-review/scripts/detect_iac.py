import re
from typing import TYPE_CHECKING

from detect_prompt_modified import AGENT_PROMPT_PATHS, detect_prompt_modified

if TYPE_CHECKING:
    from normalize_diff import DiffPayload, FileEntry

_CF_MARKERS = re.compile(r'AWSTemplateFormatVersion|Type: AWS::|"Type":\s*"AWS::')


def detect_iac(diff_payload: "DiffPayload") -> bool:
    """Return True if any file in the diff is an IaC file.

    Covers Terraform, CloudFormation, and Pulumi.
    """
    for file_entry in diff_payload.get("files", []):
        path: str = file_entry.get("path") or ""
        if _is_terraform(path):
            return True
        if _is_pulumi(path):
            return True
        if _is_cloudformation(path, file_entry):
            return True
    return False


def _is_terraform(path: str) -> bool:
    return path.endswith(".tf") or path.endswith(".tfvars") or path.endswith(".tf.json")


def _is_pulumi(path: str) -> bool:
    basename = path.split("/")[-1]
    # Pulumi project file: Pulumi.yaml (capital P is canonical); also match lowercase
    if basename in ("pulumi.yaml", "Pulumi.yaml"):
        return True
    # Pulumi stack config files: Pulumi.<stack>.yaml
    if basename.startswith("Pulumi.") and basename.endswith(".yaml"):
        return True
    return False


def _is_cloudformation(path: str, file_entry: "FileEntry") -> bool:
    if not (path.endswith(".yaml") or path.endswith(".yml") or path.endswith(".json")):
        return False
    for hunk in file_entry.get("hunks", []):
        for line in hunk.get("content", []):
            if _CF_MARKERS.search(line):
                return True
    return False


_IAC_REVIEWER_PROMPT_PATH = AGENT_PROMPT_PATHS[
    "iac"
]  # kept for any external readers of this name


def detect_iac_prompt_modified(diff_payload: "DiffPayload") -> bool:
    """Return True if the diff modifies reviewer-iac's own prompt file.

    Thin backward-compatible wrapper over the generalized
    detect_prompt_modified() (issue #302) — kept as its own public function
    because context-builder Step 5b and test_detect_iac.py call it directly
    by this name. Exact-path match only (not a glob), rename-from-aware.
    """
    return "iac" in detect_prompt_modified(diff_payload, AGENT_PROMPT_PATHS)
