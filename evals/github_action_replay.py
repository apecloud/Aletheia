"""Replay KubeBlocks GitHub competency questions against a pinned local snapshot."""

import argparse
import json
from pathlib import Path

from aletheia.ontology.github_snapshot import snapshot_preview
from scripts.import_kubeblocks_github_dataset import DEFAULT_REPO_SLUG, EDGE_TYPES, build_graph, issue_id, pr_id
from scripts.register_kubeblocks_github_actions import ACTIONS


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "github_actions"
CHECKS = ("state_check", "missing_in_snapshot", "missing_in_history", "missing_before_merge",
          "has_label", "review_window_elapsed")


def observe(case, action, graph, directory):
    subject, number = case["subject_type"], case["number"]
    condition = action["trigger_condition"]
    relation, target = condition["edge_type"], condition["target_type"]
    domain, range_types = EDGE_TYPES[relation]
    if subject not in action["applies_to"]:
        raise ValueError(f"{action['name']} does not apply to {subject}")
    if subject in domain and target in range_types:
        local, remote = "source_id", "target_id"
    elif target in domain and subject in range_types:
        local, remote = "target_id", "source_id"
    else:
        raise ValueError(f"{subject} and {target} do not match {relation}: {domain} → {range_types}")

    vertex = {"PullRequest": pr_id, "Issue": issue_id}[subject](number)
    if vertex not in graph.nodes[subject]:
        raise ValueError(f"Missing {subject} vertex {vertex}")
    neighbors = sorted({edge[remote] for edge in graph.edges[relation] if edge[local] == vertex})
    for neighbor in neighbors:
        if neighbor not in graph.nodes[target]:
            raise ValueError(f"{relation} endpoint {neighbor} is missing from {target} in this fixture")

    preview = snapshot_preview(relation, subject, number, directory)
    verdict = {"lacks": "trigger_status", "has": "when_present_status"}[condition["direction"]]
    return {
        "trigger_condition": dict(condition),
        "edge_direction": preview["edge_direction"],
        "checked_records": preview["checked_records"],
        "graph_neighbors": neighbors,
        "evidence": preview["evidence"],
        "checks": {key: preview[key] for key in CHECKS if key in preview},
        "trigger_status": preview[verdict],
    }


def replay():
    cases = json.loads((FIXTURES / "cases.json").read_text())
    actions = {action["name"]: action for action in ACTIONS}
    graphs = {}
    results = []
    for case in cases:
        directory = FIXTURES / case["snapshot"]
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
        results.append({**case, "actual": actual, "differences": differences})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="include each question, scope, expected and actual evidence")
    args = parser.parse_args()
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
