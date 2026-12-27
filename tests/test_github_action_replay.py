import unittest
from unittest.mock import patch

from aletheia.ontology import github_snapshot
from evals.github_action_replay import replay
from scripts.import_kubeblocks_github_dataset import GraphBuilder
from scripts.register_kubeblocks_github_actions import ACTIONS


class GitHubActionReplayTest(unittest.TestCase):
    def test_golden_questions(self):
        rows = replay()
        self.assertEqual({row["action"] for row in rows}, {a["name"] for a in ACTIONS if a.get("trigger_condition")})
        self.assertEqual(len({row["id"] for row in rows}), len(rows))
        self.assertFalse({r["id"]: r["differences"] for r in rows if r["differences"]})

    def test_reversed_import_edges_fail_both_closes_questions(self):
        add_edge = GraphBuilder.add_edge

        def reverse_closes(graph, relation, source, target):
            if relation == "CLOSES":
                source, target = target, source
            add_edge(graph, relation, source, target)

        with patch.object(GraphBuilder, "add_edge", reverse_closes):
            results = {r["id"]: r for r in replay()}
        for case in ("pr-closes-issue", "issue-closed-by-pr"):
            self.assertIn("graph_neighbors", results[case]["differences"])
            self.assertEqual(results[case]["actual"]["graph_neighbors"], [])

    def test_incomplete_absence_cannot_pass_as_a_confirmed_gap(self):
        absence = github_snapshot._absence
        with patch.object(github_snapshot, "_absence", lambda edges, complete: absence(edges, True)):
            results = {r["id"]: r for r in replay()}
        for case in ("pr-field-omitted", "reverse-scan-incomplete"):
            self.assertEqual(results[case]["differences"]["trigger_status"], {"expected": "unknown", "actual": "met"})

    def test_changed_action_condition_is_reported(self):
        action = next(a for a in ACTIONS if a["name"] == "RequestIssueLinkForOrphanedPullRequest")
        with patch.dict(action["trigger_condition"], direction="has"):
            row = next(r for r in replay() if r["id"] == "pr-closes-issue")
            self.assertIn("trigger_condition", row["differences"])
            self.assertEqual(row["differences"]["trigger_status"], {"expected": "unmet", "actual": "met"})
