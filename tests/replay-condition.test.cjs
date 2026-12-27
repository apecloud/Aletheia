const assert = require("node:assert/strict");
const test = require("node:test");
const { clearReplayCondition, readReplayCondition, writeReplayCondition } = require("../web/app/replay-condition.js");

const spec = ["PullRequest", "CLOSES", "Issue"];
const stored = { edge_type: "CLOSES", direction: "lacks", target_type: "Issue" };

test("shared parameters open an explicit replay; otherwise the stored template initializes the form", () => {
  const params = writeReplayCondition(new URLSearchParams({ artifact: "action:demo" }), stored);
  assert.deepEqual(readReplayCondition(params, spec, stored), { condition: stored, submitted: true });
  assert.deepEqual(readReplayCondition(new URLSearchParams(), spec, stored), { condition: stored, submitted: false });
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

test("writing preserves review context and clearing removes only replay keys", () => {
  const params = new URLSearchParams({ screen: "ontology", artifact: "action:demo" });
  writeReplayCondition(params, { edge_type: " CLOSES ", direction: "has", target_type: " Issue " });
  assert.deepEqual([...params.entries()], [
    ["screen", "ontology"], ["artifact", "action:demo"],
    ["replay_direction", "has"], ["replay_edge_type", "CLOSES"], ["replay_target_type", "Issue"],
  ]);
  clearReplayCondition(params);
  assert.deepEqual([...params.entries()], [["screen", "ontology"], ["artifact", "action:demo"]]);
});
