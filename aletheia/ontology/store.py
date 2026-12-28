import json
import hashlib
import os
from datetime import datetime
from typing import Any, Iterable

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import declarative_base, relationship


Base = declarative_base()
METADATA_SCHEMA_BASE_VERSION = "2026_07_07_000_base_metadata_schema"
METADATA_SCHEMA_TENANT_UNIQUENESS_VERSION = "2026_07_07_001_tenant_scoped_schema_candidates"


def _json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _content_hash(value: Any) -> str:
    return hashlib.sha256(_json_dump(value).encode("utf-8")).hexdigest()


def canonical_key_for(artifact_type: str, natural_key: str) -> str:
    return f"{artifact_type}:{natural_key}".lower().replace(" ", "_")


class ExtractedTable(Base):
    __tablename__ = "aletheia_extracted_tables"

    id = Column(Integer, primary_key=True, autoincrement=True)
    schema_name = Column(String(255))
    table_name = Column(String(255), nullable=False)
    table_comment = Column(String(1000))
    extracted_at = Column(DateTime, default=datetime.utcnow)

    columns = relationship("ExtractedColumn", back_populates="table", cascade="all, delete")


class ExtractedColumn(Base):
    __tablename__ = "aletheia_extracted_columns"

    id = Column(Integer, primary_key=True, autoincrement=True)
    table_id = Column(Integer, ForeignKey("aletheia_extracted_tables.id"), nullable=False)
    column_name = Column(String(255), nullable=False)
    data_type = Column(String(255), nullable=False)
    is_primary_key = Column(Boolean, default=False)
    is_nullable = Column(Boolean, default=True)
    column_comment = Column(String(1000))

    table = relationship("ExtractedTable", back_populates="columns")
    profile = relationship("ColumnProfile", back_populates="column", uselist=False)


class ColumnProfile(Base):
    __tablename__ = "aletheia_column_profiles"

    id = Column(Integer, primary_key=True, autoincrement=True)
    column_id = Column(Integer, ForeignKey("aletheia_extracted_columns.id"), nullable=False)
    semantic_type = Column(String(255))
    semantic_hypothesis = Column(Text)
    profiled_at = Column(DateTime, default=datetime.utcnow)

    column = relationship("ExtractedColumn", back_populates="profile")


class SchemaObjectCandidate(Base):
    __tablename__ = "aletheia_schema_object_candidates"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_aletheia_schema_object_candidates_project_name"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    name = Column(String(255), nullable=False)
    description = Column(Text)
    artifact_id = Column(Integer, ForeignKey("aletheia_ontology_artifacts.id"))
    graph_label = Column(String(255))
    extraction_sql = Column(Text)
    ngql_schema = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class SchemaObjectTableMapping(Base):
    __tablename__ = "aletheia_schema_object_mappings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    object_id = Column(Integer, ForeignKey("aletheia_schema_object_candidates.id"))
    table_id = Column(Integer, ForeignKey("aletheia_extracted_tables.id"))


class SchemaLinkCandidate(Base):
    __tablename__ = "aletheia_schema_link_candidates"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "source_object_id",
            "target_object_id",
            "link_type",
            name="uq_aletheia_schema_link_candidates_project_endpoints_type",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    source_object_id = Column(Integer, ForeignKey("aletheia_schema_object_candidates.id"), nullable=False)
    target_object_id = Column(Integer, ForeignKey("aletheia_schema_object_candidates.id"), nullable=False)
    link_type = Column(String(50))
    description = Column(Text)
    artifact_id = Column(Integer, ForeignKey("aletheia_ontology_artifacts.id"))
    graph_edge_name = Column(String(255))
    extraction_sql = Column(Text)
    ngql_schema = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


BusinessObject = SchemaObjectCandidate
ObjectTableMapping = SchemaObjectTableMapping
BusinessLink = SchemaLinkCandidate


class BusinessAction(Base):
    __tablename__ = "aletheia_business_actions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    name = Column(String(255), nullable=False)
    action_type = Column(String(50))
    source_name = Column(String(255), nullable=False)
    description = Column(Text)
    is_safe = Column(Boolean, default=False)
    inputs_json = Column(Text)
    outputs_json = Column(Text)
    artifact_id = Column(Integer, ForeignKey("aletheia_ontology_artifacts.id"))
    created_at = Column(DateTime, default=datetime.utcnow)


class OntologyArtifact(Base):
    __tablename__ = "aletheia_ontology_artifacts"
    __table_args__ = (
        UniqueConstraint("project_id", "canonical_key", name="uq_aletheia_artifacts_project_key"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    canonical_key = Column(String(255), nullable=False)
    artifact_type = Column(String(50), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text)
    payload_json = Column(Text, nullable=False, default="{}")
    confidence = Column(Float, nullable=False, default=1.0)
    source_refs_json = Column(Text, nullable=False, default="[]")
    status = Column(String(50), nullable=False, default="draft")
    version = Column(Integer, nullable=False, default=1)
    source_agent = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    evidence = relationship("ArtifactEvidence", back_populates="artifact", cascade="all, delete-orphan")


class ArtifactEvidence(Base):
    __tablename__ = "aletheia_artifact_evidence"

    id = Column(Integer, primary_key=True, autoincrement=True)
    artifact_id = Column(Integer, ForeignKey("aletheia_ontology_artifacts.id"), nullable=False)
    evidence_type = Column(String(50), nullable=False)
    source_ref = Column(String(500), nullable=False)
    content_hash = Column(String(128))
    summary = Column(Text)
    raw_payload_json = Column(Text, nullable=False, default="{}")
    confidence = Column(Float, nullable=False, default=1.0)
    created_at = Column(DateTime, default=datetime.utcnow)

    artifact = relationship("OntologyArtifact", back_populates="evidence")


class ArtifactReviewEvent(Base):
    __tablename__ = "aletheia_artifact_reviews"

    id = Column(Integer, primary_key=True, autoincrement=True)
    artifact_id = Column(Integer, ForeignKey("aletheia_ontology_artifacts.id"), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    canonical_key = Column(String(255), nullable=False)
    decision = Column(String(50), nullable=False)
    reviewer = Column(String(255), nullable=False)
    reason = Column(Text)
    before_status = Column(String(50))
    after_status = Column(String(50))
    before_version = Column(Integer)
    after_version = Column(Integer)
    before_payload_json = Column(Text)
    after_payload_json = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)


class ReplayCaseReview(Base):
    __tablename__ = "aletheia_replay_case_reviews"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "pack_id", "candidate_kind", "candidate_key",
            "candidate_hash", "case_id", "case_revision", "reviewer",
            name="uq_aletheia_replay_reviews_project_candidate_case_reviewer",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    pack_id = Column(String(255), nullable=False)
    candidate_kind = Column(String(50), nullable=False)
    candidate_key = Column(String(255), nullable=False)
    candidate_hash = Column(String(64), nullable=False)
    case_id = Column(String(255), nullable=False)
    case_revision = Column(String(128), nullable=False)
    decision = Column(String(50), nullable=False)
    reviewed_verdict = Column(String(50), nullable=False)
    reason = Column(Text, nullable=False)
    follow_up = Column(String(50), nullable=False, default="unassigned")
    reviewer = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class WebEnrichmentRun(Base):
    __tablename__ = "aletheia_web_enrichment_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    run_key = Column(String(255), nullable=False)
    source_agent = Column(String(255), nullable=False, default="WebEnrichmentAgent")
    search_provider = Column(String(100), nullable=False, default="offline")
    status = Column(String(50), nullable=False, default="running")
    target_artifacts_json = Column(Text, nullable=False, default="[]")
    safety_profile_json = Column(Text, nullable=False, default="{}")
    budget_json = Column(Text, nullable=False, default="{}")
    skipped_sources_json = Column(Text, nullable=False, default="[]")
    query_count = Column(Integer, nullable=False, default=0)
    result_count = Column(Integer, nullable=False, default=0)
    proposal_count = Column(Integer, nullable=False, default=0)
    error = Column(Text)
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime)


class WebEnrichmentProposal(Base):
    __tablename__ = "aletheia_web_enrichment_proposals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("aletheia_web_enrichment_runs.id"), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    proposal_key = Column(String(255), nullable=False)
    target_artifact_key = Column(String(255), nullable=False)
    ontology_artifact_id = Column(Integer, ForeignKey("aletheia_ontology_artifacts.id"))
    source_url = Column(String(1000), nullable=False)
    source_title = Column(String(1000))
    summary = Column(Text)
    raw_payload_json = Column(Text, nullable=False, default="{}")
    content_hash = Column(String(128), nullable=False)
    confidence = Column(Float, nullable=False, default=0.65)
    status = Column(String(50), nullable=False, default="draft")
    created_at = Column(DateTime, default=datetime.utcnow)


class ReasoningTask(Base):
    __tablename__ = "aletheia_reasoning_tasks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    canonical_key = Column(String(255), nullable=False)
    question = Column(Text, nullable=False)
    scope_json = Column(Text, nullable=False, default="{}")
    allowed_tools_json = Column(Text, nullable=False, default="[]")
    status = Column(String(50), nullable=False, default="active")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ReasoningRun(Base):
    __tablename__ = "aletheia_reasoning_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(Integer, ForeignKey("aletheia_reasoning_tasks.id"), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    run_key = Column(String(255), nullable=False)
    agent_name = Column(String(255), nullable=False)
    prompt_version = Column(String(100), nullable=False)
    query_plan_json = Column(Text, nullable=False, default="[]")
    tool_calls_json = Column(Text, nullable=False, default="[]")
    evidence_paths_json = Column(Text, nullable=False, default="[]")
    output_json = Column(Text, nullable=False, default="{}")
    eval_result_json = Column(Text, nullable=False, default="{}")
    status = Column(String(50), nullable=False, default="completed")
    latency_ms = Column(Integer, nullable=False, default=0)
    cost_estimate = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime, default=datetime.utcnow)


class ReasoningFinding(Base):
    __tablename__ = "aletheia_reasoning_findings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("aletheia_reasoning_runs.id"), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    canonical_key = Column(String(255), nullable=False)
    title = Column(String(255), nullable=False)
    conclusion = Column(Text, nullable=False)
    confidence = Column(Float, nullable=False, default=0.0)
    supporting_evidence_json = Column(Text, nullable=False, default="[]")
    counter_evidence_json = Column(Text, nullable=False, default="[]")
    recommended_action_json = Column(Text, nullable=False, default="{}")
    status = Column(String(50), nullable=False, default="draft")
    version = Column(Integer, nullable=False, default=1)
    source_agent = Column(String(255), nullable=False, default="ReasoningWorkbenchAgent")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ReasoningReviewEvent(Base):
    __tablename__ = "aletheia_reasoning_reviews"

    id = Column(Integer, primary_key=True, autoincrement=True)
    finding_id = Column(Integer, ForeignKey("aletheia_reasoning_findings.id"), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    canonical_key = Column(String(255), nullable=False)
    decision = Column(String(50), nullable=False)
    reviewer = Column(String(255), nullable=False)
    reason = Column(Text)
    before_status = Column(String(50))
    after_status = Column(String(50))
    before_version = Column(Integer)
    after_version = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)


class IterativeGraphEnrichmentRun(Base):
    __tablename__ = "aletheia_iterative_graph_enrichment_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    run_key = Column(String(255), nullable=False)
    source_agent = Column(String(255), nullable=False, default="IterativeGraphEnrichmentAgent")
    status = Column(String(50), nullable=False, default="running")
    objective = Column(Text)
    frontier_json = Column(Text, nullable=False, default="[]")
    expansion_trace_json = Column(Text, nullable=False, default="[]")
    safety_profile_json = Column(Text, nullable=False, default="{}")
    budget_json = Column(Text, nullable=False, default="{}")
    skipped_sources_json = Column(Text, nullable=False, default="[]")
    proposed_count = Column(Integer, nullable=False, default=0)
    pruned_count = Column(Integer, nullable=False, default=0)
    finding_count = Column(Integer, nullable=False, default=0)
    error = Column(Text)
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime)


class ProposedGraphElement(Base):
    __tablename__ = "aletheia_proposed_graph_elements"
    __table_args__ = (
        UniqueConstraint("project_id", "element_key", name="uq_aletheia_proposed_graph_elements_project_key"),
        Index("ix_aletheia_proposed_graph_run", "project_id", "run_id", "iteration"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("aletheia_iterative_graph_enrichment_runs.id"), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    element_key = Column(String(255), nullable=False)
    element_type = Column(String(50), nullable=False)
    name = Column(String(500), nullable=False)
    payload_json = Column(Text, nullable=False, default="{}")
    evidence_refs_json = Column(Text, nullable=False, default="[]")
    source_url = Column(String(1000))
    confidence = Column(Float, nullable=False, default=0.6)
    status = Column(String(50), nullable=False, default="draft")
    iteration = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, default=datetime.utcnow)


class GraphIdentityIndex(Base):
    __tablename__ = "aletheia_graph_identity_index"
    __table_args__ = (
        UniqueConstraint("project_id", "source_space", "source_key", "element_kind", name="uq_aletheia_graph_identity_project_source_kind"),
        UniqueConstraint("project_id", "source_space", "identity_key", name="uq_aletheia_graph_identity_project_space_identity"),
        Index("ix_aletheia_graph_identity_lookup", "project_id", "element_kind", "identity_key"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    identity_key = Column(String(1000), nullable=False)
    element_kind = Column(String(50), nullable=False)
    candidate_id = Column(String(255), nullable=False)
    source_space = Column(String(100), nullable=False)
    source_key = Column(String(1000), nullable=False)
    source_status = Column(String(50), nullable=False, default="draft")
    match_label = Column(String(500))
    match_relation = Column(String(255))
    identity_json = Column(Text, nullable=False, default="{}")
    evidence_refs_json = Column(Text, nullable=False, default="[]")
    dedup_text = Column(Text)
    embedding_model = Column(String(255))
    embedding_dim = Column(Integer)
    embedding_json = Column(Text)
    vector_fingerprint = Column(String(128))
    payload_fingerprint = Column(String(128), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class GraphDeepResearchBenchmarkRun(Base):
    __tablename__ = "aletheia_graph_deep_research_benchmarks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(String(255), nullable=False, default="default")
    benchmark_key = Column(String(255), nullable=False)
    enrichment_run_key = Column(String(255), nullable=False)
    baseline_name = Column(String(255), nullable=False, default="external_deep_research_baseline")
    baseline_summary_json = Column(Text, nullable=False, default="{}")
    graph_findings_json = Column(Text, nullable=False, default="[]")
    comparison_json = Column(Text, nullable=False, default="{}")
    status = Column(String(50), nullable=False, default="completed")
    created_at = Column(DateTime, default=datetime.utcnow)


class AgentRuntimeConfig(Base):
    __tablename__ = "aletheia_agent_runtime_configs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    runtime_id = Column(String(255), nullable=False, unique=True)
    runtime_type = Column(String(100), nullable=False)
    binary_ref = Column(String(500), nullable=False)
    command_template_id = Column(String(255), nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
    health_status = Column(String(50), nullable=False, default="unknown")
    health_detail_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AgentPolicy(Base):
    __tablename__ = "aletheia_agent_policies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    policy_id = Column(String(255), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    allowed_paths_json = Column(Text, nullable=False, default="[]")
    allowed_tools_json = Column(Text, nullable=False, default="[]")
    blocked_tools_json = Column(Text, nullable=False, default="[]")
    max_runtime_seconds = Column(Integer, nullable=False, default=30)
    max_output_bytes = Column(Integer, nullable=False, default=65536)
    env_allowlist_json = Column(Text, nullable=False, default="[]")
    secret_policy = Column(String(100), nullable=False, default="deny")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class AgentRun(Base):
    __tablename__ = "aletheia_agent_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_key = Column(String(255), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    runtime_id = Column(String(255), nullable=False)
    policy_id = Column(String(255), nullable=False)
    task_type = Column(String(100), nullable=False)
    prompt_hash = Column(String(128), nullable=False)
    status = Column(String(50), nullable=False, default="pending")
    tool_calls_json = Column(Text, nullable=False, default="[]")
    policy_violations_json = Column(Text, nullable=False, default="[]")
    files_touched_json = Column(Text, nullable=False, default="[]")
    output_refs_json = Column(Text, nullable=False, default="{}")
    stdout_ref = Column(Text)
    stderr_ref = Column(Text)
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime)


class AgentOutputArtifact(Base):
    __tablename__ = "aletheia_agent_output_artifacts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(Integer, ForeignKey("aletheia_agent_runs.id"), nullable=False)
    project_id = Column(String(255), nullable=False, default="default")
    artifact_type = Column(String(100), nullable=False)
    payload_json = Column(Text, nullable=False, default="{}")
    status = Column(String(50), nullable=False, default="draft")
    created_at = Column(DateTime, default=datetime.utcnow)


def upsert_artifact(
    session,
    *,
    artifact_type: str,
    natural_key: str,
    name: str,
    description: str | None,
    payload: dict[str, Any],
    source_refs: Iterable[str],
    source_agent: str,
    project_id: str | None = None,
    confidence: float = 1.0,
    status: str = "draft",
) -> OntologyArtifact:
    canonical_key = canonical_key_for(artifact_type, natural_key)
    project_id = project_id or os.environ.get("ALETHEIA_TENANT", "default")
    source_refs_list = list(dict.fromkeys(source_refs))
    artifact = session.query(OntologyArtifact).filter_by(project_id=project_id, canonical_key=canonical_key).first()

    if artifact:
        is_new = False
    else:
        is_new = True
        artifact = OntologyArtifact(
            project_id=project_id,
            canonical_key=canonical_key,
            artifact_type=artifact_type,
            source_agent=source_agent,
        )
        session.add(artifact)

    payload_json = _json_dump(payload)
    source_refs_json = _json_dump(source_refs_list)
    changed = (
        artifact.project_id != project_id
        or artifact.name != name
        or artifact.description != description
        or artifact.payload_json != payload_json
        or artifact.confidence != confidence
        or artifact.source_refs_json != source_refs_json
        or artifact.status != status
    )
    artifact._is_new_artifact = is_new
    artifact._version_bumped = False
    if changed and not is_new:
        artifact.version += 1
        artifact._version_bumped = True

    artifact.project_id = project_id
    artifact.name = name
    artifact.description = description
    artifact.payload_json = payload_json
    artifact.confidence = confidence
    artifact.source_refs_json = source_refs_json
    artifact.status = status
    artifact.updated_at = datetime.utcnow()
    return artifact


def replace_evidence(
    session,
    artifact: OntologyArtifact,
    evidence_items: Iterable[dict[str, Any]],
) -> None:
    session.flush()
    desired = []
    for item in evidence_items:
        raw_payload = item.get("payload", {})
        desired.append(
            {
                "evidence_type": item["evidence_type"],
                "source_ref": item["source_ref"],
                "content_hash": item.get("content_hash") or _content_hash(
                    {
                        "evidence_type": item["evidence_type"],
                        "source_ref": item["source_ref"],
                        "summary": item.get("summary"),
                        "raw_payload": raw_payload,
                    }
                ),
                "summary": item.get("summary"),
                "raw_payload_json": _json_dump(raw_payload),
                "confidence": item.get("confidence", 1.0),
            }
        )
    current = [
        {
            "evidence_type": row.evidence_type,
            "source_ref": row.source_ref,
            "content_hash": row.content_hash,
            "summary": row.summary,
            "raw_payload_json": row.raw_payload_json,
            "confidence": row.confidence,
        }
        for row in session.query(ArtifactEvidence).filter_by(artifact_id=artifact.id).all()
    ]
    if (
        sorted(current, key=lambda x: (x["source_ref"], x["content_hash"] or ""))
        != sorted(desired, key=lambda x: (x["source_ref"], x["content_hash"] or ""))
        and not getattr(artifact, "_is_new_artifact", False)
        and not getattr(artifact, "_version_bumped", False)
    ):
        artifact.version += 1
        artifact._version_bumped = True

    session.query(ArtifactEvidence).filter_by(artifact_id=artifact.id).delete()
    for item in desired:
        session.add(
            ArtifactEvidence(
                artifact_id=artifact.id,
                evidence_type=item["evidence_type"],
                source_ref=item["source_ref"],
                content_hash=item["content_hash"],
                summary=item.get("summary"),
                raw_payload_json=item["raw_payload_json"],
                confidence=item.get("confidence", 1.0),
            )
        )


def delete_artifacts_by_type(session, artifact_types: Iterable[str], project_id: str | None = None) -> None:
    artifact_type_list = list(artifact_types)
    if not artifact_type_list:
        return
    project_id = project_id or os.environ.get("ALETHEIA_TENANT", "default")
    artifact_ids = [
        row[0]
        for row in session.query(OntologyArtifact.id)
        .filter(OntologyArtifact.artifact_type.in_(artifact_type_list))
        .filter(OntologyArtifact.project_id == project_id)
        .all()
    ]
    if not artifact_ids:
        return
    session.query(ArtifactEvidence).filter(ArtifactEvidence.artifact_id.in_(artifact_ids)).delete(
        synchronize_session=False
    )
    session.query(OntologyArtifact).filter(OntologyArtifact.id.in_(artifact_ids)).delete(
        synchronize_session=False
    )


def _rename_legacy_schema_modeling_tables(engine) -> None:
    if engine.dialect.name == "sqlite":
        return
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                DO $$
                BEGIN
                    IF to_regclass('public.aletheia_business_objects') IS NOT NULL
                       AND to_regclass('public.aletheia_schema_object_candidates') IS NULL THEN
                        ALTER TABLE aletheia_business_objects RENAME TO aletheia_schema_object_candidates;
                    END IF;
                    IF to_regclass('public.aletheia_object_mappings') IS NOT NULL
                       AND to_regclass('public.aletheia_schema_object_mappings') IS NULL THEN
                        ALTER TABLE aletheia_object_mappings RENAME TO aletheia_schema_object_mappings;
                    END IF;
                    IF to_regclass('public.aletheia_business_links') IS NOT NULL
                       AND to_regclass('public.aletheia_schema_link_candidates') IS NULL THEN
                        ALTER TABLE aletheia_business_links RENAME TO aletheia_schema_link_candidates;
                    END IF;
                END $$;
                """
            )
        )


def _ensure_schema_migration_table(conn) -> None:
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS aletheia_schema_migrations (
                version VARCHAR(255) PRIMARY KEY,
                description TEXT NOT NULL,
                applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    )


def _record_schema_migration(conn, version: str, description: str) -> None:
    conn.execute(
        text(
            """
            INSERT INTO aletheia_schema_migrations (version, description)
            VALUES (:version, :description)
            ON CONFLICT (version) DO NOTHING
            """
        ),
        {"version": version, "description": description},
    )


def _sqlite_index_columns(conn, index_name: str) -> list[str]:
    return [row[2] for row in conn.execute(text(f"PRAGMA index_info({index_name})")).fetchall()]


def _sqlite_needs_schema_object_candidate_rebuild(conn) -> bool:
    indexes = conn.execute(text("PRAGMA index_list(aletheia_schema_object_candidates)")).fetchall()
    for row in indexes:
        index_name = row[1]
        unique = bool(row[2])
        if unique and _sqlite_index_columns(conn, index_name) == ["name"]:
            return True
    return False


def _sqlite_rebuild_schema_object_candidates_for_tenant_uniqueness(conn) -> None:
    if not _sqlite_needs_schema_object_candidate_rebuild(conn):
        return
    conn.execute(text("ALTER TABLE aletheia_schema_object_candidates RENAME TO aletheia_schema_object_candidates_legacy"))
    conn.execute(
        text(
            """
            CREATE TABLE aletheia_schema_object_candidates (
                id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                project_id VARCHAR(255) NOT NULL DEFAULT 'default',
                name VARCHAR(255) NOT NULL,
                description TEXT,
                artifact_id INTEGER,
                graph_label VARCHAR(255),
                extraction_sql TEXT,
                ngql_schema TEXT,
                created_at DATETIME
            )
            """
        )
    )
    legacy_columns = {
        row[1]
        for row in conn.execute(text("PRAGMA table_info(aletheia_schema_object_candidates_legacy)")).fetchall()
    }
    select_columns = [
        "id",
        "COALESCE(project_id, 'default')" if "project_id" in legacy_columns else "'default'",
        "name",
        "description" if "description" in legacy_columns else "NULL",
        "artifact_id" if "artifact_id" in legacy_columns else "NULL",
        "graph_label" if "graph_label" in legacy_columns else "NULL",
        "extraction_sql" if "extraction_sql" in legacy_columns else "NULL",
        "ngql_schema" if "ngql_schema" in legacy_columns else "NULL",
        "created_at" if "created_at" in legacy_columns else "CURRENT_TIMESTAMP",
    ]
    conn.execute(
        text(
            f"""
            INSERT INTO aletheia_schema_object_candidates
                (id, project_id, name, description, artifact_id, graph_label,
                 extraction_sql, ngql_schema, created_at)
            SELECT {", ".join(select_columns)}
            FROM aletheia_schema_object_candidates_legacy
            """
        )
    )
    conn.execute(text("DROP TABLE aletheia_schema_object_candidates_legacy"))


def ensure_artifact_schema(engine) -> None:
    _rename_legacy_schema_modeling_tables(engine)
    Base.metadata.create_all(engine)
    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            _ensure_schema_migration_table(conn)
            _record_schema_migration(conn, METADATA_SCHEMA_BASE_VERSION, "base metadata schema initialized")
            _sqlite_rebuild_schema_object_candidates_for_tenant_uniqueness(conn)
            rows = conn.execute(text("PRAGMA table_info(aletheia_graph_identity_index)")).fetchall()
            columns = {row[1] for row in rows}
            sqlite_columns = {
                "dedup_text": "TEXT",
                "embedding_model": "VARCHAR(255)",
                "embedding_dim": "INTEGER",
                "embedding_json": "TEXT",
                "vector_fingerprint": "VARCHAR(128)",
            }
            for column, column_type in sqlite_columns.items():
                if column not in columns:
                    conn.execute(text(f"ALTER TABLE aletheia_graph_identity_index ADD COLUMN {column} {column_type}"))
            conn.execute(text("DROP INDEX IF EXISTS uq_aletheia_graph_identity_project_source_key"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_artifacts_project_key ON aletheia_ontology_artifacts (project_id, canonical_key)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_schema_object_candidates_project_name ON aletheia_schema_object_candidates (project_id, name)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_schema_link_candidates_project_endpoints_type ON aletheia_schema_link_candidates (project_id, source_object_id, target_object_id, link_type)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_graph_identity_project_source_kind ON aletheia_graph_identity_index (project_id, source_space, source_key, element_kind)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_graph_identity_project_space_identity ON aletheia_graph_identity_index (project_id, source_space, identity_key)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_aletheia_graph_identity_lookup ON aletheia_graph_identity_index (project_id, element_kind, identity_key)"))
            _record_schema_migration(
                conn,
                METADATA_SCHEMA_TENANT_UNIQUENESS_VERSION,
                "tenant-scoped schema candidate and artifact uniqueness",
            )
        return
    with engine.begin() as conn:
        _ensure_schema_migration_table(conn)
        _record_schema_migration(conn, METADATA_SCHEMA_BASE_VERSION, "base metadata schema initialized")
        conn.execute(text("ALTER TABLE aletheia_artifact_reviews ADD COLUMN IF NOT EXISTS project_id VARCHAR(255) DEFAULT 'default'"))
        conn.execute(text("UPDATE aletheia_artifact_reviews r SET project_id = a.project_id FROM aletheia_ontology_artifacts a WHERE r.artifact_id = a.id AND (r.project_id IS NULL OR r.project_id = 'default')"))
        conn.execute(text("ALTER TABLE aletheia_artifact_reviews ALTER COLUMN project_id SET NOT NULL"))
        conn.execute(text("ALTER TABLE aletheia_schema_object_candidates ADD COLUMN IF NOT EXISTS project_id VARCHAR(255) DEFAULT 'default'"))
        conn.execute(text("ALTER TABLE aletheia_schema_link_candidates ADD COLUMN IF NOT EXISTS project_id VARCHAR(255) DEFAULT 'default'"))
        conn.execute(text("ALTER TABLE aletheia_business_actions ADD COLUMN IF NOT EXISTS project_id VARCHAR(255) DEFAULT 'default'"))
        conn.execute(text("ALTER TABLE aletheia_ontology_artifacts DROP CONSTRAINT IF EXISTS aletheia_ontology_artifacts_canonical_key_key"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_artifacts_project_key ON aletheia_ontology_artifacts (project_id, canonical_key)"))
        conn.execute(text("ALTER TABLE aletheia_schema_object_candidates ADD COLUMN IF NOT EXISTS artifact_id INTEGER"))
        conn.execute(text("ALTER TABLE aletheia_schema_object_candidates ADD COLUMN IF NOT EXISTS graph_label VARCHAR(255)"))
        conn.execute(text("ALTER TABLE aletheia_schema_object_candidates ADD COLUMN IF NOT EXISTS extraction_sql TEXT"))
        conn.execute(text("ALTER TABLE aletheia_schema_object_candidates ADD COLUMN IF NOT EXISTS ngql_schema TEXT"))
        conn.execute(text("ALTER TABLE aletheia_schema_link_candidates ADD COLUMN IF NOT EXISTS artifact_id INTEGER"))
        conn.execute(text("ALTER TABLE aletheia_schema_link_candidates ADD COLUMN IF NOT EXISTS graph_edge_name VARCHAR(255)"))
        conn.execute(text("ALTER TABLE aletheia_schema_link_candidates ADD COLUMN IF NOT EXISTS extraction_sql TEXT"))
        conn.execute(text("ALTER TABLE aletheia_schema_link_candidates ADD COLUMN IF NOT EXISTS ngql_schema TEXT"))
        conn.execute(text("ALTER TABLE aletheia_business_actions ADD COLUMN IF NOT EXISTS artifact_id INTEGER"))
        conn.execute(text("ALTER TABLE aletheia_schema_object_candidates DROP CONSTRAINT IF EXISTS aletheia_schema_object_candidates_name_key"))
        conn.execute(text("DROP INDEX IF EXISTS aletheia_schema_object_candidates_name_key"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_schema_object_candidates_project_name ON aletheia_schema_object_candidates (project_id, name)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_schema_link_candidates_project_endpoints_type ON aletheia_schema_link_candidates (project_id, source_object_id, target_object_id, link_type)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_reasoning_tasks_project_key ON aletheia_reasoning_tasks (project_id, canonical_key)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_reasoning_runs_project_key ON aletheia_reasoning_runs (project_id, run_key)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_reasoning_findings_project_key ON aletheia_reasoning_findings (project_id, canonical_key)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_agent_policies_project_key ON aletheia_agent_policies (project_id, policy_id)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_agent_runs_project_key ON aletheia_agent_runs (project_id, run_key)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_web_enrichment_runs_project_key ON aletheia_web_enrichment_runs (project_id, run_key)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_web_enrichment_proposals_project_key ON aletheia_web_enrichment_proposals (project_id, proposal_key)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_aletheia_web_enrichment_target ON aletheia_web_enrichment_proposals (project_id, target_artifact_key)"))
        conn.execute(text("ALTER TABLE aletheia_web_enrichment_runs ADD COLUMN IF NOT EXISTS skipped_sources_json TEXT NOT NULL DEFAULT '[]'"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_iterative_graph_runs_project_key ON aletheia_iterative_graph_enrichment_runs (project_id, run_key)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_proposed_graph_elements_project_key ON aletheia_proposed_graph_elements (project_id, element_key)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_aletheia_proposed_graph_run ON aletheia_proposed_graph_elements (project_id, run_id, iteration)"))
        conn.execute(text("ALTER TABLE aletheia_graph_identity_index DROP CONSTRAINT IF EXISTS uq_aletheia_graph_identity_project_source_key"))
        conn.execute(text("DROP INDEX IF EXISTS uq_aletheia_graph_identity_project_source_key"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_graph_identity_project_source_kind ON aletheia_graph_identity_index (project_id, source_space, source_key, element_kind)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_graph_identity_project_space_identity ON aletheia_graph_identity_index (project_id, source_space, identity_key)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_aletheia_graph_identity_lookup ON aletheia_graph_identity_index (project_id, element_kind, identity_key)"))
        conn.execute(text("ALTER TABLE aletheia_graph_identity_index ADD COLUMN IF NOT EXISTS dedup_text TEXT"))
        conn.execute(text("ALTER TABLE aletheia_graph_identity_index ADD COLUMN IF NOT EXISTS embedding_model VARCHAR(255)"))
        conn.execute(text("ALTER TABLE aletheia_graph_identity_index ADD COLUMN IF NOT EXISTS embedding_dim INTEGER"))
        conn.execute(text("ALTER TABLE aletheia_graph_identity_index ADD COLUMN IF NOT EXISTS embedding_json TEXT"))
        conn.execute(text("ALTER TABLE aletheia_graph_identity_index ADD COLUMN IF NOT EXISTS vector_fingerprint VARCHAR(128)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_aletheia_graph_benchmarks_project_key ON aletheia_graph_deep_research_benchmarks (project_id, benchmark_key)"))
        _record_schema_migration(
            conn,
            METADATA_SCHEMA_TENANT_UNIQUENESS_VERSION,
            "tenant-scoped schema candidate and artifact uniqueness",
        )


def _project_id_for(row) -> str:
    return getattr(row, "project_id", None) or os.environ.get("ALETHEIA_TENANT", "default")


def sync_action_artifact(session, action: BusinessAction) -> OntologyArtifact:
    artifact = upsert_artifact(
        session,
        artifact_type="action",
        natural_key=f"{action.action_type}:{action.source_name}:{action.name}",
        name=action.name,
        description=action.description,
        payload={
            "name": action.name,
            "action_type": action.action_type,
            "source_name": action.source_name,
            "is_safe": action.is_safe,
            "inputs_json": action.inputs_json,
            "outputs_json": action.outputs_json,
        },
        source_refs=[f"{action.action_type}:{action.source_name}"],
        source_agent="ActionSynthesizerAgent",
        project_id=_project_id_for(action),
        status="draft" if action.is_safe else "needs_review",
    )
    replace_evidence(
        session,
        artifact,
        [
            {
                "evidence_type": action.action_type or "action_source",
                "source_ref": f"{action.action_type}:{action.source_name}",
                "summary": action.description,
                "payload": {
                    "is_safe": action.is_safe,
                    "inputs_json": action.inputs_json,
                    "outputs_json": action.outputs_json,
                },
            }
        ],
    )
    action.artifact_id = artifact.id
    return artifact
