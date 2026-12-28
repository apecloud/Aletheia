const assert = require("node:assert/strict");
const test = require("node:test");
const { normalizedSchemaChange, readSchemaChange, writeSchemaChange } = require("../web/app/schema-change.js");

test("schema defaults initialize a same-signature rename for each supported relation", () => {
  assert.deepEqual(normalizedSchemaChange({}, "CLOSES"), {
    relation: "CLOSES",
    candidate: { name: "RESOLVES", domain: ["PullRequest"], range: ["Issue"] },
  });
  assert.deepEqual(normalizedSchemaChange({}, "ASSIGNED_TO").candidate, {
    name: "OWNER_ASSIGNED", domain: ["Issue"], range: ["User"],
  });
});

test("shared parameters run the exact schema candidate", () => {
  const params = writeSchemaChange(new URLSearchParams({ screen: "ontology" }), {
    relation: " CLOSES ",
    candidate: { name: " resolves ", domain: [" PullRequest "], range: [" Issue "] },
  });
  assert.deepEqual([...params.entries()], [
    ["screen", "ontology"], ["schema_relation", "CLOSES"], ["schema_candidate", "RESOLVES"],
    ["schema_domain", "PullRequest"], ["schema_range", "Issue"], ["schema_run", "1"],
  ]);
  assert.deepEqual(readSchemaChange(params, "CLOSES"), {
    change: { relation: "CLOSES", candidate: { name: "RESOLVES", domain: ["PullRequest"], range: ["Issue"] } },
    submitted: true,
  });
});

test("malformed or incomplete parameters do not submit an impact replay", () => {
  for (const params of [
    new URLSearchParams("schema_relation=CLOSES"),
    new URLSearchParams("schema_relation=CLOSES&schema_candidate=RESOLVES&schema_domain=PullRequest"),
    new URLSearchParams("schema_relation=CLOSES&schema_candidate=RESOLVES&schema_domain=PullRequest&schema_range=Issue"),
  ]) {
    assert.equal(readSchemaChange(params, "CLOSES").submitted, false);
  }
  assert.equal(normalizedSchemaChange({ relation: "UNKNOWN" }, "CLOSES"), null);
});
