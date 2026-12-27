const assert = require("node:assert/strict");
const test = require("node:test");
const { compareReplayReviews } = require("../web/app/replay-review-data.js");

const tenant = "kubeblocks-github-v1";
const followUps = { unassigned: "", collect_evidence: "", revise_rule: "", none: "" };
const row = { id: "pr-case", review_revision: "r1", after: { trigger_status: "met", evidence: ["Fixes #10816"] } };
const report = { action: "review", baseline_condition: { direction: "lacks" }, candidate_condition: { direction: "has" }, cases: [row] };
const feedback = { reviewed_verdict: "met", decision: "confirm", reason: "Checked the PR body.", saved_at: "2026-12-27T12:00:00Z" };
function exported(source, review) {
  return { source, data: { ...report, tenant, schema_version: 1, cases: [{ ...row, feedback: review }] } };
}
function compare(...files) {
  return compareReplayReviews(files, tenant, report, followUps);
}

test("overlapping exports keep sources and older unclassified opinions", () => {
  const a = exported("full", feedback);
  const b = exported("subset", feedback);
  const c = exported("triage", { ...feedback, follow_up: "revise_rule" });
  const result = compare(a, b, c);
  assert.deepEqual(result.issues, []);
  const [item] = result.cases;
  assert.equal(item.reviews.length, 2);
  assert.deepEqual(item.reviews[0].sources, ["full", "subset"]);
  assert.equal(item.reviews[0].follow_up, "unassigned");
  assert.equal(item.verdict_disagreement, false);
  assert.equal(item.follow_up_disagreement, false);
});

test("verdict and next-step disagreements are independent", () => {
  const a = exported("first", { ...feedback, follow_up: "collect_evidence" });
  const b = exported("second", { ...feedback, follow_up: "revise_rule" });
  const c = exported("third", { ...feedback, decision: "overturn", reviewed_verdict: "unknown", follow_up: "collect_evidence" });
  assert.equal(compare(a, b).cases[0].verdict_disagreement, false);
  assert.equal(compare(a, b).cases[0].follow_up_disagreement, true);
  assert.equal(compare(a, c).cases[0].verdict_disagreement, true);
  assert.equal(compare(a, c).cases[0].follow_up_disagreement, false);
});

test("invalid, unrelated and stale entries cannot contribute to counts", () => {
  const other = exported("another tenant", feedback);
  other.data.tenant = "other";
  const rows = exported("mixed rows", feedback);
  rows.data.cases.push({ ...row, review_revision: "r0", feedback }, { ...row, after: {}, feedback },
    { ...row, feedback: { ...feedback, reviewed_verdict: "unknown" } });
  const result = compare({ source: "broken", data: null }, other, rows);
  assert.deepEqual(result.issues.map(issue => issue.code), ["invalid_file", "other_comparison", "other_revision", "different_case", "invalid_review"]);
  assert.deepEqual(result.cases[0].after, row.after);
  assert.equal(result.cases[0].reviews.length, 1);
});
