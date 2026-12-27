/* Compare review exports against the active, read-only replay. */
function sameReplayValue(expected, actual) {
  if (expected === actual) return true;
  if (!expected || !actual || typeof expected !== "object" || typeof actual !== "object") return false;
  if (Array.isArray(expected) !== Array.isArray(actual)) return false;
  const keys = Object.keys(expected);
  return keys.length === Object.keys(actual).length &&
    keys.every(key => Object.hasOwn(actual, key) && sameReplayValue(expected[key], actual[key]));
}

function compareReplayReviews(documents, tenant, report, followUps) {
  const cases = new Map(report.cases.filter(row => row.review_revision && row.after).map(row => [row.id, row]));
  const grouped = new Map();
  const issues = [];
  for (const { source, data } of documents) {
    if (data?.schema_version !== 1 || data.kind === "replay_review_comparison" || !Array.isArray(data.cases) || !data.cases.length) {
      issues.push({ source, code: "invalid_file" });
      continue;
    }
    if (data.tenant !== tenant || data.action !== report.action ||
        !sameReplayValue(report.candidate_condition, data.candidate_condition) ||
        !sameReplayValue(report.baseline_condition, data.baseline_condition)) {
      issues.push({ source, code: "other_comparison" });
      continue;
    }
    for (const entry of data.cases) {
      const row = cases.get(entry?.id);
      if (!row || row.review_revision !== entry.review_revision) {
        issues.push({ source, case_id: typeof entry?.id === "string" ? entry.id : undefined, code: "other_revision" });
        continue;
      }
      const { feedback, ...exportedRow } = entry;
      if (!sameReplayValue(row, exportedRow)) {
        issues.push({ source, case_id: row.id, code: "different_case" });
        continue;
      }
      const verdict = feedback?.reviewed_verdict;
      const followUp = feedback && Object.hasOwn(feedback, "follow_up") ? feedback.follow_up : "unassigned";
      if (!["met", "unmet", "unknown"].includes(verdict) ||
          feedback.decision !== (verdict === row.after.trigger_status ? "confirm" : "overturn") ||
          typeof feedback.reason !== "string" || !feedback.reason.trim() ||
          typeof followUp !== "string" || !Object.hasOwn(followUps, followUp) ||
          typeof feedback.saved_at !== "string" || !Number.isFinite(Date.parse(feedback.saved_at))) {
        issues.push({ source, case_id: row.id, code: "invalid_review" });
        continue;
      }
      const review = { reviewed_verdict: verdict, decision: feedback.decision, follow_up: followUp,
        reason: feedback.reason.trim(), saved_at: feedback.saved_at };
      if (!grouped.has(row.id)) grouped.set(row.id, new Map());
      const reviews = grouped.get(row.id);
      const key = JSON.stringify(review);
      if (!reviews.has(key)) reviews.set(key, { ...review, sources: [] });
      const sources = reviews.get(key).sources;
      if (!sources.includes(source)) sources.push(source);
    }
  }
  const results = [];
  for (const row of cases.values()) {
    if (!grouped.has(row.id)) continue;
    const reviews = Array.from(grouped.get(row.id).values());
    results.push({ ...row, reviews,
      verdict_disagreement: new Set(reviews.map(r => r.reviewed_verdict)).size > 1,
      follow_up_disagreement: new Set(reviews.map(r => r.follow_up).filter(f => f !== "unassigned")).size > 1 });
  }
  return { kind: "replay_review_comparison", schema_version: 1, tenant, action: report.action,
    baseline_condition: report.baseline_condition, candidate_condition: report.candidate_condition, cases: results, issues };
}

if (typeof module !== "undefined" && module.exports) module.exports = { compareReplayReviews };
