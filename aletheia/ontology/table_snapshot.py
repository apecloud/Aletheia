"""Read-only action evaluation for declared table-snapshot domain packs."""

from __future__ import annotations

import json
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
