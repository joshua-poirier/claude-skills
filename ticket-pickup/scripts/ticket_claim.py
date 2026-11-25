"""Claims a ticket for /ticket-pickup: assigns it to the signed-in `gh` user and
moves its GitHub Project Status to "In Progress". Best-effort — the caller warns
and continues on failure."""

import json
from collections.abc import Callable
from typing import Any

from ticket_read import _default_run_shell

IN_PROGRESS = "In Progress"

_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      projectItems(first: 20) {
        nodes {
          id
          project {
            id
            field(name: "Status") {
              ... on ProjectV2SingleSelectField { id options { id name } }
            }
          }
        }
      }
    }
  }
}
"""

_MUTATION = """
mutation($project: ID!, $item: ID!, $field: ID!, $option: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $project, itemId: $item, fieldId: $field,
    value: {singleSelectOptionId: $option}
  }) { projectV2Item { id } }
}
"""


def claim(
    number: int, repo: str, run_shell: Callable[[list[str]], str]
) -> dict[str, Any]:
    """Assignment and each project move fail independently; every failure is
    reported in `errors` rather than raised, so one bad board can't block the rest."""
    errors: list[str] = []
    result: dict[str, Any] = {"assigned": False, "moved": [], "errors": errors}

    try:
        run_shell(
            [
                "gh",
                "issue",
                "edit",
                str(number),
                "--repo",
                repo,
                "--add-assignee",
                "@me",
            ]
        )
        result["assigned"] = True
    except RuntimeError as exc:
        errors.append(f"assign: {exc}")

    owner, name = repo.split("/", 1)
    try:
        nodes = json.loads(
            run_shell(
                [
                    "gh",
                    "api",
                    "graphql",
                    "-f",
                    f"query={_QUERY}",
                    "-f",
                    f"owner={owner}",
                    "-f",
                    f"name={name}",
                    "-F",
                    f"number={number}",
                ]
            )
        )["data"]["repository"]["issue"]["projectItems"]["nodes"]
    except (RuntimeError, KeyError, TypeError, json.JSONDecodeError) as exc:
        errors.append(f"project lookup: {exc}")
        return result

    for node in nodes:
        field = node["project"]["field"] or {}
        option = next(
            (o["id"] for o in field.get("options", []) if o["name"] == IN_PROGRESS),
            None,
        )
        if option is None:
            errors.append(
                f"project {node['project']['id']}: no Status option '{IN_PROGRESS}'"
            )
            continue
        try:
            run_shell(
                [
                    "gh",
                    "api",
                    "graphql",
                    "-f",
                    f"query={_MUTATION}",
                    "-f",
                    f"project={node['project']['id']}",
                    "-f",
                    f"item={node['id']}",
                    "-f",
                    f"field={field['id']}",
                    "-f",
                    f"option={option}",
                ]
            )
            result["moved"].append(node["project"]["id"])
        except RuntimeError as exc:
            errors.append(f"project {node['project']['id']}: {exc}")
    return result


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="ticket_claim")
    parser.add_argument("--ticket", required=True, type=int)
    parser.add_argument("--repo", required=True)
    args = parser.parse_args(argv)

    try:
        result = claim(args.ticket, args.repo, _default_run_shell)
    except Exception as exc:  # noqa: BLE001 — never-crash backstop, mirrors ticket_read.main
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}))
        return 1

    ok = result["assigned"] and not result["errors"]
    print(json.dumps({"status": "success" if ok else "partial", **result}))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys

    sys.exit(main())
