const assert = require("node:assert/strict");
const test = require("node:test");
const { compareSchemaImpactReviews, compareTableImpactReviews } = require("../web/app/replay-review-data.js");

const tenant = "kubeblocks-github-v1";
const followUps = { unassigned: "", collect_evidence: "", revise_rule: "", none: "" };
const rows = [
  { id: "pr-case", review_revision: "r1", before: { trigger_status: "unmet" }, after: { trigger_status: "unmet" } },
  { id: "blocked-case", review_revision: "r2", before: { trigger_status: "unmet" }, after: null, error: "blocked" },
];
const report = { relation: "CLOSES", baseline_schema: { name: "CLOSES" },
  candidate_schema: { name: "RESOLVES" }, cases: rows };

function exported(source, reviews) {
  return { source, data: { schema_version: 1, tenant, relation: report.relation,
    baseline_schema: report.baseline_schema, candidate_schema: report.candidate_schema,
    cases: rows.map((row, index) => ({ ...row, feedback: reviews[index] })) } };
}
const confirmed = { reviewed_verdict: "unmet", decision: "confirm", reason: "Evidence matches.",
  follow_up: "none", saved_at: "2026-12-28T10:00:00Z" };
const unknownConfirmed = { reviewed_verdict: "unknown", decision: "confirm", reason: "No evaluator.",
  follow_up: "collect_evidence", saved_at: "2026-12-28T10:01:00Z" };

test("schema impact exports review ordinary and blocked cases", () => {
  const result = compareSchemaImpactReviews([exported("first", [confirmed, unknownConfirmed])], tenant, report, followUps);
  assert.deepEqual(result.issues, []);
  assert.equal(result.kind, "schema_impact_review_comparison");
  assert.equal(result.cases.length, 2);
  assert.equal(result.cases[0].reviews[0].decision, "confirm");
  assert.equal(result.cases[1].reviews[0].follow_up, "collect_evidence");
});

test("schema comparison rejects another signature and inconsistent decisions", () => {
  const other = exported("other", [confirmed, unknownConfirmed]);
  other.data.relation = "ASSIGNED_TO";
  const overturned = exported("overturned", [confirmed, { ...unknownConfirmed,
    follow_up: "unknown" }]);
  const result = compareSchemaImpactReviews([other, overturned], tenant, report, followUps);
  assert.deepEqual(result.issues.map(issue => issue.code), ["other_comparison", "invalid_review"]);
  assert.deepEqual(result.cases.map(row => row.id), ["pr-case"]);
});

test("table impact exports match schema and condition candidates separately", () => {
  const schemaReport = { pack_id: "fraud-ecommerce", relation: "FROM_IP_RANGE",
    baseline_schema: { name: "FROM_IP_RANGE" }, candidate_schema: { name: "MAPS_TO_IP" },
    cases: [{ ...rows[0], review_revision: "table-r1" }] };
  const conditionReport = { pack_id: "fraud-ecommerce", action: "FlagTransactionWithoutSourceIp",
    baseline_condition: { direction: "lacks" }, candidate_condition: { direction: "has" },
    cases: [{ ...rows[0], review_revision: "table-r2" }] };
  const schemaExport = { schema_version: 1, tenant, pack_id: schemaReport.pack_id,
    relation: schemaReport.relation, baseline_schema: schemaReport.baseline_schema,
    candidate_schema: schemaReport.candidate_schema,
    cases: [{ ...schemaReport.cases[0], feedback: confirmed }] };
  const conditionExport = { schema_version: 1, tenant, pack_id: conditionReport.pack_id,
    action: conditionReport.action, baseline_condition: conditionReport.baseline_condition,
    candidate_condition: conditionReport.candidate_condition,
    cases: [{ ...conditionReport.cases[0], feedback: confirmed }] };
  const schema = compareTableImpactReviews([{ source: "schema", data: schemaExport }], tenant, schemaReport, followUps);
  const condition = compareTableImpactReviews([{ source: "condition", data: conditionExport }], tenant, conditionReport, followUps);
  assert.equal(schema.kind, "table_schema_impact_review_comparison");
  assert.equal(condition.kind, "table_condition_impact_review_comparison");
  assert.deepEqual(schema.issues, []);
  assert.deepEqual(condition.issues, []);
  const mismatched = { ...schemaExport, pack_id: "other-pack" };
  assert.equal(compareTableImpactReviews([{ source: "mismatch", data: mismatched }], tenant, schemaReport,
    followUps).issues[0].code, "other_comparison");
});
