import json
import re
import tempfile
import threading
import unittest
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.parse import quote
from urllib.request import ProxyHandler, Request, build_opener

from aletheia.ontology.github_snapshot import snapshot_preview
from aletheia.interfaces.api.repositories.review import ReviewRepository
from aletheia.interfaces.api.server import AletheiaServerHandler, LocalThreadingHTTPServer


@dataclass(frozen=True)
class FakeTenant:
    tenant_id: str = "tenant-a"
    namespace: str = "tenant_a"
    display_name: str = "Tenant A"
    graph_database: str = "tenant_a_graph"
    metadata_db_url: str = "sqlite:///:memory:"

    def public_dict(self):
        return {
            "tenant_id": self.tenant_id,
            "namespace": self.namespace,
            "display_name": self.display_name,
            "graph_database": self.graph_database,
            "status": "active",
        }


class FakeTenantRegistry:
    default_tenant_id = "tenant-a"

    def __init__(self):
        self.tenant = FakeTenant()

    def get(self, tenant_id=None):
        resolved = tenant_id or self.default_tenant_id
        if resolved != self.tenant.tenant_id:
            raise KeyError(resolved)
        return self.tenant

    def list_public(self):
        return [self.tenant.public_dict()]


class FakeReviewRepository:
    def __init__(self):
        self.tenant_registry = FakeTenantRegistry()
        self.last_filters = None
        self.replay_reviews = []

    def tenant(self, tenant_id=None):
        return self.tenant_registry.get(tenant_id)

    def list_artifacts(self, tenant, filters):
        self.last_filters = dict(filters)
        return {
            "tenant": tenant.public_dict(),
            "artifacts": [
                {
                    "canonical_key": "object:customer",
                    "artifact_type": "object",
                    "name": "Customer",
                    "status": "draft",
                }
            ],
            "stats": [{"artifact_type": "object", "status": "draft", "count": 1}],
        }

    def get_artifact(self, tenant, canonical_key):
        if canonical_key != "object:customer":
            return None
        return {
            "tenant": tenant.public_dict(),
            "canonical_key": canonical_key,
            "artifact_type": "object",
            "name": "Customer",
            "payload": {"object_name": "Customer"},
            "source_schema": {"kind": "object"},
            "evidence": [],
            "reviews": [],
            "canonical": {"status": "draft", "tenant_id": tenant.tenant_id},
            "used_by": [],
        }

    def save_replay_case_review(self, tenant, payload):
        review = {
            "case_id": payload["case_id"], "case_revision": payload["case_revision"],
            "decision": payload["review"]["decision"],
            "reviewed_verdict": payload["review"]["reviewed_verdict"],
            "reason": payload["review"]["reason"],
            "follow_up": payload["review"].get("follow_up", "unassigned"),
            "reviewer": payload["reviewer"], "saved_at": "2026-12-28T00:00:00Z",
        }
        self.last_replay_review = {**payload, "tenant_id": tenant.tenant_id}
        self.replay_reviews.append(review)
        return {"review": review, "reviews": self.replay_reviews, "candidate_hash": payload["candidate_hash"]}

    def list_replay_case_reviews(self, tenant, pack_id, candidate_kind, candidate_key, candidate_hash):
        if candidate_kind not in ("schema", "condition"):
            raise ValueError("candidate_kind must be schema or condition.")
        return {"reviews": list(self.replay_reviews), "candidate_hash": candidate_hash}


class FakeReasoningRepository:
    def __init__(self):
        self.last_status_filter = None
        self.last_question_body = None

    def list_tasks(self, tenant, status_filter=None):
        self.last_status_filter = status_filter
        return {
            "tenant": tenant.public_dict(),
            "tasks": [{"canonical_key": "task-a", "status": status_filter or "active"}],
        }

    def get_task(self, tenant, task_key):
        if task_key != "task-a":
            return None
        return {"tenant": tenant.public_dict(), "task": {"canonical_key": task_key}}

    def list_findings_registry(self, tenant, status=None, context=None, limit=50, filters=None):
        return {"tenant": tenant.public_dict(), "findings": [], "status": status, "context": context, "limit": limit}

    def create_question_task(self, tenant, body):
        self.last_question_body = dict(body)
        if not body.get("question"):
            raise ValueError("question is required")
        return {
            "tenant": tenant.public_dict(),
            "task": {
                "canonical_key": "question:test",
                "question": body["question"],
                "status": "active",
            },
        }


class FakeInstanceRepository:
    def default_center(self, tenant, include_draft=False):
        return None

    def full_graph(self, tenant, object_type=None, instance_id=None, limit=200):
        return None

    def neighborhood(self, tenant, object_type, instance_id, depth=1, limit=200):
        return None

    def proposed_graph_elements(self, tenant, **kwargs):
        return {"tenant": tenant.public_dict(), "elements": [], **kwargs}


class FakeAgentGatewayRepository:
    def list_settings(self, tenant):
        return {"tenant": tenant.public_dict(), "runtimes": [], "runs": []}


class ServerApiContractTest(unittest.TestCase):
    def setUp(self):
        self.review_repository = FakeReviewRepository()
        self.reasoning_repository = FakeReasoningRepository()

        class TestHandler(AletheiaServerHandler):
            repository = self.review_repository
            instance_repository = FakeInstanceRepository()
            reasoning_repository = self.reasoning_repository
            agent_gateway_repository = FakeAgentGatewayRepository()

            def log_message(self, fmt, *args):
                return

        self.server = LocalThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        self.opener = build_opener(ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _request_json(self, path, *, method="GET", body=None, headers=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = Request(
            f"{self.base_url}{path}",
            data=data,
            method=method,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        with self.opener.open(request, timeout=5) as response:
            payload = json.loads(response.read().decode("utf-8")) if response.length != 0 else None
            return response.status, dict(response.headers), payload

    def _request_error(self, path, *, method="GET", body=None):
        with self.assertRaises(HTTPError) as ctx:
            self._request_json(path, method=method, body=body)
        payload = json.loads(ctx.exception.read().decode("utf-8"))
        return ctx.exception.code, payload

    def test_browser_bootstrap_scripts_are_local_and_served(self):
        with self.opener.open(self.base_url, timeout=5) as response:
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            sources = re.findall(r'<script\b[^>]*\bsrc="([^"]+)"', response.read().decode())
        self.assertTrue(sources)
        for src in sources:
            with self.subTest(src=src):
                self.assertRegex(src, r"^/(?!/)")
                with self.opener.open(self.base_url + src, timeout=5) as response:
                    self.assertIn("javascript", response.headers["Content-Type"])
                    self.assertTrue(response.read())
                    if src.startswith("/vendor/"):
                        self.assertIn("immutable", response.headers["Cache-Control"])
                    else:
                        self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_candidate_replay_is_read_only_and_tenant_scoped(self):
        path = "/api/ontology/github-action-replay"
        self.assertEqual(self._request_error(path + "?tenant=tenant-a")[0], HTTPStatus.NOT_FOUND)
        tenant = "kubeblocks-github-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(tenant_id=tenant)
        query = urlencode({"tenant": tenant, "action": "RequestIssueLinkForOrphanedPullRequest",
                           "subject_type": "PullRequest", "edge_orientation": "outgoing",
                           "direction": "has", "edge_type": "CLOSES", "target_type": "Issue"})
        status, _, report = self._request_json(path + "?" + query)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(report["counts"], {"changed": 2, "unchanged": 2, "blocked": 0})
        self.assertEqual(self._request_error(path + "?tenant=" + tenant)[0], HTTPStatus.BAD_REQUEST)

    def test_schema_impact_replay_is_read_only_and_tenant_scoped(self):
        path = "/api/ontology/github-schema-impact"
        self.assertEqual(self._request_error(path + "?tenant=tenant-a")[0], HTTPStatus.NOT_FOUND)
        tenant = "kubeblocks-github-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(tenant_id=tenant)
        query = urlencode({"tenant": tenant, "relation": "CLOSES", "candidate_name": "RESOLVES",
                           "domain": "PullRequest", "range": "Issue"})
        status, _, report = self._request_json(path + "?" + query)
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(report["candidate_schema"]["name"], "RESOLVES")
        self.assertEqual(report["counts"], {"changed": 0, "unchanged": 7, "blocked": 0})
        self.assertEqual(self._request_error(path + "?tenant=" + tenant)[0], HTTPStatus.BAD_REQUEST)

    def test_github_closes_preview_checks_approval_and_directed_endpoints(self):
        tenant_id = "kubeblocks-github-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(tenant_id=tenant_id)
        definition = {"status": "approved", "payload": {"domain": ["PullRequest"], "range": ["Issue"]}}
        fixtures = Path(__file__).resolve().parents[1] / "domain_packs/kubeblocks-github/snapshots/captured"
        path = f"/api/ontology/github-condition-preview?tenant={tenant_id}&relation=CLOSES"
        self.server.RequestHandlerClass.github_snapshot_dir = fixtures
        with patch.object(self.review_repository, "get_artifact", return_value=definition), patch(
            "aletheia.interfaces.api.handler.snapshot_preview", wraps=snapshot_preview
        ) as run:
            _, _, pr = self._request_json(path + "&type=PullRequest&number=10822")
            _, _, issue = self._request_json(path + "&type=Issue&number=10816")
            self.assertEqual(pr["edge_direction"], "outgoing")
            self.assertEqual(issue["edge_direction"], "incoming")
            self.assertIn(pr["evidence"][0], issue["evidence"])
            definition["status"] = "proposed"
            self.assertEqual(self._request_error(path + "&type=Issue&number=10816")[0], HTTPStatus.CONFLICT)
            definition.update(status="approved", payload={"domain": ["Issue"], "range": ["PullRequest"]})
            self.assertEqual(self._request_error(path + "&type=Issue&number=10816")[0], HTTPStatus.CONFLICT)
            self.assertEqual(run.call_count, 2)

    def test_tenants_route_returns_public_tenant_contract_without_private_db_urls(self):
        status, _headers, payload = self._request_json("/api/tenants")

        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["default_tenant_id"], "tenant-a")
        self.assertEqual(payload["current"]["tenant_id"], "tenant-a")
        self.assertEqual(payload["tenants"][0]["graph_database"], "tenant_a_graph")
        self.assertNotIn("metadata_db_url", payload["current"])
        self.assertNotIn("source_db_url", payload["current"])

    def test_domain_pack_catalog_is_tenant_scoped(self):
        tenant_id = "kubeblocks-github-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(
            tenant_id=tenant_id,
            namespace="kubeblocks_github_v1",
            display_name="KubeBlocks GitHub Activity",
            graph_database="kubeblocks_kg",
        )
        _, _, response = self._request_json(f"/api/domain-packs?tenant={tenant_id}")
        self.assertEqual([row["id"] for row in response["packs"]], ["kubeblocks-github"])
        _, _, detail = self._request_json(f"/api/domain-packs/kubeblocks-github?tenant={tenant_id}")
        self.assertEqual(detail["pack"]["id"], "kubeblocks-github")
        self.assertEqual(detail["pack"]["competency_question_count"], 12)

        self.review_repository.tenant_registry.tenant = FakeTenant()
        _, _, other = self._request_json("/api/domain-packs")
        self.assertEqual(other["packs"], [])
        self.assertEqual(self._request_error("/api/domain-packs/kubeblocks-github")[0], HTTPStatus.NOT_FOUND)

    def test_domain_pack_action_trial_is_tenant_scoped_and_bidirectional(self):
        tenant_id = "kubeblocks-github-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(tenant_id=tenant_id)
        definition = {"status": "approved", "payload": {"domain": ["PullRequest"], "range": ["Issue"]}}
        base = "/api/domain-packs/kubeblocks-github/actions"
        with patch.object(self.review_repository, "get_artifact", return_value=definition):
            pr_action = quote("RequestIssueLinkForOrphanedPullRequest")
            _, _, pr = self._request_json(f"{base}/{pr_action}/trial?tenant={tenant_id}&type=PullRequest&number=10822")
            issue_action = quote("FlagUndocumentedIssueClosure")
            _, _, issue = self._request_json(f"{base}/{issue_action}/trial?tenant={tenant_id}&type=Issue&number=10816")
        self.assertEqual((pr["pack_id"], pr["snapshot_set"], pr["result"]["edge_direction"]), ("kubeblocks-github", "captured", "outgoing"))
        self.assertEqual((issue["pack_id"], issue["snapshot_set"], issue["result"]["edge_direction"]), ("kubeblocks-github", "captured", "incoming"))
        self.assertIn(pr["result"]["evidence"][0], issue["result"]["evidence"])
        self.assertEqual(self._request_error(f"{base}/Unknown/trial?tenant={tenant_id}")[0], HTTPStatus.NOT_FOUND)

    def test_table_snapshot_action_trial_is_tenant_scoped_and_bidirectional(self):
        tenant_id = "fraud-ecommerce-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(
            tenant_id=tenant_id,
            namespace="fraud_ecommerce_v1",
            display_name="Ecommerce Payment Fraud",
            graph_database="fraud_ecommerce_kg",
        )
        _, _, catalog = self._request_json(f"/api/domain-packs?tenant={tenant_id}")
        self.assertEqual([row["id"] for row in catalog["packs"]], ["fraud-ecommerce"])
        _, _, detail = self._request_json(f"/api/domain-packs/fraud-ecommerce?tenant={tenant_id}")
        self.assertEqual([row["name"] for row in detail["pack"]["actions"]], [
            "FlagTransactionWithoutSourceIp", "AuditSourceIpUsage",
            "EscalateConfirmedFraudCluster", "RemediateMissingDeviceInventory",
        ])
        self.assertEqual(len(detail["pack"]["competency_questions"]), 6)
        base = "/api/domain-packs/fraud-ecommerce/actions"
        outgoing_action = quote("FlagTransactionWithoutSourceIp")
        _, _, outgoing = self._request_json(
            f"{base}/{outgoing_action}/trial?tenant={tenant_id}&type=Transaction&number=1"
        )
        incoming_action = quote("AuditSourceIpUsage")
        _, _, incoming = self._request_json(
            f"{base}/{incoming_action}/trial?tenant={tenant_id}&type=IpRange&number=100001"
        )
        omitted_action = quote("FlagTransactionWithoutSourceIp")
        _, _, omitted = self._request_json(
            f"{base}/{omitted_action}/trial?tenant={tenant_id}&type=Transaction&number=1&snapshot=field_omitted"
        )
        self.assertEqual(outgoing["result"]["edge_direction"], "outgoing")
        self.assertEqual(outgoing["result"]["evidence"][0]["target"], 100001)
        self.assertEqual(incoming["result"]["edge_direction"], "incoming")
        self.assertEqual(incoming["result"]["evidence"][0]["source"], 1)
        self.assertEqual(omitted["result"]["trigger_status"], "unknown")
        _, _, detail = self._request_json(f"/api/domain-packs/fraud-ecommerce?tenant={tenant_id}")
        self.assertEqual(detail["pack"]["edge_types"]["FROM_IP_RANGE"]["domain"], ["Transaction"])

    def test_table_snapshot_ontology_change_replay_is_read_only(self):
        tenant_id = "fraud-ecommerce-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(
            tenant_id=tenant_id, namespace="fraud_ecommerce_v1",
            display_name="Ecommerce Payment Fraud", graph_database="fraud_ecommerce_kg",
        )
        base = "/api/domain-packs/fraud-ecommerce/actions"
        relation = quote("FROM_IP_RANGE")
        _, _, rename = self._request_json(
            f"{base}/{relation}/schema-impact?tenant={tenant_id}"
            f"&relation={relation}&candidate_name=MAPS_TO_IP&domain=Transaction&range=IpRange"
        )
        self.assertEqual(rename["counts"], {"changed": 0, "unchanged": 6, "blocked": 0})
        _, _, endpoint = self._request_json(
            f"{base}/{relation}/schema-impact?tenant={tenant_id}&relation={relation}"
            "&candidate_name=FROM_IP_RANGE&domain=Transaction&range=Country"
        )
        self.assertEqual(endpoint["counts"]["blocked"], 6)
        action = quote("FlagTransactionWithoutSourceIp")
        condition = urlencode({
            "subject_type": "Transaction", "edge_orientation": "outgoing",
            "edge_type": "FROM_IP_RANGE", "direction": "has", "target_type": "IpRange",
        })
        _, _, changed = self._request_json(f"{base}/{action}/condition-impact?tenant={tenant_id}&{condition}")
        self.assertEqual(changed["counts"], {"changed": 2, "unchanged": 2, "blocked": 0})
        self.review_repository.replay_reviews = [{
            "case_id": "transaction-has-source-ip", "case_revision": changed["cases"][0]["review_revision"],
            "decision": "confirm", "reviewed_verdict": "met", "reason": "Evidence matches.",
            "follow_up": "none", "reviewer": "A", "saved_at": "2026-12-28T00:00:00Z",
        }, {
            "case_id": "transaction-has-source-ip", "case_revision": changed["cases"][0]["review_revision"],
            "decision": "overturn", "reviewed_verdict": "unmet", "reason": "Predicate is reversed.",
            "follow_up": "revise_rule", "reviewer": "B", "saved_at": "2026-12-28T00:01:00Z",
        }]
        _, _, agreement = self._request_json(f"{base}/{action}/condition-impact?tenant={tenant_id}&{condition}")
        self.assertEqual(agreement["review_agreement"]["counts"], {
            "reviewed_cases": 1, "reviewers": 2,
            "verdict_disagreements": 1, "follow_up_disagreements": 1,
        })
        self.assertTrue(agreement["review_agreement"]["cases"][0]["verdict_disagreement"])

    def test_replay_case_reviews_are_server_persisted_and_tenant_scoped(self):
        tenant_id = "fraud-ecommerce-v1"
        self.review_repository.tenant_registry.tenant = FakeTenant(
            tenant_id=tenant_id, namespace="fraud_ecommerce_v1",
            display_name="Ecommerce Payment Fraud", graph_database="fraud_ecommerce_kg",
        )
        path = "/api/domain-packs/fraud-ecommerce/replay-reviews"
        query = urlencode({
            "candidate_kind": "condition", "candidate_key": "FlagTransactionWithoutSourceIp",
            "candidate_hash": "a" * 64,
        })
        _, _, initial = self._request_json(f"{path}?tenant={tenant_id}&{query}")
        self.assertEqual(initial["reviews"], [])
        body = {
            "candidate_kind": "condition", "candidate_key": "FlagTransactionWithoutSourceIp",
            "candidate_hash": "a" * 64, "case_id": "transaction-has-source-ip",
            "case_revision": "revision-1", "candidate_verdict": "unmet", "reviewer": "Reviewer A",
            "review": {"decision": "confirm", "reviewed_verdict": "unmet", "reason": "Evidence matches.",
                       "follow_up": "none"},
        }
        _, _, saved = self._request_json(f"{path}?tenant={tenant_id}", method="POST", body=body)
        self.assertEqual(saved["review"]["decision"], "confirm")
        self.assertEqual(self.review_repository.last_replay_review["tenant_id"], tenant_id)
        other_tenant = self._request_error(f"{path}?tenant=tenant-a&{query}")
        self.assertEqual(other_tenant[0], HTTPStatus.BAD_REQUEST)

    def test_ontology_catalog_maps_ui_query_aliases_to_repository_filters(self):
        query = urlencode({"tenant": "tenant-a", "kind": "object", "q": "Customer"})

        status, _headers, payload = self._request_json(f"/api/ontology/catalog?{query}")

        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["artifacts"][0]["canonical_key"], "object:customer")
        self.assertEqual(self.review_repository.last_filters, {"artifact_type": "object", "search": "Customer"})

    def test_artifact_detail_wraps_definition_and_review_contract(self):
        status, _headers, payload = self._request_json("/api/artifacts/object%3Acustomer?tenant=tenant-a")

        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["canonical_key"], "object:customer")
        self.assertEqual(payload["payload"]["object_name"], "Customer")
        self.assertEqual(payload["canonical"]["tenant_id"], "tenant-a")

    def test_reasoning_tasks_route_preserves_status_filter(self):
        status, _headers, payload = self._request_json("/api/reasoning/tasks?tenant=tenant-a&status=active")

        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["tasks"][0]["status"], "active")
        self.assertEqual(self.reasoning_repository.last_status_filter, "active")

    def test_reasoning_question_post_returns_created_task_and_validates_body(self):
        status, _headers, payload = self._request_json(
            "/api/reasoning/questions?tenant=tenant-a",
            method="POST",
            body={"question": "What graph evidence supports this claim?"},
        )

        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(payload["task"]["canonical_key"], "question:test")
        self.assertEqual(self.reasoning_repository.last_question_body["question"], "What graph evidence supports this claim?")

        error_status, error_payload = self._request_error(
            "/api/reasoning/questions?tenant=tenant-a",
            method="POST",
            body={},
        )
        self.assertEqual(error_status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(error_payload["error"], "question is required")

    def test_graph_context_degrades_without_approved_projection_instead_of_falling_back_to_demo(self):
        status, _headers, payload = self._request_json("/api/graph/context?tenant=tenant-a&view=all")

        self.assertEqual(status, HTTPStatus.OK)
        self.assertFalse(payload["approved"])
        self.assertEqual(payload["nodes"], [])
        self.assertEqual(payload["edges"], [])
        self.assertEqual(payload["scope"]["projection_source"], "none")
        self.assertIn("No reviewed SchemaGraphModelingAgent projection", payload["scope"]["reason"])

    def test_unknown_tenant_and_unknown_api_post_return_json_errors(self):
        status, payload = self._request_error("/api/tenants?tenant=missing")

        self.assertEqual(status, HTTPStatus.BAD_REQUEST)
        self.assertEqual(payload["error"], "'missing'")

        status, payload = self._request_error("/api/unknown?tenant=tenant-a", method="POST", body={})
        self.assertEqual(status, HTTPStatus.NOT_FOUND)
        self.assertEqual(payload["error"], "Unknown API endpoint")

    def test_options_returns_cors_preflight_contract(self):
        request = Request(
            f"{self.base_url}/api/tenants",
            method="OPTIONS",
            headers={"Origin": "http://example.test"},
        )

        with self.opener.open(request, timeout=5) as response:
            self.assertEqual(response.status, HTTPStatus.NO_CONTENT)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], "http://example.test")
            self.assertIn("GET", response.headers["Access-Control-Allow-Methods"])
            self.assertIn("POST", response.headers["Access-Control-Allow-Methods"])


if __name__ == "__main__":
    unittest.main()


class ReplayCaseReviewRepositoryTest(unittest.TestCase):
    def test_save_and_list_latest_review_per_reviewer(self):
        class Registry:
            def __init__(self, tenant):
                self.tenant = tenant

            def tenant(self, tenant_id=None):
                return self.tenant

        with tempfile.TemporaryDirectory() as directory:
            tenant = FakeTenant(metadata_db_url="sqlite:///" + str(Path(directory) / "metadata.db"))
            repository = ReviewRepository(Registry(tenant), ensure_schema=True)
            repository._register_tenant_on_engine_create = False
            payload = {
                "pack_id": "fraud-ecommerce",
                "candidate_kind": "schema", "candidate_key": "FROM_IP_RANGE",
                "candidate_hash": "b" * 64, "case_id": "case-1", "case_revision": "revision-1",
                "candidate_verdict": "unmet", "reviewer": "A",
                "review": {"decision": "confirm", "reviewed_verdict": "unmet", "reason": "Matches.", "follow_up": "none"},
            }
            saved = repository.save_replay_case_review(tenant, payload)
            self.assertEqual(saved["review"]["decision"], "confirm")
            updated = repository.save_replay_case_review(tenant, {**payload, "review": {
                "decision": "overturn", "reviewed_verdict": "met", "reason": "Wrong mapping.",
                "follow_up": "revise_rule",
            }})
            self.assertEqual(updated["review"]["decision"], "overturn")
            listed = repository.list_replay_case_reviews(
                tenant, "fraud-ecommerce", "schema", "FROM_IP_RANGE", "b" * 64
            )
            self.assertEqual(len(listed["reviews"]), 1)
            self.assertEqual(listed["reviews"][0]["decision"], "overturn")
