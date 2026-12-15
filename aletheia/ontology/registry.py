"""Typed ontology registry for graph-native tenants (HotpotQA/WebQSP-style,
stored in Nebula) -- reuses the exact same governance envelope
(`OntologyArtifact`, draft -> review -> approved) that
`SchemaGraphModelingAgent` uses for SQL-schema-derived node/edge types, with
`source_agent="GraphNativeTypeRegistrar"` to distinguish graph-native-origin
types from SQL-origin ones sharing the same Postgres tables.

Deliberately does not import `schema_graph_modeling_agent.GraphNodeTypeDraft`/
`GraphEdgeTypeDraft` directly -- those Pydantic models require SQL-only
fields (`mapped_tables`, `source_table`/`target_table`) that have no
equivalent here, and mutating their shape would risk the dormant SQL
pipeline's own tests/traceability validation. This module defines its own
plain-dict payload shape instead, conceptually compatible (same field names
where they overlap: name/description/confidence/evidence/subclass_of/
disjoint_with for nodes; domain/range/cardinality for edges) but stored via
`OntologyArtifact.payload_json` as an arbitrary dict, not a serialized
Pydantic instance.
"""

from __future__ import annotations

from typing import Any

from aletheia.ontology.store import OntologyArtifact, canonical_key_for, upsert_artifact

SOURCE_AGENT = "GraphNativeTypeRegistrar"
NODE_ARTIFACT_TYPE = "object"
EDGE_ARTIFACT_TYPE = "link"
ACTION_ARTIFACT_TYPE = "action"

VALID_DATA_TYPES = {"string", "int64", "double", "bool", "timestamp"}


def _normalize_properties(properties: list[dict[str, str]] | None) -> list[dict[str, str]]:
    normalized = []
    for prop in properties or []:
        name = str(prop.get("name") or "").strip()
        data_type = str(prop.get("data_type") or "string").strip().lower()
        if not name:
            continue
        if data_type not in VALID_DATA_TYPES:
            data_type = "string"
        normalized.append({"name": name, "data_type": data_type})
    return normalized


def _normalize_guardrails(guardrails: dict[str, Any] | list[str] | None) -> dict[str, Any]:
    """Normalize ``guardrails`` into the structured shape
    ``{is_destructive, is_reversible, requires_human_approval, notes}``,
    modeled on MCP tool annotations / Palantir Foundry action-type
    validation flags -- booleans a reasoning/execution layer can branch on,
    plus free-text ``notes`` for the human-readable caveats the old
    ``list[str]`` shape carried. Accepts the legacy ``list[str]`` shape
    (every existing caller, and the LLM pipeline pre-migration) and folds
    it into ``notes`` with conservative defaults (not destructive, is
    reversible, no forced approval) since free text can't be reliably
    parsed into flags -- callers that know better should pass the dict
    shape directly."""
    if guardrails is None:
        return {"is_destructive": False, "is_reversible": True, "requires_human_approval": False, "notes": []}
    if isinstance(guardrails, dict):
        return {
            "is_destructive": bool(guardrails.get("is_destructive", False)),
            "is_reversible": bool(guardrails.get("is_reversible", True)),
            "requires_human_approval": bool(guardrails.get("requires_human_approval", False)),
            "notes": [str(note) for note in (guardrails.get("notes") or []) if str(note).strip()],
        }
    notes = [str(note) for note in (guardrails or []) if str(note).strip()]
    return {"is_destructive": False, "is_reversible": True, "requires_human_approval": False, "notes": notes}


def normalize_trigger_condition(value: object) -> dict[str, str | None] | None:
    """Read an optional edge-presence hint attached to a free-text action trigger."""
    if not isinstance(value, dict):
        return None
    edge_type = value.get("edge_type")
    direction = value.get("direction")
    target_type = value.get("target_type")
    if not isinstance(edge_type, str) or not edge_type.strip():
        return None
    if not isinstance(direction, str) or direction.strip().lower() not in {"has", "lacks"}:
        return None
    if target_type is not None and not isinstance(target_type, str):
        return None
    return {
        "edge_type": edge_type.strip(),
        "direction": direction.strip().lower(),
        "target_type": (target_type or "").strip() or None,
    }


def propose_node_type(
    session,
    *,
    tenant_id: str,
    name: str,
    description: str = "",
    properties: list[dict[str, str]] | None = None,
    confidence: float = 0.8,
    evidence: list[str] | None = None,
    subclass_of: list[str] | None = None,
    disjoint_with: list[str] | None = None,
    reasoning_focus: list[dict[str, Any]] | None = None,
    status: str = "draft",
) -> OntologyArtifact:
    """Register (or update) a node type for this tenant. Returns the
    OntologyArtifact row -- caller is responsible for session.commit().

    ``reasoning_focus`` is an optional, tenant-curated list of
    ``{"name", "description", "signals"}`` dicts naming the business
    dimensions that matter when reasoning about instances of this type
    (e.g. an Issue's urgency/response-time, a PullRequest's review-latency/
    blast-radius). ``signals`` are just human-readable hints (property or
    relation names, as they already appear in entity_facts/relation_summary)
    for prompt-writing convenience -- not a formula language, and nothing
    here parses or validates them. This is descriptive metadata only, read
    generically downstream (see reasoning_entity_config, traversal.py's
    _reasoning_focus_dimensions, and LLMPlanner.synthesize_relation_insight)
    -- no business vocabulary is ever hardcoded in that shared code, same
    as edge-type descriptions (propose_edge_type)."""
    payload = {
        "name": name,
        "properties": _normalize_properties(properties),
        "subclass_of": list(subclass_of or []),
        "disjoint_with": list(disjoint_with or []),
        "reasoning_focus": list(reasoning_focus or []),
    }
    return upsert_artifact(
        session,
        artifact_type=NODE_ARTIFACT_TYPE,
        natural_key=name,
        name=name,
        description=description,
        payload=payload,
        source_refs=evidence or [],
        source_agent=SOURCE_AGENT,
        project_id=tenant_id,
        confidence=confidence,
        status=status,
    )


def propose_edge_type(
    session,
    *,
    tenant_id: str,
    name: str,
    domain: list[str],
    range: list[str],
    description: str = "",
    properties: list[dict[str, str]] | None = None,
    cardinality: str | None = None,
    confidence: float = 0.8,
    evidence: list[str] | None = None,
    status: str = "draft",
) -> OntologyArtifact:
    """Register (or update) an edge (relation) type for this tenant. Returns
    the OntologyArtifact row -- caller is responsible for session.commit()."""
    payload = {
        "name": name,
        "domain": list(domain or []),
        "range": list(range or []),
        "cardinality": cardinality,
        "properties": _normalize_properties(properties),
    }
    return upsert_artifact(
        session,
        artifact_type=EDGE_ARTIFACT_TYPE,
        natural_key=name,
        name=name,
        description=description,
        payload=payload,
        source_refs=evidence or [],
        source_agent=SOURCE_AGENT,
        project_id=tenant_id,
        confidence=confidence,
        status=status,
    )


def propose_action(
    session,
    *,
    tenant_id: str,
    name: str,
    applies_to: list[str],
    trigger_event: str,
    trigger_condition: dict[str, Any] | None = None,
    preconditions: list[str] | None = None,
    input_parameters: list[str] | None = None,
    expected_effects: list[str] | None = None,
    guardrails: dict[str, Any] | list[str] | None = None,
    description: str = "",
    confidence: float = 0.8,
    evidence: list[str] | None = None,
    status: str = "draft",
) -> OntologyArtifact:
    """Register (or update) an operational action for this tenant's graph-
    native ontology. Returns the OntologyArtifact row -- caller is
    responsible for session.commit().

    Field vocabulary deliberately matches the "action" ontology_part shape
    already produced by aletheia/enrichment/iterative_enrichment.py's LLM
    text-mining pipeline (trigger_event/applies_to/preconditions/
    input_parameters/expected_effects/guardrails) -- that's the shape
    web/app/screens.jsx's DiscoveredOntologyReview.operationalRows already
    knows how to render, so a graph-native-origin action (this function) and
    a text-mined one look the same in the UI. Distinct from
    aletheia/modeling/action_synthesizer.py's BusinessAction (SQL routine/
    trigger-derived, action_type/source_name/is_safe/inputs_json/
    outputs_json) -- that shape only makes sense for a SQL-schema tenant,
    not a graph-native one.

    ``trigger_event`` is the state change that makes the action *relevant*
    (e.g. "a PullRequest was merged"); ``preconditions`` are additional
    conditions that must hold for the action to actually be *valid* to take
    at that moment (e.g. "no CLOSES edge exists yet") -- kept as a separate
    field rather than folded into trigger_event's free text so a future
    executor/reasoning layer can check them independently, mirroring how
    PDDL-style action models and Palantir Foundry action-type Rules treat
    "when to consider this action" and "is it still safe to run" as
    distinct checks. ``guardrails`` is normalized via ``_normalize_guardrails``
    into ``{is_destructive, is_reversible, requires_human_approval, notes}``
    -- structured risk flags analogous to MCP tool annotations
    (destructiveHint/idempotentHint) and Foundry's action validation
    functions, rather than free text a caller would have to re-parse to
    decide whether human approval is required. ``trigger_condition`` is an
    optional structured core of ``trigger_event`` -- see
    ``normalize_trigger_condition`` -- filled only when the trigger
    reduces to a single edge-presence/absence check; left ``None``
    otherwise, with ``trigger_event``'s free text remaining the source of
    truth regardless."""
    payload = {
        "name": name,
        "applies_to": list(applies_to or []),
        "trigger_event": trigger_event,
        "trigger_condition": normalize_trigger_condition(trigger_condition),
        "preconditions": list(preconditions or []),
        "input_parameters": list(input_parameters or []),
        "expected_effects": list(expected_effects or []),
        "guardrails": _normalize_guardrails(guardrails),
    }
    return upsert_artifact(
        session,
        artifact_type=ACTION_ARTIFACT_TYPE,
        natural_key=name,
        name=name,
        description=description,
        payload=payload,
        source_refs=evidence or [],
        source_agent=SOURCE_AGENT,
        project_id=tenant_id,
        confidence=confidence,
        status=status,
    )


def _query_types(session, *, tenant_id: str, artifact_type: str, status: str | None) -> list[dict[str, Any]]:
    import json

    query = session.query(OntologyArtifact).filter_by(
        project_id=tenant_id,
        artifact_type=artifact_type,
        source_agent=SOURCE_AGENT,
    )
    if status is not None:
        query = query.filter_by(status=status)
    results = []
    for artifact in query.all():
        payload = json.loads(artifact.payload_json or "{}")
        payload["_canonical_key"] = artifact.canonical_key
        payload["_confidence"] = artifact.confidence
        payload["_status"] = artifact.status
        # artifact.description lives on the row itself, not inside
        # payload_json -- without this, every caller (reasoning_link_config,
        # schema_sync, ...) silently gets "" regardless of what was passed
        # to propose_edge_type/propose_node_type's description= argument.
        payload.setdefault("description", artifact.description or "")
        results.append(payload)
    return results


def get_approved_node_types(session, tenant_id: str) -> list[dict[str, Any]]:
    return _query_types(session, tenant_id=tenant_id, artifact_type=NODE_ARTIFACT_TYPE, status="approved")


def get_approved_edge_types(session, tenant_id: str) -> list[dict[str, Any]]:
    return _query_types(session, tenant_id=tenant_id, artifact_type=EDGE_ARTIFACT_TYPE, status="approved")


def get_all_node_types(session, tenant_id: str) -> list[dict[str, Any]]:
    """Every node type regardless of review status -- used by
    ``graph_schema_sync.sync_tenant_schema(..., include_draft=True)`` so a
    "review_required" tenant can still write data typed with a not-yet-
    approved TAG (governance gates whether ``reasoning_engine.py`` can SEE
    the data at query time, not whether it can be written)."""
    return _query_types(session, tenant_id=tenant_id, artifact_type=NODE_ARTIFACT_TYPE, status=None)


def get_all_edge_types(session, tenant_id: str) -> list[dict[str, Any]]:
    """Edge-type counterpart of ``get_all_node_types``."""
    return _query_types(session, tenant_id=tenant_id, artifact_type=EDGE_ARTIFACT_TYPE, status=None)


def get_approved_actions(session, tenant_id: str) -> list[dict[str, Any]]:
    return _query_types(session, tenant_id=tenant_id, artifact_type=ACTION_ARTIFACT_TYPE, status="approved")


def get_all_actions(session, tenant_id: str) -> list[dict[str, Any]]:
    """Action counterpart of ``get_all_node_types``."""
    return _query_types(session, tenant_id=tenant_id, artifact_type=ACTION_ARTIFACT_TYPE, status=None)


def get_node_type(session, tenant_id: str, name: str) -> dict[str, Any] | None:
    import json

    canonical_key = canonical_key_for(NODE_ARTIFACT_TYPE, name)
    artifact = session.query(OntologyArtifact).filter_by(project_id=tenant_id, canonical_key=canonical_key).first()
    if artifact is None:
        return None
    payload = json.loads(artifact.payload_json or "{}")
    payload["_canonical_key"] = artifact.canonical_key
    payload["_status"] = artifact.status
    return payload


def get_edge_type(session, tenant_id: str, name: str) -> dict[str, Any] | None:
    import json

    canonical_key = canonical_key_for(EDGE_ARTIFACT_TYPE, name)
    artifact = session.query(OntologyArtifact).filter_by(project_id=tenant_id, canonical_key=canonical_key).first()
    if artifact is None:
        return None
    payload = json.loads(artifact.payload_json or "{}")
    payload["_canonical_key"] = artifact.canonical_key
    payload["_status"] = artifact.status
    return payload


def get_action(session, tenant_id: str, name: str) -> dict[str, Any] | None:
    import json

    canonical_key = canonical_key_for(ACTION_ARTIFACT_TYPE, name)
    artifact = session.query(OntologyArtifact).filter_by(project_id=tenant_id, canonical_key=canonical_key).first()
    if artifact is None:
        return None
    payload = json.loads(artifact.payload_json or "{}")
    payload["_canonical_key"] = artifact.canonical_key
    payload["_status"] = artifact.status
    return payload
