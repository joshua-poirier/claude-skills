import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from normalize_diff import DiffPayload

_CF_MARKERS = re.compile(r'AWSTemplateFormatVersion|Type: AWS::|"Type":\s*"AWS::')


def detect_iac(diff_payload: "DiffPayload") -> bool:
    """Return True if any file in the diff is an IaC file (Terraform, CloudFormation, Pulumi)."""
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
    return (
        path.endswith(".tf")
        or path.endswith(".tfvars")
        or path.endswith(".tf.json")
    )


def _is_pulumi(path: str) -> bool:
    basename = path.split("/")[-1]
    # Pulumi project file: Pulumi.yaml (capital P is canonical); also match lowercase
    if basename in ("pulumi.yaml", "Pulumi.yaml"):
        return True
    # Pulumi stack config files: Pulumi.<stack>.yaml
    if basename.startswith("Pulumi.") and basename.endswith(".yaml"):
        return True
    return False


def _is_cloudformation(path: str, file_entry: dict) -> bool:
    if not (path.endswith(".yaml") or path.endswith(".yml") or path.endswith(".json")):
        return False
    for hunk in file_entry.get("hunks", []):
        for line in hunk.get("content", []):
            if _CF_MARKERS.search(line):
                return True
    return False


_IAC_REVIEWER_PROMPT_PATH = "adversarial-review/agents/reviewer-iac.md"


def detect_iac_prompt_modified(diff_payload: "DiffPayload") -> bool:
    """Return True if the diff modifies reviewer-iac's own prompt file.

    Exact-path match only (not a glob) so this never matches the sibling
    reviewer-iac-ci.md prompt, which is a distinct reviewer gated by its
    own iac_ci_detected flag. reviewer-iac-ci.md has the identical gap
    (see issue #196 scope notes) but generalizing this detector to cover
    it is deferred to a follow-up issue; not handled here.
    """
    for file_entry in diff_payload.get("files", []):
        if file_entry.get("side") == "old":
            continue  # pure deletion — no changed lines to check
        if file_entry.get("path") == _IAC_REVIEWER_PROMPT_PATH:
            return True
        if file_entry.get("renamed_from") == _IAC_REVIEWER_PROMPT_PATH:
            return True
    return False
