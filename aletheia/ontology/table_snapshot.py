"""Read-only action evaluation for declared table-snapshot domain packs."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from dataclasses import replace
from typing import Any

from aletheia.domain_pack import DomainPack


def _read(path):
    return json.loads(path.read_text())


def _edge_definition(pack: DomainPack, relation: str) -> dict[str, Any]:
    definition = pack.manifest["runtime"].get("edge_fields", {}).get(relation)
    if not isinstance(definition, dict):
        raise ValueError(f"Relation {relation!r} has no table snapshot field mapping.")
    required = {"source_type", "target_type", "source_file", "target_file", "source_field", "target_field"}
    if set(definition) != required:
        raise ValueError(f"Relation {relation!r} field mapping requires {sorted(required)}.")
    return definition


def _record_id(record, id_fields, node_type):
    field = id_fields.get(node_type)
    if not field:
        raise ValueError(f"Node type {node_type!r} has no snapshot id field.")
    return record.get(field)


def _targets(record, definition):
    values = record.get(definition["source_field"])
    if isinstance(values, list):
        valid = [value for value in values if isinstance(value, int) and value > 0]
        return sorted(set(valid)), len(values) == len(valid)
    if isinstance(values, int) and values > 0:
        return [values], True
    return [], values is not None


def _absence(targets, complete):
    if targets:
        return "unmet"
    return "met" if complete else "unknown"


def _verdict(checks):
    for status in ("unmet", "unknown"):
        deciding = [key for key, value in checks.items() if value == status]
        if deciding:
            return status, deciding
    return "met", list(checks)


def _condition_status(result, direction):
    return result["when_present_status"] if direction == "has" else result["trigger_status"]


def _case_result(pack: DomainPack, case, condition=None):
    action = pack.action(case["action"])
    if action is None:
        raise LookupError("Action is not declared by this domain pack.")
    condition = condition or action.get("trigger_condition") or {}
    result = action_trial(pack, case["action"], case["subject_type"], case["number"], case["snapshot"])
    answer = dict(result["result"])
    answer["trigger_condition"] = dict(condition)
    if condition:
        answer["trigger_status"] = _condition_status(answer, condition["direction"])
        answer["condition_direction"] = condition["direction"]
    return answer


def replay_cases(pack: DomainPack):
    results = []
    for case in pack.competency_questions:
        try:
            actual = _case_result(pack, case)
            differences = {
                key: {"expected": value, "actual": actual.get(key)}
                for key, value in case["expected"].items() if actual.get(key) != value
            }
        except (ValueError, OSError, LookupError) as exc:
            actual = None
            differences = {"evaluation": {"expected": case["expected"], "error": str(exc)}}
        results.append({**case, "actual": actual, "differences": differences})
    return results


def aggregate_replay_reviews(report, reviews):
    cases = {row["id"]: row for row in report.get("cases", []) if row.get("review_revision")}
    grouped = {}
    reviewers = set()
    for review in reviews:
        row = cases.get(review.get("case_id"))
        if not row or review.get("case_revision") != row.get("review_revision"):
            continue
        reviewer = review.get("reviewer")
        if not isinstance(reviewer, str) or not reviewer.strip():
            continue
        grouped.setdefault(review["case_id"], []).append(review)
        reviewers.add(reviewer.strip())
    aggregated = []
    for row in cases.values():
        case_reviews = sorted(grouped.get(row["id"], []), key=lambda item: (item.get("reviewer", ""), item.get("saved_at", "")))
        verdicts = [item.get("reviewed_verdict") for item in case_reviews]
        follow_ups = [item.get("follow_up") for item in case_reviews if item.get("follow_up") != "unassigned"]
        aggregated.append({
            "case_id": row["id"], "case_revision": row["review_revision"],
            "reviews": case_reviews,
            "verdict_disagreement": len(set(verdicts)) > 1,
            "follow_up_disagreement": len(set(follow_ups)) > 1,
        })
    return {
        "schema_version": 1,
        "counts": {
            "reviewed_cases": len(grouped),
            "reviewers": len(reviewers),
            "verdict_disagreements": sum(item["verdict_disagreement"] for item in aggregated),
            "follow_up_disagreements": sum(item["follow_up_disagreement"] for item in aggregated),
        },
        "cases": aggregated,
    }


def _pack_with_manifest(pack: DomainPack, manifest):
    return replace(pack, manifest=manifest)


def _validate_schema_change(pack: DomainPack, proposal):
    relation_pattern = re.compile(r"^[A-Z][A-Z0-9_]*$")
    if not isinstance(proposal, dict) or set(proposal) != {"relation", "candidate"}:
        raise ValueError("Provide one relation and its complete candidate schema.")
    relation = proposal["relation"] if isinstance(proposal["relation"], str) else ""
    if relation not in pack.edge_types:
        raise ValueError("Choose a relation declared by the domain pack.")
    candidate = proposal["candidate"]
    if not isinstance(candidate, dict) or set(candidate) != {"name", "domain", "range"}:
        raise ValueError("Candidate schema requires name, domain and range.")
    name = candidate["name"].strip() if isinstance(candidate["name"], str) else ""
    if not bool(relation_pattern.fullmatch(name)):
        raise ValueError("Candidate relation name must be an uppercase graph identifier.")
    if name != relation and name in pack.edge_types:
        raise ValueError("Candidate relation name is already declared.")
    if relation not in pack.manifest["runtime"].get("edge_fields", {}):
        raise ValueError("Relation has no validated table snapshot evaluator.")
    endpoints = {}
    node_types = pack.manifest["schema"]["node_types"]
    for endpoint in ("domain", "range"):
        values = candidate[endpoint]
        if not isinstance(values, list) or not values or not all(isinstance(value, str) for value in values):
            raise ValueError(f"Candidate {endpoint} must be a nonempty list of node types.")
        unknown = [value for value in values if value not in node_types]
        if unknown:
            raise ValueError(f"Candidate {endpoint} has unknown node types: {unknown}")
        endpoints[endpoint] = values
    return relation, {"name": name, "domain": endpoints["domain"], "range": endpoints["range"]}


def _pack_with_schema(pack: DomainPack, relation, candidate):
    manifest = deepcopy(pack.manifest)
    actions = deepcopy(pack.actions)
    old_domain, old_range = pack.edge_types[relation]["domain"], pack.edge_types[relation]["range"]
    schema = manifest["schema"]["edge_types"]
    schema[candidate["name"]] = {"domain": candidate["domain"], "range": candidate["range"]}
    if candidate["name"] != relation:
        del schema[relation]
    edge_fields = manifest["runtime"]["edge_fields"]
    edge_fields[candidate["name"]] = edge_fields.pop(relation)
    for action in actions:
        condition = action.get("trigger_condition") or {}
        if condition.get("edge_type") == relation:
            condition["edge_type"] = candidate["name"]
    return _pack_with_manifest(pack, manifest), actions, old_domain == candidate["domain"], old_range == candidate["range"]


def compare_schema_change(pack: DomainPack, proposal):
    relation, candidate = _validate_schema_change(pack, proposal)
    baseline = replay_cases(pack)
    baseline_failures = {row["id"]: row["differences"] for row in baseline if row["differences"]}
    if baseline_failures:
        raise ValueError("Baseline differs from the pinned answers; review the baseline before schema changes.")

    candidate_pack, candidate_actions, same_domain, same_range = _pack_with_schema(pack, relation, candidate)
    candidate_pack = replace(candidate_pack, actions=candidate_actions)
    affected_actions = {
        action["name"] for action in pack.actions
        if (action.get("trigger_condition") or {}).get("edge_type") == relation
    }
    signature_changed = not (same_domain and same_range)
    cases = []
    for row in baseline:
        if row["action"] not in affected_actions:
            continue
        after = None
        error = None
        if signature_changed:
            error = "No validated table snapshot field mapping for the proposed edge signature."
        else:
            try:
                after = _case_result(candidate_pack, row)
            except (ValueError, OSError, LookupError) as exc:
                error = str(exc)
        if after is not None:
            after = {**after, "relation": candidate["name"]}
        status = "blocked" if after is None else (
            "changed" if row["actual"]["condition_direction"] != after["condition_direction"]
            or row["actual"]["trigger_status"] != after["trigger_status"] else "unchanged"
        )
        case = {
            "id": row["id"], "question": row["question"], "snapshot": row["snapshot"],
            "subject_type": row["subject_type"], "number": row["number"], "status": status,
            "before": row["actual"], "after": after, "error": error,
        }
        if after is not None:
            payload = json.dumps(case, sort_keys=True, separators=(",", ":")).encode()
            case["review_revision"] = hashlib.sha256(payload).hexdigest()
        cases.append(case)
    candidate_context = {"pack_id": pack.id, "relation": relation,
                         "baseline": {"name": relation, "domain": pack.edge_types[relation]["domain"],
                                      "range": pack.edge_types[relation]["range"]},
                         "candidate": candidate}
    return {
        "candidate_hash": hashlib.sha256(json.dumps(candidate_context, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "pack_id": pack.id,
        "relation": relation,
        "baseline_schema": {"name": relation, "domain": pack.edge_types[relation]["domain"],
                            "range": pack.edge_types[relation]["range"]},
        "candidate_schema": candidate,
        "total": len(baseline), "unaffected": len(baseline) - len(cases),
        "baseline_failures": baseline_failures,
        "counts": {status: sum(item["status"] == status for item in cases)
                   for status in ("changed", "unchanged", "blocked")},
        "cases": cases,
    }


def _validate_condition_change(pack: DomainPack, proposal):
    required = {"subject_type", "edge_orientation", "edge_type", "direction", "target_type"}
    if not isinstance(proposal, dict) or set(proposal) != {"action", "trigger_condition"}:
        raise ValueError("Provide one action and its complete candidate trigger condition.")
    action_name = proposal["action"]
    action = pack.action(action_name) if isinstance(action_name, str) else None
    if action is None or not action.get("trigger_condition"):
        raise ValueError("Choose an action with a structured trigger condition.")
    condition = proposal["trigger_condition"]
    if not isinstance(condition, dict) or set(condition) != required:
        raise ValueError("Candidate trigger condition requires subject_type, edge_orientation, edge_type, direction and target_type.")
    if condition["edge_orientation"] not in ("incoming", "outgoing"):
        raise ValueError("edge_orientation must be incoming or outgoing.")
    if condition["direction"] not in ("has", "lacks"):
        raise ValueError("direction must be has or lacks.")
    if condition["edge_type"] not in pack.edge_types:
        raise ValueError("Candidate relation is not declared by the domain pack.")
    if condition["subject_type"] not in action["applies_to"]:
        raise ValueError("Candidate subject is outside applies_to.")
    domain = pack.edge_types[condition["edge_type"]]["domain"]
    range_types = pack.edge_types[condition["edge_type"]]["range"]
    if condition["edge_orientation"] == "outgoing" and (
            condition["subject_type"] not in domain or condition["target_type"] not in range_types):
        raise ValueError("Candidate outgoing condition does not match the relation signature.")
    if condition["edge_orientation"] == "incoming" and (
            condition["subject_type"] not in range_types or condition["target_type"] not in range_types):
        raise ValueError("Candidate incoming condition does not match the relation signature.")
    return action, deepcopy(condition)


def compare_condition_change(pack: DomainPack, proposal):
    action, candidate_condition = _validate_condition_change(pack, proposal)
    baseline = replay_cases(pack)
    baseline_failures = {row["id"]: row["differences"] for row in baseline if row["differences"]}
    if baseline_failures:
        raise ValueError("Baseline differs from the pinned answers; review the baseline before action changes.")

    actions = deepcopy(pack.actions)
    candidate_action = next(item for item in actions if item["name"] == action["name"])
    candidate_action["trigger_condition"] = candidate_condition
    candidate_pack = replace(pack, actions=actions)
    cases = []
    previous_direction = None
    for row in baseline:
        if row["action"] != action["name"]:
            continue
        after = None
        error = None
        try:
            after = _case_result(candidate_pack, row, candidate_condition)
        except (ValueError, OSError, LookupError) as exc:
            error = str(exc)
        direction = candidate_condition["direction"]
        if after is not None:
            if previous_direction is not None and direction != previous_direction:
                error = "Candidate direction changes the action predicate; compare directions separately."
                after = None
            else:
                after = {**after, "trigger_condition": candidate_condition}
        previous_direction = direction
        status = "blocked" if after is None else (
            "changed" if row["actual"]["trigger_status"] != after["trigger_status"] else "unchanged"
        )
        case = {
            "id": row["id"], "question": row["question"], "snapshot": row["snapshot"],
            "subject_type": row["subject_type"], "number": row["number"], "status": status,
            "before": row["actual"], "after": after, "error": error,
        }
        if after is not None:
            payload = json.dumps(case, sort_keys=True, separators=(",", ":")).encode()
            case["review_revision"] = hashlib.sha256(payload).hexdigest()
        cases.append(case)
    candidate_context = {"pack_id": pack.id, "action": action["name"],
                         "baseline": dict(action["trigger_condition"]),
                         "candidate": candidate_condition}
    return {
        "candidate_hash": hashlib.sha256(json.dumps(candidate_context, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "pack_id": pack.id, "action": action["name"],
        "baseline_condition": dict(action["trigger_condition"]),
        "candidate_condition": candidate_condition,
        "total": len(baseline), "unaffected": len(baseline) - len(cases),
        "baseline_failures": baseline_failures,
        "counts": {status: sum(item["status"] == status for item in cases)
                   for status in ("changed", "unchanged", "blocked")},
        "cases": cases,
    }


def table_snapshot_preview(pack: DomainPack, action_name: str, subject_type: str | None = None,
                           number: int | None = None, snapshot_set: str | None = None):
    action = pack.action(action_name)
    if action is None or not action.get("trigger_condition"):
        raise LookupError("Action does not have a validated table snapshot trigger condition.")
    condition = action["trigger_condition"]
    subject = subject_type or condition["subject_type"]
    if subject != condition["subject_type"]:
        raise ValueError("Object type does not match the action condition.")
    snapshot_name = snapshot_set or pack.snapshot_names()[0]
    relation = condition["edge_type"]
    edge = _edge_definition(pack, relation)
    domain, range_type = pack.edge_types[relation]["domain"], pack.edge_types[relation]["range"]
    orientation = "outgoing" if subject in domain and condition["target_type"] in range_type else "incoming"
    if condition["edge_orientation"] != orientation:
        raise ValueError("Snapshot evaluator direction does not match the action condition.")
    source_type = edge["source_type"]
    target_type = edge["target_type"]
    source_rows = _read(pack.snapshot_file(snapshot_name, edge["source_file"]))
    target_rows = _read(pack.snapshot_file(snapshot_name, edge["target_file"]))
    id_fields = pack.manifest["runtime"]["id_fields"]
    targets_by_source = {
        _record_id(row, id_fields, source_type): _targets(row, edge)[0] for row in source_rows
    }

    if orientation == "outgoing":
        subject_rows = [row for row in source_rows if _record_id(row, id_fields, source_type) == number]
    else:
        subject_rows = [row for row in target_rows if _record_id(row, id_fields, target_type) == number]
    if number is not None and not subject_rows:
        raise LookupError(f"Object is outside the {snapshot_name!r} snapshot.")

    def answer(row):
        row_id = _record_id(row, id_fields, subject)
        if orientation == "outgoing":
            neighbors = _targets(row, edge)[0]
        else:
            neighbors = sorted(source_id for source_id, targets in targets_by_source.items() if row_id in targets)
        readable = (row.get(edge["source_field"]) is not None) if orientation == "outgoing" else all(
            source_row.get(edge["source_field"]) is not None for source_row in source_rows
        )
        missing = _absence(neighbors, readable)
        checks = {"missing_in_snapshot": missing}
        status, deciding = _verdict(checks)
        alternative_checks = {"present_in_snapshot": {"met": "unmet", "unmet": "met", "unknown": "unknown"}[missing]}
        when_status, when_deciding = _verdict(alternative_checks)
        evidence = []
        for target in neighbors:
            target_row = row if orientation == "incoming" else next(
                (candidate for candidate in target_rows
                 if _record_id(candidate, id_fields, target_type) == target), None
            )
            evidence.append({
                "source_type": source_type,
                "target_type": target_type,
                "source": target if orientation == "incoming" else row_id,
                "target": row_id if orientation == "incoming" else target,
                "properties": target_row or {},
            })
        return {
            "subject_type": subject, "number": row_id, "relation": relation,
            "edge_direction": orientation, "state_check": "met",
            "missing_in_snapshot": missing, "missing_in_history": "unmet" if neighbors else "unknown",
            "checked_records": len(source_rows), "trigger_status": status,
            "deciding_checks": deciding, "when_present_status": when_status,
            "when_present_deciding_checks": when_deciding, "evidence": evidence,
        }

    if number is None:
        return {"objects": [{
            "number": answer(row)["number"], "trigger_status": answer(row)["trigger_status"],
            "when_present_status": answer(row)["when_present_status"],
        } for row in subject_rows]}
    return answer(subject_rows[0])


def action_trial(pack: DomainPack, action_name: str, subject_type=None, number=None, snapshot_set=None):
    action = pack.action(action_name)
    if action is None:
        raise LookupError("Action is not declared by this domain pack.")
    snapshot_name = snapshot_set or pack.snapshot_names()[0]
    result = table_snapshot_preview(pack, action_name, subject_type, number, snapshot_name)
    return {
        "pack_id": pack.id, "action": action_name, "subject_type": subject_type or action.get("applies_to", [None])[0],
        "number": number, "snapshot_set": snapshot_name,
        "snapshot_scope": pack.manifest["source"]["snapshot_sets"][snapshot_name].get("scope"),
        "trigger_condition": dict(action.get("trigger_condition") or {}), "result": result,
    }
