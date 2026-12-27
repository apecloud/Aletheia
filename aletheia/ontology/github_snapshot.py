"""Read-only evidence for the KubeBlocks GitHub action review scenarios."""

import json
from collections import defaultdict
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


def _outgoing_targets(row, relation):
    if relation != "CLOSES":
        field = "assignees" if relation == "ASSIGNED_TO" else "requested_reviewers"
        return _named_values(row, field, "login")
    values = row.get("closes_issue_numbers")
    if not isinstance(values, list):
        return [], False
    valid = [n for n in values if type(n) is int and n > 0]
    return sorted(set(valid)), len(valid) == len(values)


def _trigger_checks(subject, relation, is_pr, missing):
    state_field = "merged_at" if is_pr else "state"
    expected_state = "open" if relation == "ASSIGNED_TO" else "closed"
    state = subject.get(state_field)
    state_check = "unknown"
    if is_pr and state_field in subject:
        if state is None or isinstance(state, str):
            state_check = "met" if state else "unmet"
    elif state in ("open", "closed"):
        state_check = "met" if state == expected_state else "unmet"
    checks = {"state_check": state_check}
    extra = {"state_field": state_field, "state_value": state}
    if relation == "REVIEW_REQUESTED":
        # The exported list has no request timestamps, including for named reviewers.
        checks["missing_before_merge"] = "unknown"
    else:
        checks["missing_in_snapshot"] = missing
    if relation == "ASSIGNED_TO":
        labels, complete = _named_values(subject, "labels", "name")
        extra["labels"] = labels
        checks["has_label"] = "met" if labels else "unmet" if complete else "unknown"
        checks["review_window_elapsed"] = "unknown"

    verdict, deciding = _verdict(checks)
    # Swap only the relation predicate. Object state, labels and timing come
    # from the same record for both evaluations. Negating unknown stays unknown.
    absent_key, present_key = (
        ("missing_before_merge", "present_before_merge") if relation == "REVIEW_REQUESTED"
        else ("missing_in_snapshot", "present_in_snapshot")
    )
    alternative = checks.copy()
    absent = alternative.pop(absent_key)
    alternative[present_key] = {"met": "unmet", "unmet": "met", "unknown": "unknown"}[absent]
    proposed, proposed_deciding = _verdict(alternative)
    return {
        **extra, **checks,
        "trigger_status": verdict,
        "deciding_checks": deciding,
        "when_present_status": proposed,
        "when_present_deciding_checks": proposed_deciding,
    }


def _verdict(checks):
    for status in ("unmet", "unknown"):
        deciding = [key for key, value in checks.items() if value == status]
        if deciding:
            return status, deciding
    return "met", list(checks)


def closes_preview(subject_type, number=None, directory=SNAPSHOT_DIR):
    """Evaluate edge absence within the captured PR text extraction only."""
    return snapshot_preview("CLOSES", subject_type, number, directory)


def snapshot_preview(relation, subject_type, number=None, directory=SNAPSHOT_DIR):
    if subject_type not in SUBJECT_FILES or relation not in RELATIONS or subject_type not in RELATIONS[relation]:
        raise ValueError("Unsupported relation for this object type.")
    subjects = json.loads((directory / SUBJECT_FILES[subject_type]).read_text())
    is_pr = subject_type == "PullRequest"
    incoming = relation == "CLOSES" and not is_pr
    if incoming:
        prs = json.loads((directory / SUBJECT_FILES["PullRequest"]).read_text())
        sources = defaultdict(set)
        complete = True
        for pr in prs:
            targets, row_complete = _outgoing_targets(pr, relation)
            complete = complete and row_complete
            for issue in targets:
                sources[issue].add(pr["number"])

    def evidence_for(row):
        if incoming:
            return sorted(sources.get(row["number"], ())), complete
        return _outgoing_targets(row, relation)

    if number is None:
        objects = []
        for row in subjects:
            missing = _absence(*evidence_for(row))
            checks = _trigger_checks(row, relation, is_pr, missing)
            objects.append({
                "number": row["number"], "title": row.get("title"),
                "missing_in_snapshot": missing, "trigger_status": checks["trigger_status"],
                "when_present_status": checks["when_present_status"],
            })
        return {"objects": objects}
    subject = next((row for row in subjects if row["number"] == number), None)
    if subject is None:
        raise LookupError("Object is outside the captured snapshot.")

    neighbors, readable = evidence_for(subject)
    missing = _absence(neighbors, readable)
    result = {
        "subject_type": subject_type, "number": number, "title": subject.get("title"), "relation": relation,
        **_trigger_checks(subject, relation, is_pr, missing),
        "edge_direction": "incoming" if incoming else "outgoing",
        "missing_in_snapshot": missing,
        "missing_in_history": "unmet" if neighbors else "unknown",
        "checked_records": len(prs) if incoming else 1,
    }
    if relation != "CLOSES":
        field = "assignees" if relation == "ASSIGNED_TO" else "requested_reviewers"
        result.update(source_field=field, evidence=[{"user": login} for login in neighbors])
        return result

    result["checked_prs"] = result["checked_records"]
    result["evidence"] = [
        {"pull_request": other if incoming else number, "issue": number if incoming else other}
        for other in neighbors
    ]
    return result
