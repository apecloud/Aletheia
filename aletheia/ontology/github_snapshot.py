"""Read-only evidence for the KubeBlocks GitHub action review scenarios."""

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any


SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "datasets" / "kubeblocks_github"
SUBJECT_FILES = {"PullRequest": "pull_requests.json", "Issue": "issues.json"}


# Directed signatures of the relations materialized by the GitHub importer.
RELATIONS = {
    "CLOSES": ("PullRequest", "Issue"),
    "REVIEW_REQUESTED": ("PullRequest", "User"),
    "ASSIGNED_TO": ("Issue", "User"),
}


PR_BODY_EXCERPT_LIMIT = 500
CLOSING_REFERENCE = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s*#(\d+)", re.IGNORECASE)


def closing_phrases(text, *, excerpt=False):
    """First exact closing phrase for each issue in captured text."""
    phrases = {}
    if isinstance(text, str):
        for match in CLOSING_REFERENCE.finditer(text):
            # At the excerpt boundary the last digit may be only a prefix.
            if excerpt and match.end() == len(text) == PR_BODY_EXCERPT_LIMIT:
                continue
            phrases.setdefault(int(match[1]), match[0])
    return phrases


def _closing_sources(pr):
    body = closing_phrases(pr.get("body_excerpt"), excerpt=True)
    saved = pr.get("closes_body_phrases")
    if isinstance(saved, list):
        for phrase in saved:
            match = CLOSING_REFERENCE.fullmatch(phrase) if isinstance(phrase, str) else None
            if match:
                body[int(match[1])] = phrase
    sources = {issue: {"field": "body", "text": phrase} for issue, phrase in body.items()}
    for issue, phrase in closing_phrases(pr.get("title")).items():
        sources[issue] = {"field": "title", "text": phrase}
    return sources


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
        incoming_sources = defaultdict(dict)
        complete = True
        for pr in prs:
            targets, row_complete = _outgoing_targets(pr, relation)
            complete = complete and row_complete
            if number is not None and number not in targets:
                continue
            phrases = _closing_sources(pr) if targets else {}
            for issue in targets:
                incoming_sources[issue][pr["number"]] = phrases.get(issue)

    def sources_for(row):
        if incoming:
            return incoming_sources.get(row["number"], {})
        return _closing_sources(row)

    def evidence_for(row):
        if incoming:
            return sorted(sources_for(row)), complete
        return _outgoing_targets(row, relation)

    if number is None:
        objects = []
        for row in subjects:
            neighbors, readable = evidence_for(row)
            missing = _absence(neighbors, readable)
            checks = _trigger_checks(row, relation, is_pr, missing)
            item = {
                "number": row["number"], "title": row.get("title"),
                "missing_in_snapshot": missing, "trigger_status": checks["trigger_status"],
                "when_present_status": checks["when_present_status"],
            }
            if relation == "CLOSES":
                sources = sources_for(row) if neighbors else {}
                quoted = sum(bool(sources.get(other)) for other in neighbors)
                item["closing_source_counts"] = {"quoted": quoted, "missing": len(neighbors) - quoted}
            objects.append(item)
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
    evidence = []
    sources = sources_for(subject)
    for other in neighbors:
        pr_number, issue = (other, number) if incoming else (number, other)
        edge = {"pull_request": pr_number, "issue": issue}
        if sources.get(other):
            edge["source"] = sources[other]
        evidence.append(edge)
    result["evidence"] = evidence
    return result


def action_trial(pack, action_name, subject_type=None, number=None, snapshot_set=None):
    """Run one declared pack action against one pinned read-only snapshot."""
    action = pack.action(action_name)
    if action is None or not action.get("trigger_condition"):
        raise LookupError("Action does not have a validated snapshot trigger condition.")
    condition = action["trigger_condition"]
    subject = subject_type or condition["subject_type"]
    snapshot_name = snapshot_set or pack.snapshot_names()[0]
    if subject != condition["subject_type"]:
        raise ValueError("Object type does not match the action condition.")
    try:
        result = snapshot_preview(condition["edge_type"], subject, number, pack.snapshot_path(snapshot_name))
    except LookupError as exc:
        raise LookupError(f"Object is outside the {snapshot_name!r} snapshot.") from exc
    if result.get("edge_direction") != condition["edge_orientation"]:
        raise ValueError("Snapshot evaluator direction does not match the action condition.")
    snapshot = pack.manifest["source"]["snapshot_sets"][snapshot_name]
    return {
        "pack_id": pack.id,
        "action": action_name,
        "subject_type": subject,
        "number": number,
        "snapshot_set": snapshot_name,
        "snapshot_scope": snapshot.get("scope"),
        "trigger_condition": dict(condition),
        "result": result,
    }
