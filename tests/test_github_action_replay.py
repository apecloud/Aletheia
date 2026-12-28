import unittest
from unittest.mock import patch

from aletheia.ontology import github_snapshot
from evals.github_action_replay import compare_candidate, compare_schema_change, replay
from evals.github_action_replay import ACTIONS
from scripts.import_kubeblocks_github_dataset import GraphBuilder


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

    def test_compare_candidate_uses_same_evidence_and_retains_unknown(self):
        proposal = {"action": "RequestIssueLinkForOrphanedPullRequest",
                    "trigger_condition": {"subject_type": "PullRequest", "edge_orientation": "outgoing",
                                          "edge_type": "CLOSES", "direction": "has", "target_type": "Issue"}}
        report = compare_candidate(proposal)
        self.assertEqual(report["counts"], {"changed": 2, "unchanged": 2, "blocked": 0})
        self.assertEqual((report["total"], report["unaffected"], report["baseline_failures"]), (12, 8, {}))
        rows = {r["id"]: r for r in report["cases"]}
        for row in rows.values():
            for field in ("checked_records", "edge_direction", "evidence", "graph_neighbors"):
                self.assertEqual(row["before"][field], row["after"][field])
        self.assertEqual(rows["pr-closes-issue"]["after"]["deciding_checks"], ["state_check", "present_in_snapshot"])
        self.assertEqual(rows["pr-field-omitted"]["after"]["trigger_status"], "unknown")
        self.assertEqual(rows["pr-field-omitted"]["after"]["deciding_checks"], ["present_in_snapshot"])
        self.assertEqual(report["baseline_condition"]["direction"], "lacks")

    def test_review_revision_tracks_the_candidate_and_case_evidence(self):
        proposal = {"action": "RequestIssueLinkForOrphanedPullRequest",
                    "trigger_condition": {"subject_type": "PullRequest", "edge_orientation": "outgoing",
                                          "edge_type": "CLOSES", "direction": "has", "target_type": "Issue"}}

        def revisions(candidate):
            return {row["id"]: row["review_revision"] for row in compare_candidate(candidate)["cases"]}

        original = revisions(proposal)
        reordered = {**proposal, "trigger_condition": dict(reversed(list(proposal["trigger_condition"].items())))}
        self.assertEqual(original, revisions(reordered))
        absence = {**proposal, "trigger_condition": {**proposal["trigger_condition"], "direction": "lacks"}}
        self.assertTrue(all(value != original[key] for key, value in revisions(absence).items()))

        rows = replay(proposal)
        case = next(row for row in rows if row["id"] == "pr-closes-issue")
        case["candidate"]["evidence"] = []
        with patch("evals.github_action_replay.replay", return_value=rows):
            updated = revisions(proposal)
        self.assertEqual([key for key in original if updated[key] != original[key]], [case["id"]])

    def test_relation_rename_replays_both_directions_with_the_same_evidence(self):
        proposal = {"relation": "CLOSES",
                    "candidate": {"name": "RESOLVES", "domain": ["PullRequest"], "range": ["Issue"]}}
        report = compare_schema_change(proposal)
        self.assertEqual(report["affected_actions"], ["RequestIssueLinkForOrphanedPullRequest",
                                                      "FlagUndocumentedIssueClosure"])
        self.assertEqual(report["counts"], {"changed": 0, "unchanged": 7, "blocked": 0})
        self.assertEqual((report["total"], report["unaffected"]), (12, 5))
        for row in report["cases"]:
            self.assertEqual(row["after"]["trigger_condition"]["edge_type"], "RESOLVES")
            self.assertTrue(row["review_revision"])
            for field in ("edge_direction", "checked_records", "graph_neighbors", "evidence", "checks", "trigger_status"):
                self.assertEqual(row["before"][field], row["after"][field])

    def test_changed_edge_signature_is_blocked_instead_of_reusing_the_old_evaluator(self):
        proposal = {"relation": "CLOSES",
                    "candidate": {"name": "LINKS", "domain": ["PullRequest"], "range": ["Repository"]}}
        report = compare_schema_change(proposal)
        self.assertTrue(report["signature_changed"])
        self.assertEqual(report["counts"], {"changed": 0, "unchanged": 0, "blocked": 7})
        self.assertTrue(all(row["after"] is None and
                            row["error"] == "No validated snapshot evaluator for the proposed edge signature."
                            and row["review_revision"] for row in report["cases"]))

    def test_malformed_schema_change_is_rejected(self):
        proposals = (
            None,
            {},
            {"relation": "UNKNOWN", "candidate": {"name": "RESOLVES", "domain": ["PullRequest"], "range": ["Issue"]}},
            {"relation": "CLOSES", "candidate": {"name": "RESOLVES", "domain": ["Spaceship"], "range": ["Issue"]}},
            {"relation": "CLOSES", "candidate": {"name": "review requested", "domain": ["PullRequest"], "range": ["Issue"]}},
        )
        for proposal in proposals:
            with self.subTest(proposal=proposal), self.assertRaises(ValueError):
                compare_schema_change(proposal)

    def test_identical_candidate_and_an_unavailable_relation(self):
        proposal = {"action": "FlagUndocumentedIssueClosure",
                    "trigger_condition": {"subject_type": "Issue", "edge_orientation": "incoming",
                                          "edge_type": "CLOSES", "direction": "lacks", "target_type": "Issue"}}
        self.assertEqual(compare_candidate(proposal)["counts"], {"changed": 0, "unchanged": 3, "blocked": 0})
        for override in ({"edge_type": "RESOLVES"}, {"target_type": "User"}, {"edge_orientation": "outgoing"}):
            updated = {**proposal, "trigger_condition": {**proposal["trigger_condition"], **override}}
            report = compare_candidate(updated)
            self.assertEqual(report["counts"], {"changed": 0, "unchanged": 0, "blocked": 3})
            self.assertTrue(all(row["before"] and row["after"] is None and row["error"] for row in report["cases"]))
            self.assertTrue(all("review_revision" not in row for row in report["cases"]))

    def test_malformed_candidate_is_rejected(self):
        for proposal in (None, {}, {"action": "Unknown", "trigger_condition": {}},
                         {"action": "SuggestAssigneeForIssue", "trigger_condition": {"direction": "has"}}):
            with self.subTest(proposal=proposal), self.assertRaises(ValueError):
                compare_candidate(proposal)

    def test_candidate_names_and_conditions_are_normalized(self):
        proposal = {"action": " RequestIssueLinkForOrphanedPullRequest ",
                    "trigger_condition": {"subject_type": " PullRequest ", "edge_orientation": " outgoing ",
                                          "edge_type": " CLOSES ", "direction": " has ",
                                          "target_type": " Issue "}}
        report = compare_candidate(proposal)
        self.assertEqual(report["action"], "RequestIssueLinkForOrphanedPullRequest")
        self.assertEqual(report["candidate_condition"], {"subject_type": "PullRequest", "edge_orientation": "outgoing",
                                                         "edge_type": "CLOSES", "direction": "has",
                                                         "target_type": "Issue"})
        self.assertEqual(report["counts"], {"changed": 2, "unchanged": 2, "blocked": 0})
