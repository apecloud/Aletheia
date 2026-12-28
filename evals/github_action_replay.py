"""Replay KubeBlocks GitHub competency questions against a pinned local snapshot."""

import argparse
import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path

from aletheia.domain_pack import load_domain_pack
from aletheia.ontology.github_snapshot import snapshot_preview
from scripts.import_kubeblocks_github_dataset import DEFAULT_REPO_SLUG, EDGE_TYPES, build_graph, issue_id, pr_id


DOMAIN_PACK = load_domain_pack("kubeblocks-github")
ACTIONS = DOMAIN_PACK.actions
CHECKS = ("state_check", "missing_in_snapshot", "missing_in_history", "missing_before_merge",
          "has_label", "review_window_elapsed")
EDGE_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def observe(case, action, graph, directory, edge_types=None, relation_aliases=None):
    subject, number = case["subject_type"], case["number"]
    condition = action["trigger_condition"]
    relation, target = condition["edge_type"], condition["target_type"]
    schema = edge_types or EDGE_TYPES
    domain, range_types = schema[relation]
    stored_relation = (relation_aliases or {}).get(relation, relation)
    if subject not in action["applies_to"]:
        raise ValueError(f"{action['name']} does not apply to {subject}")
    if subject != condition["subject_type"]:
        raise ValueError(f"{action['name']} condition does not apply to {subject}")
    if subject in domain and target in range_types:
        orientation = "outgoing"
        local, remote = "source_id", "target_id"
    elif subject in range_types and target in range_types:
        orientation = "incoming"
        local, remote = "target_id", "source_id"
    else:
        raise ValueError(f"{subject} and {target} do not match {relation}: {domain} → {range_types}")
    if condition["edge_orientation"] != orientation:
        raise ValueError(f"{action['name']} edge_orientation does not match {relation}: {domain} → {range_types}")

    vertex = {"PullRequest": pr_id, "Issue": issue_id}[subject](number)
    if vertex not in graph.nodes[subject]:
        raise ValueError(f"Missing {subject} vertex {vertex}")
    neighbors = sorted({edge[remote] for edge in graph.edges[stored_relation] if edge[local] == vertex})
    neighbor_types = [target] if orientation == "outgoing" else [kind for kind in domain if kind != subject]
    for neighbor in neighbors:
        if not any(neighbor in graph.nodes[kind] for kind in neighbor_types):
            types = ", ".join(neighbor_types)
            raise ValueError(f"{relation} endpoint {neighbor} is missing from {types} in this fixture")

    preview = snapshot_preview(stored_relation, subject, number, directory)
    verdict = {"lacks": "trigger_status", "has": "when_present_status"}[condition["direction"]]
    deciding = "deciding_checks" if condition["direction"] == "lacks" else "when_present_deciding_checks"
    return {
        "deciding_checks": preview[deciding],
        "trigger_condition": dict(condition),
        "edge_direction": preview["edge_direction"],
        "checked_records": preview["checked_records"],
        "graph_neighbors": neighbors,
        "evidence": preview["evidence"],
        "checks": {key: preview[key] for key in CHECKS if key in preview},
        "trigger_status": preview[verdict],
    }


def replay(candidate=None):
    cases = DOMAIN_PACK.competency_questions
    actions = {action["name"]: action for action in ACTIONS}
    graphs = {}
    results = []
    for case in cases:
        directory = DOMAIN_PACK.snapshot_path(case["snapshot"])
        expected = case["expected"]
        try:
            if directory not in graphs:
                graphs[directory] = build_graph(directory, DEFAULT_REPO_SLUG)
            actual = observe(case, actions[case["action"]], graphs[directory], directory)
            differences = {key: {"expected": value, "actual": actual.get(key)}
                           for key, value in expected.items() if actual.get(key) != value}
        except (ValueError, OSError, LookupError) as exc:
            actual = None
            differences = {"evaluation": {"expected": expected, "error": str(exc)}}
        row = {**case, "actual": actual, "differences": differences}
        if candidate and case["action"] == candidate["action"]:
            condition = candidate["trigger_condition"]
            if differences:
                row["error"] = "Baseline differs from the fixed answer; review the baseline first."
            elif any(condition[key] != actual["trigger_condition"][key]
                     for key in ("subject_type", "edge_orientation", "edge_type", "target_type")):
                row["error"] = "No validated snapshot evaluator for the proposed relation direction."
            else:
                proposed = {**actions[case["action"]], "trigger_condition": condition}
                row["candidate"] = observe(case, proposed, graphs[directory], directory)
        results.append(row)
    return results


def _snapshot_graphs():
    graphs = {}
    for case in DOMAIN_PACK.competency_questions:
        directory = DOMAIN_PACK.snapshot_path(case["snapshot"])
        if directory not in graphs:
            graphs[directory] = build_graph(directory, DEFAULT_REPO_SLUG)
    return graphs


def _validate_edge_change(proposal):
    if not isinstance(proposal, dict) or set(proposal) != {"relation", "candidate"}:
        raise ValueError("Provide one relation and its complete candidate schema.")
    relation = proposal["relation"].strip() if isinstance(proposal["relation"], str) else ""
    if relation not in EDGE_TYPES:
        raise ValueError("Choose a relation declared by the domain pack.")
    candidate = proposal["candidate"]
    if not isinstance(candidate, dict) or set(candidate) != {"name", "domain", "range"}:
        raise ValueError("Candidate schema requires name, domain and range.")
    name = candidate["name"].strip() if isinstance(candidate["name"], str) else ""
    if not bool(EDGE_NAME.fullmatch(name)):
        raise ValueError("Candidate relation name must be an uppercase graph identifier.")
    if name != relation and name in EDGE_TYPES:
        raise ValueError("Candidate relation name is already declared.")
    endpoints = {}
    for endpoint in ("domain", "range"):
        values = candidate[endpoint]
        if not isinstance(values, list) or not values or not all(isinstance(value, str) for value in values):
            raise ValueError(f"Candidate {endpoint} must be a nonempty list of node types.")
        unknown = [value for value in values if value not in DOMAIN_PACK.manifest["schema"]["node_types"]]
        if unknown:
            raise ValueError(f"Candidate {endpoint} has unknown node types: {unknown}")
        endpoints[endpoint] = values
    return relation, {"name": name, "domain": endpoints["domain"], "range": endpoints["range"]}


def compare_schema_change(proposal):
    relation, candidate = _validate_edge_change(proposal)
    baseline_results = replay()
    baseline_failures = {row["id"]: row["differences"] for row in baseline_results if row["differences"]}
    if baseline_failures:
        raise ValueError("Baseline differs from the fixed answers; review the baseline before schema changes.")

    old_domain, old_range = EDGE_TYPES[relation]
    affected_actions = [deepcopy(action) for action in ACTIONS
                        if action.get("trigger_condition", {}).get("edge_type") == relation]
    action_names = {action["name"] for action in affected_actions}
    for action in affected_actions:
        action["trigger_condition"]["edge_type"] = candidate["name"]

    signature_changed = candidate["domain"] != old_domain or candidate["range"] != old_range
    edge_types = {**EDGE_TYPES, candidate["name"]: (candidate["domain"], candidate["range"])}
    relation_aliases = {candidate["name"]: relation}
    graphs = _snapshot_graphs()
    cases = []
    for row in baseline_results:
        if row["action"] not in action_names:
            continue
        action = next(item for item in affected_actions if item["name"] == row["action"])
        after = None
        error = None
        if signature_changed:
            error = "No validated snapshot evaluator for the proposed edge signature."
        else:
            try:
                snapshot = DOMAIN_PACK.snapshot_path(row["snapshot"])
                after = observe(row, action, graphs[snapshot], snapshot,
                                edge_types=edge_types, relation_aliases=relation_aliases)
            except (ValueError, OSError, LookupError) as exc:
                error = str(exc)
        status = "blocked" if after is None else (
            "changed" if row["actual"]["trigger_status"] != after["trigger_status"] else "unchanged")
        case = {
            "id": row["id"], "question": row["question"], "snapshot": row["snapshot"],
            "subject_type": row["subject_type"], "number": row["number"], "status": status,
            "before": row["actual"], "after": after, "error": error,
        }
        revision_payload = {
            "relation": relation,
            "baseline_schema": {"name": relation, "domain": old_domain, "range": old_range},
            "candidate_schema": candidate,
            "case": {
                "id": row["id"], "question": row["question"], "snapshot": row["snapshot"],
                "subject_type": row["subject_type"], "number": row["number"],
                "before": row["actual"], "after": after, "error": error,
            },
        }
        case["review_revision"] = hashlib.sha256(json.dumps(
            revision_payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        cases.append(case)

    return {
        "relation": relation,
        "baseline_schema": {"name": relation, "domain": old_domain, "range": old_range},
        "candidate_schema": candidate,
        "signature_changed": signature_changed,
        "affected_actions": [action["name"] for action in affected_actions],
        "total": len(baseline_results), "unaffected": len(baseline_results) - len(cases),
        "baseline_failures": {},
        "counts": {status: sum(item["status"] == status for item in cases)
                   for status in ("changed", "unchanged", "blocked")},
        "cases": cases,
    }



def compare_candidate(proposal):
    if not isinstance(proposal, dict) or set(proposal) != {"action", "trigger_condition"}:
        raise ValueError("Provide one action name and its complete trigger_condition.")
    action_name = proposal["action"].strip() if isinstance(proposal["action"], str) else ""
    action = next((a for a in ACTIONS if a["name"] == action_name and a.get("trigger_condition")), None)
    if not action:
        raise ValueError("Choose a GitHub action covered by the fixed competency questions.")
    condition = {
        key: value.strip() if isinstance(value, str) else value
        for key, value in proposal["trigger_condition"].items()
    }
    required_condition_fields = {"subject_type", "edge_orientation", "direction", "edge_type", "target_type"}
    if not isinstance(condition, dict) or set(condition) != required_condition_fields:
        raise ValueError("trigger_condition requires subject_type, edge_orientation, direction, edge_type and target_type.")
    if not all(isinstance(value, str) and value.strip() for value in condition.values()):
        raise ValueError("All trigger_condition fields must be nonempty strings.")
    if condition["direction"] not in ("has", "lacks"):
        raise ValueError("direction must be has or lacks.")
    if condition["edge_orientation"] not in ("incoming", "outgoing"):
        raise ValueError("edge_orientation must be incoming or outgoing.")

    results = replay({"action": action_name, "trigger_condition": condition})
    cases = []
    for row in results:
        if row["action"] != action["name"]:
            continue
        before, after = row["actual"], row.get("candidate")
        status = "blocked" if after is None else (
            "changed" if before["trigger_status"] != after["trigger_status"] else "unchanged")
        case = {
            "id": row["id"], "question": row["question"], "snapshot": row["snapshot"],
            "subject_type": row["subject_type"], "number": row["number"], "status": status,
            "before": before, "after": after, "error": row.get("error"),
        }
        if after is not None:
            payload = json.dumps(case, sort_keys=True, separators=(",", ":")).encode()
            case["review_revision"] = hashlib.sha256(payload).hexdigest()
        cases.append(case)
    return {
        "action": action["name"], "baseline_condition": action["trigger_condition"], "candidate_condition": condition,
        "total": len(results), "unaffected": len(results) - len(cases),
        "baseline_failures": {r["id"]: r["differences"] for r in results if r["differences"]},
        "counts": {status: sum(c["status"] == status for c in cases) for status in ("changed", "unchanged", "blocked")},
        "cases": cases,
    }

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="include each question, scope, expected and actual evidence")
    parser.add_argument("--candidate", type=Path, help="compare one proposed action condition with its template")
    parser.add_argument("--schema-candidate", type=Path, help="compare one relation schema change with its baseline")
    args = parser.parse_args()
    if args.candidate:
        try:
            report = compare_candidate(json.loads(args.candidate.read_text()))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            for row in report["cases"]:
                before, after = row["before"], row["after"]
                detail = row["error"] or f"{before['trigger_status']} → {after['trigger_status']} ({', '.join(after['deciding_checks'])})"
                print(f"{row['status'].upper()}  {row['id']} [{row['snapshot']}]  {row['question']}  {detail}")
            print(f"{report['counts']} · {report['unaffected']} outside this action")
            for case, diff in report["baseline_failures"].items():
                print(f"BASELINE FAIL  {case}  {json.dumps(diff, ensure_ascii=False)}")
        return int(bool(report["counts"]["blocked"] or report["baseline_failures"]))
    if args.schema_candidate:
        try:
            report = compare_schema_change(json.loads(args.schema_candidate.read_text()))
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        if args.json:
            print(json.dumps(report, indent=2, ensure_ascii=False))
        else:
            for row in report["cases"]:
                before, after = row["before"], row["after"]
                detail = row["error"] or f"{before['trigger_status']} → {after['trigger_status']}"
                print(f"{row['status'].upper()}  {row['id']} [{row['snapshot']}]  {row['question']}  {detail}")
            print(f"{report['counts']} · {report['unaffected']} outside this relation")
        return int(bool(report["counts"]["blocked"] or report["baseline_failures"]))
    results = replay()
    passed = sum(not result["differences"] for result in results)
    if args.json:
        print(json.dumps({"passed": passed, "total": len(results), "cases": results}, indent=2, ensure_ascii=False))
    else:
        for row in results:
            status = "FAIL" if row["differences"] else "PASS"
            print(f"{status}  {row['id']} [{row['snapshot']}]  {row['question']}")
            for field, delta in row["differences"].items():
                print(f"  {field}: {json.dumps(delta, ensure_ascii=False)}")
        print(f"{passed}/{len(results)} passed")
    return int(passed != len(results))


if __name__ == "__main__":
    raise SystemExit(main())
