import json
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from aletheia.domain_pack import DomainPackError, list_domain_packs, load_domain_pack
from aletheia.ontology.table_snapshot import action_trial, aggregate_replay_reviews, compare_condition_change, compare_schema_change, table_snapshot_preview
from scripts.import_kubeblocks_github_dataset import DEFAULT_REPO_SLUG, DEFAULT_TENANT_ID, EDGE_TYPES, NODE_TYPES


class DomainPackContractTest(unittest.TestCase):
    def test_kubeblocks_pack_is_complete(self):
        pack = load_domain_pack("kubeblocks-github")
        self.assertEqual(pack.tenant_id, "kubeblocks-github-v1")
        self.assertEqual(len(pack.actions), 9)
        self.assertEqual(len(pack.competency_questions), 12)
        self.assertEqual(pack.snapshot_names(), ["captured", "field_omitted"])
        self.assertIn("CLOSES", pack.edge_types)
        self.assertEqual(DEFAULT_TENANT_ID, pack.tenant_id)
        self.assertEqual(DEFAULT_REPO_SLUG, pack.manifest["source"]["repository"])
        self.assertEqual(NODE_TYPES, pack.manifest["schema"]["node_types"])
        self.assertEqual(EDGE_TYPES, {
            name: (definition["domain"], definition["range"])
            for name, definition in pack.edge_types.items()
        })
        self.assertEqual({
            action["name"]: action["trigger_condition"]
            for action in pack.actions if action.get("trigger_condition")
        }, {
            "SuggestAssigneeForIssue": {
                "subject_type": "Issue", "edge_orientation": "outgoing", "edge_type": "ASSIGNED_TO",
                "direction": "lacks", "target_type": "User",
            },
            "RequestIssueLinkForOrphanedPullRequest": {
                "subject_type": "PullRequest", "edge_orientation": "outgoing", "edge_type": "CLOSES",
                "direction": "lacks", "target_type": "Issue",
            },
            "FlagMergeWithoutReviewGovernanceRisk": {
                "subject_type": "PullRequest", "edge_orientation": "outgoing", "edge_type": "REVIEW_REQUESTED",
                "direction": "lacks", "target_type": "User",
            },
            "FlagUndocumentedIssueClosure": {
                "subject_type": "Issue", "edge_orientation": "incoming", "edge_type": "CLOSES",
                "direction": "lacks", "target_type": "Issue",
            },
        })

    def test_listing_and_validation_entrypoints(self):
        packs = list_domain_packs()
        self.assertEqual([pack.id for pack in packs], ["fraud-ecommerce", "kubeblocks-github"])
        summaries = {pack.id: pack.summary() for pack in packs}
        self.assertEqual(summaries["kubeblocks-github"]["competency_question_count"], 12)
        self.assertEqual(summaries["fraud-ecommerce"]["source_kind"], "table_snapshot")
        self.assertEqual(summaries["fraud-ecommerce"]["competency_question_count"], 6)

    def test_unknown_pack_is_rejected(self):
        with self.assertRaises(DomainPackError):
            load_domain_pack("does-not-exist")

    def test_snapshot_paths_cannot_escape_the_pack(self):
        pack = load_domain_pack("kubeblocks-github")
        with self.assertRaises(DomainPackError):
            pack.resolve("../pack.json")

    def test_inconsistent_action_relation_is_rejected(self):
        pack = load_domain_pack("kubeblocks-github")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            copied = root / pack.id
            copied.mkdir()
            manifest = json.loads((pack.path / "pack.json").read_text())
            actions = json.loads((pack.path / "actions.json").read_text())
            questions = json.loads((pack.path / "competency_questions.json").read_text())
            actions[2]["trigger_condition"]["edge_type"] = "DOES_NOT_EXIST"
            (copied / "pack.json").write_text(json.dumps(manifest))
            (copied / "actions.json").write_text(json.dumps(actions))
            (copied / "competency_questions.json").write_text(json.dumps(questions))
            for name in pack.snapshot_names():
                source = pack.snapshot_path(name)
                destination = copied / "snapshots" / name
                destination.mkdir(parents=True)
                for filename in source.iterdir():
                    destination.joinpath(filename.name).write_bytes(filename.read_bytes())
            with self.assertRaises(DomainPackError):
                load_domain_pack(pack.id, root)


class FraudTableSnapshotTrialTest(unittest.TestCase):
    def test_pinned_pack_loads_declared_table_files(self):
        pack = load_domain_pack("fraud-ecommerce")
        self.assertEqual(pack.manifest["source"]["kind"], "table_snapshot")
        self.assertEqual(pack.edge_types["FROM_IP_RANGE"], {
            "domain": ["Transaction"], "range": ["IpRange"],
        })
        self.assertEqual(pack.snapshot_file("captured", "records.json").name, "records.json")
        with self.assertRaises(DomainPackError):
            pack.snapshot_file("captured", "pull_requests.json")

    def test_outgoing_trial_resolves_target_evidence(self):
        pack = load_domain_pack("fraud-ecommerce")
        result = table_snapshot_preview(pack, "FlagTransactionWithoutSourceIp", "Transaction", 1, "captured")
        self.assertEqual(result["edge_direction"], "outgoing")
        self.assertEqual(result["trigger_status"], "unmet")
        self.assertEqual(result["evidence"], [{
            "source_type": "Transaction", "target_type": "IpRange",
            "source": 1, "target": 100001,
            "properties": {
                "range_id": 100001, "lower_bound_ip_address": 729808896,
                "upper_bound_ip_address": 734003199, "country": "Japan",
            },
        }])

    def test_incoming_reverse_lookup_preserves_edge_direction(self):
        pack = load_domain_pack("fraud-ecommerce")
        result = table_snapshot_preview(pack, "AuditSourceIpUsage", "IpRange", 100001, "captured")
        evidence = result["evidence"]
        self.assertEqual(result["edge_direction"], "incoming")
        self.assertEqual(result["trigger_status"], "unmet")
        self.assertEqual(evidence[0]["source"], 1)
        self.assertEqual(evidence[0]["target"], 100001)
        self.assertEqual(evidence[0]["properties"]["range_id"], 100001)

    def test_confirmed_absence_is_separate_from_omitted_field(self):
        pack = load_domain_pack("fraud-ecommerce")
        absence = table_snapshot_preview(pack, "FlagTransactionWithoutSourceIp", "Transaction", 7, "captured")
        omitted = table_snapshot_preview(pack, "FlagTransactionWithoutSourceIp", "Transaction", 1, "field_omitted")
        self.assertEqual(absence["missing_in_snapshot"], "met")
        self.assertEqual(absence["trigger_status"], "met")
        self.assertEqual(absence["missing_in_history"], "unknown")
        self.assertEqual(omitted["missing_in_snapshot"], "unknown")
        self.assertEqual(omitted["trigger_status"], "unknown")
        self.assertEqual(omitted["evidence"], [])

    def test_inverted_edge_orientation_is_rejected(self):
        pack = load_domain_pack("fraud-ecommerce")
        actions = deepcopy(pack.actions)
        actions[0]["trigger_condition"]["edge_orientation"] = "incoming"
        inverted = replace(pack, actions=actions)
        with self.assertRaises(ValueError):
            action_trial(inverted, "FlagTransactionWithoutSourceIp", "Transaction", 1, "captured")

    def test_schema_rename_replays_all_pinned_cases_without_status_change(self):
        pack = load_domain_pack("fraud-ecommerce")
        report = compare_schema_change(pack, {
            "relation": "FROM_IP_RANGE",
            "candidate": {"name": "MAPS_TO_IP", "domain": ["Transaction"], "range": ["IpRange"]},
        })
        self.assertRegex(report["candidate_hash"], r"^[0-9a-f]{64}$")
        self.assertEqual(report["counts"], {"changed": 0, "unchanged": 6, "blocked": 0})
        self.assertTrue(all(row["after"]["relation"] == "MAPS_TO_IP" for row in report["cases"]))
        self.assertTrue(all(row["before"]["evidence"] == row["after"]["evidence"] for row in report["cases"]))

    def test_changed_edge_signature_is_blocked_before_approval(self):
        pack = load_domain_pack("fraud-ecommerce")
        report = compare_schema_change(pack, {
            "relation": "FROM_IP_RANGE",
            "candidate": {"name": "SIGNATURE_ONLY", "domain": ["Transaction"], "range": ["Country"]},
        })
        self.assertEqual(report["counts"], {"changed": 0, "unchanged": 0, "blocked": 6})
        self.assertTrue(all(row["after"] is None and row["error"] for row in report["cases"]))

    def test_direction_change_is_replayed_separately(self):
        pack = load_domain_pack("fraud-ecommerce")
        report = compare_condition_change(pack, {
            "action": "FlagTransactionWithoutSourceIp",
            "trigger_condition": {
                "subject_type": "Transaction", "edge_orientation": "outgoing",
                "edge_type": "FROM_IP_RANGE", "direction": "has", "target_type": "IpRange",
            },
        })
        self.assertEqual(report["counts"], {"changed": 2, "unchanged": 2, "blocked": 0})
        self.assertEqual([row["status"] for row in report["cases"]], ["changed", "changed", "unchanged", "unchanged"])
        report["cases"][0]["review_revision"] = "r1"
        report["cases"][1]["review_revision"] = "r2"
        agreement = aggregate_replay_reviews(report, [
            {"case_id": "transaction-has-source-ip", "case_revision": "r1", "reviewer": "A",
             "reviewed_verdict": "met", "follow_up": "none", "saved_at": "2026-01-01T00:00:00Z"},
            {"case_id": "transaction-has-source-ip", "case_revision": "r1", "reviewer": "B",
             "reviewed_verdict": "unmet", "follow_up": "revise_rule", "saved_at": "2026-01-02T00:00:00Z"},
            {"case_id": "transaction-has-no-covered-ip", "case_revision": "stale", "reviewer": "C",
             "reviewed_verdict": "unknown", "follow_up": "none", "saved_at": "2026-01-03T00:00:00Z"},
        ])
        self.assertEqual(agreement["counts"], {
            "reviewed_cases": 1, "reviewers": 2,
            "verdict_disagreements": 1, "follow_up_disagreements": 1,
        })
        self.assertTrue(agreement["cases"][0]["verdict_disagreement"])
        self.assertEqual(agreement["cases"][1]["reviews"], [])
        with self.assertRaises(ValueError):
            compare_condition_change(pack, {
                "action": "FlagTransactionWithoutSourceIp",
                "trigger_condition": {
                    "subject_type": "Transaction", "edge_orientation": "incoming",
                    "edge_type": "FROM_IP_RANGE", "direction": "lacks", "target_type": "IpRange",
                },
            })
