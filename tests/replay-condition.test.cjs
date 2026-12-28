const assert = require("node:assert/strict");
const test = require("node:test");
const { readReplayCondition, writeReplayCondition } = require("../web/app/replay-condition.js");

const spec = ["PullRequest", "CLOSES", "Issue"];
const stored = { edge_type: "CLOSES", direction: "lacks", target_type: "Issue" };

test("shared parameters open an explicit replay; otherwise the stored template initializes the form", () => {
  const params = writeReplayCondition(new URLSearchParams({ artifact: "action:demo" }), stored, spec);
  assert.deepEqual(readReplayCondition(params, spec, stored), {
    condition: { subject_type: "PullRequest", edge_orientation: "outgoing", ...stored }, submitted: true,
  });
  assert.deepEqual(readReplayCondition(new URLSearchParams(), spec, stored), {
    condition: { subject_type: "PullRequest", edge_orientation: "outgoing", ...stored }, submitted: false,
  });
});

test("malformed parameters fall back instead of submitting an invalid candidate", () => {
  for (const params of [
    new URLSearchParams("replay_direction=maybe"),
    new URLSearchParams("replay_edge_type=CLOSES&replay_direction=has"),
    new URLSearchParams("replay_edge_type=  &replay_direction=has&replay_target_type=Issue"),
  ]) {
    assert.equal(readReplayCondition(params, spec, stored).submitted, false);
  }
});

test("writing preserves review context and normalizes condition values", () => {
  const params = new URLSearchParams({ screen: "ontology", artifact: "action:demo" });
  writeReplayCondition(params, { edge_type: " CLOSES ", direction: "has", target_type: " Issue " }, spec);
  assert.deepEqual([...params.entries()], [
    ["screen", "ontology"], ["artifact", "action:demo"],
    ["replay_subject_type", "PullRequest"], ["replay_edge_orientation", "outgoing"],
    ["replay_direction", "has"], ["replay_edge_type", "CLOSES"], ["replay_target_type", "Issue"],
  ]);
  assert.equal(readReplayCondition(params, spec, stored).submitted, true);
});
