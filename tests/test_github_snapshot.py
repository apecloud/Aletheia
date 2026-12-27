import json
import tempfile
import unittest
from pathlib import Path

from aletheia.ontology.github_snapshot import closes_preview, snapshot_preview


class GitHubClosesPreviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.prs = [
            {"number": 1, "title": "Correct the status", "merged_at": "2026-01-01", "closes_issue_numbers": [3, 3]},
            {"number": 2, "merged_at": None, "closes_issue_numbers": []},
        ]
        self.write_prs()
        (self.directory / "issues.json").write_text(json.dumps([
            {"number": 3, "state": "closed"}, {"number": 4, "state": "open"},
        ]))

    def write_prs(self):
        (self.directory / "pull_requests.json").write_text(json.dumps(self.prs))

    def preview(self, kind, number=None):
        return closes_preview(kind, number, self.directory)

    def test_direction_and_evidence(self):
        pr = self.preview("PullRequest", 1)
        issue = self.preview("Issue", 3)
        self.assertEqual((pr["edge_direction"], issue["edge_direction"]), ("outgoing", "incoming"))
        self.assertEqual(pr["title"], "Correct the status")
        self.assertIsNone(issue["title"])
        for result in [pr, issue]:
            self.assertEqual(result["state_check"], "met")
            self.assertEqual(result["evidence"], [{"pull_request": 1, "issue": 3}])
            self.assertEqual(result["missing_in_history"], "unmet")
            self.assertEqual(result["missing_in_snapshot"], "unmet")

    def test_closing_phrase_matches_the_recorded_edge_in_both_directions(self):
        self.prs[0].update(title="Fix: #30", body_excerpt="Refs #4; ReSolves: #3 and closes #30.")
        self.write_prs()
        expected = {"field": "body", "text": "ReSolves: #3"}
        for kind, number in (("PullRequest", 1), ("Issue", 3)):
            edges = self.preview(kind, number)["evidence"]
            self.assertEqual(edges, [{"pull_request": 1, "issue": 3, "source": expected}])
        self.prs[0]["title"] = "Fixed #3"
        self.write_prs()
        self.assertEqual(self.preview("Issue", 3)["evidence"][0]["source"], {"field": "title", "text": "Fixed #3"})

    def test_source_counts_match_recorded_edges_in_each_direction(self):
        self.prs[0].update(title="Closes #4; fixes #99", closes_issue_numbers=[3, 4, 4, None])
        self.prs.append({"number": 5, "title": "Resolved #3", "closes_issue_numbers": [3]})
        self.write_prs()
        for kind, expected in (
            ("PullRequest", {1: (1, 1), 2: (0, 0), 5: (1, 0)}),
            ("Issue", {3: (1, 1), 4: (1, 0)}),
        ):
            for row in self.preview(kind)["objects"]:
                with self.subTest(kind=kind, number=row["number"]):
                    quoted, missing = expected[row["number"]]
                    self.assertEqual(row["closing_source_counts"], {"quoted": quoted, "missing": missing})
                    edges = self.preview(kind, row["number"])["evidence"]
                    self.assertEqual(sum("source" in edge for edge in edges), quoted)
                    self.assertEqual(len(edges), quoted + missing)
        rows = snapshot_preview("ASSIGNED_TO", "Issue", directory=self.directory)["objects"]
        self.assertTrue(all("closing_source_counts" not in row for row in rows))

    def test_export_retains_a_phrase_beyond_the_excerpt(self):
        from scripts.fetch_kubeblocks_github_data import simplify_pr

        body = "x" * 491 + " Fixes #30"
        self.prs[0] = simplify_pr({"number": 1, "title": "Closes #3", "body": body})
        self.assertEqual(self.prs[0]["closes_issue_numbers"], [3, 30])
        self.assertTrue(self.prs[0]["body_excerpt"].endswith("#3"))
        self.write_prs()
        edges = self.preview("PullRequest", 1)["evidence"]
        self.assertEqual(edges[1]["source"], {"field": "body", "text": "Fixes #30"})
        self.prs[0].pop("closes_body_phrases")
        self.prs[0]["title"] = "Refs #3"
        self.write_prs()
        self.assertEqual(self.preview("PullRequest", 1)["evidence"], [
            {"pull_request": 1, "issue": 3}, {"pull_request": 1, "issue": 30},
        ])

    def test_sampled_absence_and_state_are_independent(self):
        for result in [self.preview("PullRequest", 2), self.preview("Issue", 4)]:
            self.assertEqual(result["state_check"], "unmet")
            self.assertEqual(result["missing_in_snapshot"], "met")
            self.assertEqual(result["missing_in_history"], "unknown")

    def test_incomplete_record_and_known_witness(self):
        self.prs.append({"number": 5})
        self.write_prs()
        pr = self.preview("PullRequest", 5)
        self.assertEqual(pr["state_check"], "unknown")
        self.assertEqual(pr["missing_in_snapshot"], "unknown")
        self.assertEqual(self.preview("Issue", 4)["missing_in_snapshot"], "unknown")
        self.assertEqual(self.preview("Issue", 3)["missing_in_snapshot"], "unmet")

    def test_duplicate_valid_targets_are_not_incomplete(self):
        (self.directory / "issues.json").write_text(json.dumps([
            {"number": 3, "state": "closed"}, {"number": 4, "state": "closed"},
        ]))
        self.assertEqual(self.preview("Issue", 4)["missing_in_snapshot"], "met")
        self.assertEqual(self.preview("Issue", 3)["missing_in_snapshot"], "unmet")
        self.assertEqual(self.preview("PullRequest", 1)["evidence"], [
            {"pull_request": 1, "issue": 3},
        ])

    def test_scope_and_selection(self):
        self.assertEqual([p["number"] for p in self.preview("PullRequest")["objects"]], [1, 2])
        with self.assertRaises(LookupError):
            self.preview("Issue", 1)
        with self.assertRaises(ValueError):
            self.preview("Commit", 1)

    def test_assignee_with_incomplete_metadata_and_labels(self):
        issues = [
            {"number": 1, "state": "open", "assignees": [], "labels": [{"name": "bug"}]},
            {"number": 2, "state": "closed", "assignees": [None, {"login": "lin"}], "labels": []},
            {"number": 3, "assignees": [{}]},
        ]
        (self.directory / "issues.json").write_text(json.dumps(issues))
        for number, expected in [(1, ("met", "met", "met")), (2, ("unmet", "unmet", "unmet")),
                                 (3, ("unknown", "unknown", "unknown"))]:
            with self.subTest(number=number):
                row = snapshot_preview("ASSIGNED_TO", "Issue", number, self.directory)
                self.assertEqual((row["state_check"], row["missing_in_snapshot"], row["has_label"]), expected)
                self.assertEqual(row["review_window_elapsed"], "unknown")
        self.assertEqual(snapshot_preview("ASSIGNED_TO", "Issue", 2, self.directory)["evidence"], [{"user": "lin"}])

    def test_requested_reviewer_cannot_establish_request_time(self):
        self.prs[0]["requested_reviewers"] = [{"login": "alex"}, {"login": "alex"}]
        self.prs[1]["requested_reviewers"] = []
        self.write_prs()
        positive = snapshot_preview("REVIEW_REQUESTED", "PullRequest", 1, self.directory)
        self.assertEqual(positive["evidence"], [{"user": "alex"}])
        self.assertEqual(positive["missing_in_snapshot"], "unmet")
        self.assertEqual(positive["missing_before_merge"], "unknown")
        empty = snapshot_preview("REVIEW_REQUESTED", "PullRequest", 2, self.directory)
        self.assertEqual(empty["missing_in_snapshot"], "met")
        self.assertEqual(empty["missing_in_history"], "unknown")
        with self.assertRaises(ValueError):
            snapshot_preview("REVIEW_REQUESTED", "Issue", 1, self.directory)

    def test_list_filter_agrees_with_detail_for_partial_and_missing_evidence(self):
        self.prs[0]["closes_issue_numbers"] = [3, None]
        self.prs[0]["requested_reviewers"] = [{"login": "lin"}, {}]
        self.prs[1]["requested_reviewers"] = []
        self.prs.append({"number": 5})
        self.write_prs()
        for relation, subject, expected in (
            ("CLOSES", "PullRequest", {1: "unmet", 2: "met", 5: "unknown"}),
            ("CLOSES", "Issue", {3: "unmet", 4: "unknown"}),
            ("REVIEW_REQUESTED", "PullRequest", {1: "unmet", 2: "met", 5: "unknown"}),
            ("ASSIGNED_TO", "Issue", {3: "unknown", 4: "unknown"}),
        ):
            with self.subTest(relation=relation, subject=subject):
                rows = snapshot_preview(relation, subject, directory=self.directory)["objects"]
                self.assertEqual({r["number"]: r["missing_in_snapshot"] for r in rows}, expected)
                for row in rows:
                    detail = snapshot_preview(relation, subject, row["number"], self.directory)
                    self.assertEqual(row["missing_in_snapshot"], detail["missing_in_snapshot"])

    def test_snapshot_trigger_decisions_and_reasons(self):
        self.prs.extend([
            {"number": 5, "merged_at": "2026-01-01", "closes_issue_numbers": []},
            {"number": 6, "merged_at": "2026-01-01", "requested_reviewers": [{"login": "lin"}]},
        ])
        self.write_prs()
        (self.directory / "issues.json").write_text(json.dumps([
            {"number": 3, "state": "closed", "assignees": [], "labels": []},
            {"number": 4, "state": "open", "assignees": [], "labels": [{"name": "bug"}]},
            {"number": 7, "state": "closed"},
        ]))
        for relation, kind, number, verdict, reasons in (
            ("CLOSES", "PullRequest", 1, "unmet", ["missing_in_snapshot"]),
            ("CLOSES", "PullRequest", 5, "met", ["state_check", "missing_in_snapshot"]),
            ("CLOSES", "Issue", 7, "unknown", ["missing_in_snapshot"]),
            ("ASSIGNED_TO", "Issue", 3, "unmet", ["state_check", "has_label"]),
            ("ASSIGNED_TO", "Issue", 4, "unknown", ["review_window_elapsed"]),
            ("REVIEW_REQUESTED", "PullRequest", 6, "unknown", ["missing_before_merge"]),
            ("REVIEW_REQUESTED", "PullRequest", 2, "unmet", ["state_check"]),
        ):
            with self.subTest(relation=relation, kind=kind, number=number):
                detail = snapshot_preview(relation, kind, number, self.directory)
                self.assertEqual(detail["trigger_status"], verdict)
                self.assertEqual(detail["deciding_checks"], reasons)
                rows = snapshot_preview(relation, kind, directory=self.directory)["objects"]
                self.assertEqual(next(row for row in rows if row["number"] == number)["trigger_status"], verdict)

    def test_presence_rule_impact_uses_the_same_evidence_and_other_conditions(self):
        self.prs.extend([
            {"number": 5, "merged_at": "2026-01-01", "closes_issue_numbers": []},
            {"number": 6, "merged_at": "2026-01-01"},
        ])
        self.write_prs()
        (self.directory / "issues.json").write_text(json.dumps([
            {"number": 3, "state": "closed"},
            {"number": 4, "state": "open", "assignees": [], "labels": [{"name": "bug"}]},
            {"number": 7, "state": "open", "assignees": [{"login": "lin"}], "labels": [{"name": "bug"}]},
        ]))
        for relation, kind, number, before, after, reason in (
            ("CLOSES", "PullRequest", 1, "unmet", "met", "present_in_snapshot"),
            ("CLOSES", "PullRequest", 5, "met", "unmet", "present_in_snapshot"),
            ("CLOSES", "PullRequest", 6, "unknown", "unknown", "present_in_snapshot"),
            ("CLOSES", "PullRequest", 2, "unmet", "unmet", "state_check"),
            ("CLOSES", "Issue", 3, "unmet", "met", "present_in_snapshot"),
            ("ASSIGNED_TO", "Issue", 4, "unknown", "unmet", "present_in_snapshot"),
            ("ASSIGNED_TO", "Issue", 7, "unmet", "unknown", "review_window_elapsed"),
            ("REVIEW_REQUESTED", "PullRequest", 5, "unknown", "unknown", "present_before_merge"),
        ):
            with self.subTest(relation=relation, kind=kind, number=number):
                rows = snapshot_preview(relation, kind, directory=self.directory)["objects"]
                row = next(obj for obj in rows if obj["number"] == number)
                detail = snapshot_preview(relation, kind, number, self.directory)
                for obj in (row, detail):
                    self.assertEqual((obj["trigger_status"], obj["when_present_status"]), (before, after))
                self.assertIn(reason, detail["when_present_deciding_checks"])
