/* Candidate replay conditions are URL state so reviewers can share the exact comparison. */
function normalizedReplayCondition(value, spec) {
  const [subjectType, relation, targetType] = spec || [];
  const source = value || {};
  const subject = typeof source.subject_type === "string" ? source.subject_type.trim() : subjectType || "";
  const orientation = typeof source.edge_orientation === "string" ? source.edge_orientation.trim()
    : (subject === "Issue" && relation === "CLOSES" ? "incoming" : "outgoing");
  const edgeType = typeof source.edge_type === "string" ? source.edge_type.trim() : relation || "";
  const direction = typeof source.direction === "string" ? source.direction.trim() : "has";
  const target = typeof source.target_type === "string" ? source.target_type.trim() : targetType || "";
  if (!subject || !edgeType || !target || !["has", "lacks"].includes(direction) ||
      !["incoming", "outgoing"].includes(orientation)) return null;
  return { subject_type: subject, edge_orientation: orientation, edge_type: edgeType, direction, target_type: target };
}

function readReplayCondition(params, spec, storedCondition) {
  const fallback = normalizedReplayCondition(storedCondition, spec) ||
    normalizedReplayCondition({}, spec);
  if (!params.has("replay_direction") && !params.has("replay_edge_type") && !params.has("replay_target_type")) {
    return { condition: fallback, submitted: false };
  }
  const complete = params.get("replay_direction") && params.get("replay_edge_type") && params.get("replay_target_type");
  const shared = complete ? normalizedReplayCondition({
    subject_type: params.get("replay_subject_type"),
    edge_orientation: params.get("replay_edge_orientation"),
    edge_type: params.get("replay_edge_type"),
    direction: params.get("replay_direction"),
    target_type: params.get("replay_target_type"),
  }, spec) : null;
  return shared ? { condition: shared, submitted: true } : { condition: fallback, submitted: false };
}

function writeReplayCondition(params, condition, spec) {
  const normalized = normalizedReplayCondition(condition, spec);
  if (!normalized) throw new TypeError("A replay condition requires has/lacks, relation and target type.");
  params.set("replay_subject_type", normalized.subject_type);
  params.set("replay_edge_orientation", normalized.edge_orientation);
  params.set("replay_direction", normalized.direction);
  params.set("replay_edge_type", normalized.edge_type);
  params.set("replay_target_type", normalized.target_type);
  return params;
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { normalizedReplayCondition, readReplayCondition, writeReplayCondition };
}
