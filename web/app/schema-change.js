/* Schema impact candidates are URL state so reviewers can share the exact comparison. */
const schemaEndpointDefaults = {
  ASSIGNED_TO: { domain: ["Issue"], range: ["User"] },
  CLOSES: { domain: ["PullRequest"], range: ["Issue"] },
  REVIEW_REQUESTED: { domain: ["PullRequest"], range: ["User"] },
};
const schemaCandidateDefaults = {
  ASSIGNED_TO: "OWNER_ASSIGNED",
  CLOSES: "RESOLVES",
  REVIEW_REQUESTED: "REVIEW_REQUIRED",
};

function normalizedSchemaChange(value, relation) {
  const source = value || {};
  const currentRelation = typeof source.relation === "string" && source.relation.trim()
    ? source.relation.trim().toUpperCase() : relation || "CLOSES";
  const candidate = source.candidate || {};
  const name = typeof candidate.name === "string" ? candidate.name.trim().toUpperCase()
    : schemaCandidateDefaults[currentRelation] || "CANDIDATE_RELATION";
  const parseTypes = endpoint => {
    const values = Array.isArray(candidate[endpoint]) ? candidate[endpoint]
      : String(candidate[endpoint] || "").split(",");
    return values.map(item => typeof item === "string" ? item.trim() : "").filter(Boolean);
  };
  const defaults = schemaEndpointDefaults[currentRelation];
  if (!defaults) return null;
  const domain = parseTypes("domain").length ? parseTypes("domain") : [...defaults.domain];
  const range = parseTypes("range").length ? parseTypes("range") : [...defaults.range];
  if (!currentRelation || !name || !domain.length || !range.length) return null;
  return { relation: currentRelation, candidate: { name, domain, range } };
}

function readSchemaChange(params, relation) {
  const keys = ["schema_relation", "schema_candidate", "schema_domain", "schema_range"];
  const fallback = normalizedSchemaChange({}, relation);
  if (!params.has("schema_run") && !keys.some(key => params.has(key))) {
    return { change: fallback, submitted: false };
  }
  const shared = params.has("schema_run") && keys.every(key => params.get(key)) &&
    normalizedSchemaChange({
      relation: params.get("schema_relation"),
      candidate: {
        name: params.get("schema_candidate"),
        domain: params.get("schema_domain"),
        range: params.get("schema_range"),
      },
    }, relation);
  return shared ? { change: shared, submitted: true } : { change: fallback, submitted: false };
}

function writeSchemaChange(params, change) {
  const normalized = normalizedSchemaChange(change);
  if (!normalized) throw new TypeError("A schema change requires a relation, candidate name and endpoints.");
  params.set("schema_relation", normalized.relation);
  params.set("schema_candidate", normalized.candidate.name);
  params.set("schema_domain", normalized.candidate.domain.join(","));
  params.set("schema_range", normalized.candidate.range.join(","));
  params.set("schema_run", "1");
  return params;
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { normalizedSchemaChange, readSchemaChange, writeSchemaChange };
}
