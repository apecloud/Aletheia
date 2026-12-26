"""Read-only evidence for the KubeBlocks GitHub action review scenarios."""

import json
from pathlib import Path


SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "datasets" / "kubeblocks_github"
SUBJECT_FILES = {"PullRequest": "pull_requests.json", "Issue": "issues.json"}


# Directed signatures of the relations materialized by the GitHub importer.
RELATIONS = {
    "CLOSES": ("PullRequest", "Issue"),
    "REVIEW_REQUESTED": ("PullRequest", "User"),
    "ASSIGNED_TO": ("Issue", "User"),
}


def _named_values(row, field, key):
    """Return recorded names and whether every entry was readable."""
    values = row.get(field)
    if not isinstance(values, list):
        return [], False
    names = set()
    complete = True
    for item in values:
        name = item.get(key) if isinstance(item, dict) else None
        if isinstance(name, str) and name.strip():
            names.add(name.strip())
        else:
            complete = False
    return sorted(names), complete


def _absence(witnesses, complete):
    if witnesses:
        return "unmet"
    return "met" if complete else "unknown"


def _issue_numbers(pr):
    values = pr.get("closes_issue_numbers")
    if isinstance(values, list) and all(type(n) is int and n > 0 for n in values):
        return values
    return None


def closes_preview(subject_type, number=None, directory=SNAPSHOT_DIR):
    """Evaluate edge absence within the captured PR text extraction only."""
    return snapshot_preview("CLOSES", subject_type, number, directory)


def snapshot_preview(relation, subject_type, number=None, directory=SNAPSHOT_DIR):
    if subject_type not in SUBJECT_FILES or relation not in RELATIONS or subject_type not in RELATIONS[relation]:
        raise ValueError("Unsupported relation for this object type.")
    subjects = json.loads((directory / SUBJECT_FILES[subject_type]).read_text())
    if number is None:
        return {"objects": [{"number": row["number"], "title": row.get("title")} for row in subjects]}
    subject = next((row for row in subjects if row["number"] == number), None)
    if subject is None:
        raise LookupError("Object is outside the captured snapshot.")

    is_pr = subject_type == "PullRequest"
    state_field = "merged_at" if is_pr else "state"
    expected_state = "open" if relation == "ASSIGNED_TO" else "closed"
    state = subject.get(state_field)
    state_check = "unknown"
    if is_pr and state_field in subject:
        if state is None or isinstance(state, str):
            state_check = "met" if state else "unmet"
    elif state in ("open", "closed"):
        state_check = "met" if state == expected_state else "unmet"
    result = {
        "subject_type": subject_type, "number": number, "relation": relation,
        "state_field": state_field, "state_value": state, "state_check": state_check,
        "edge_direction": "outgoing",
    }
    if relation != "CLOSES":
        field = "assignees" if relation == "ASSIGNED_TO" else "requested_reviewers"
        users, complete = _named_values(subject, field, "login")
        result.update(
            checked_records=1, source_field=field, evidence=[{"user": login} for login in users],
            missing_in_snapshot=_absence(users, complete),
            missing_in_history="unmet" if users else "unknown",
        )
        if relation == "ASSIGNED_TO":
            labels, complete = _named_values(subject, "labels", "name")
            result["labels"] = labels
            result["has_label"] = "met" if labels else "unmet" if complete else "unknown"
            result["review_window_elapsed"] = "unknown"
        else:
            result["missing_before_merge"] = "unknown"
        return result

    rows = [subject] if is_pr else json.loads((directory / SUBJECT_FILES["PullRequest"]).read_text())
    links = set()
    complete = True
    for pr in rows:
        targets = _issue_numbers(pr)
        if targets is None:
            complete = False
            continue
        for issue in targets:
            if is_pr or issue == number:
                links.add((pr["number"], issue))

    return {
        **result,
        "checked_records": len(rows),
        "edge_direction": "outgoing" if is_pr else "incoming",
        "missing_in_snapshot": _absence(links, complete),
        "missing_in_history": "unmet" if links else "unknown",
        "checked_prs": len(rows),
        "evidence": [{"pull_request": pr, "issue": issue} for pr, issue in sorted(links)],
    }
