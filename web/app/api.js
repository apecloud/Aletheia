/* Aletheia API client
   ------------------------------------------------------------------
   Talks to the Aletheia workbench server endpoints. Base URL is configurable
   + persisted to localStorage.

   Normalizes the server's snake_case artifact shape into the
   camelCase shape this prototype's components consume.
*/

(function () {
  const LS_KEY = "aletheia.api.baseUrl";
  const LS_MOCK = "aletheia.api.allowMock"; // "1" = mock fallback on, anything else = off (default)

  // ---------- base URL ----------
  function getBaseUrl() {
    try {
      const v = localStorage.getItem(LS_KEY);
      if (v) return v.replace(/\/$/, "");
    } catch {}
    return (window.location && window.location.origin) || "http://localhost:8765";
  }
  function setBaseUrl(v) {
    try { localStorage.setItem(LS_KEY, (v || "").replace(/\/$/, "")); } catch {}
    window.dispatchEvent(new CustomEvent("aletheia:base-url-changed", { detail: getBaseUrl() }));
  }
  function isMockAllowed() {
    try { return localStorage.getItem(LS_MOCK) === "1"; } catch { return false; }
  }
  function setMockAllowed(v) {
    try { localStorage.setItem(LS_MOCK, v ? "1" : "0"); } catch {}
    window.dispatchEvent(new CustomEvent("aletheia:mock-toggled", { detail: v }));
  }

  // ---------- fetch helper ----------
  function normalizeFetchError(err, url, path) {
    if (err && err.status) return err;
    const message = err && err.message ? String(err.message) : String(err || "network error");
    const isNetworkFetchError =
      message.toLowerCase().includes("failed to fetch")
      || message.toLowerCase().includes("load failed")
      || (err && err.name === "TypeError");
    if (!isNetworkFetchError) return err;
    const friendly = new Error(
      `Cannot reach Aletheia API at ${url}. Check that the workbench server is running and the API base URL is correct. · ${path}`
    );
    friendly.status = 0;
    friendly.path = path;
    friendly.cause = err;
    return friendly;
  }

  async function fetchJson(path, opts = {}) {
    const url = getBaseUrl() + path;
    let res;
    try {
      res = await fetch(url, {
        ...opts,
        headers: {
          "Accept": "application/json",
          ...(opts.body ? { "Content-Type": "application/json" } : {}),
          ...(opts.headers || {}),
        },
      });
    } catch (err) {
      throw normalizeFetchError(err, url, path);
    }
    if (!res.ok) {
      let detail = "";
      try { const b = await res.json(); detail = b.error || b.message || b.detail || ""; } catch {}
      const msg = detail || `HTTP ${res.status} ${res.statusText}`;
      const err = new Error(`${msg} · ${path}`);
      err.status = res.status;
      err.path = path;
      throw err;
    }
    if (res.status === 204) return null;
    return await res.json();
  }
  function withTenantQs(path, tenant, extra = {}) {
    const qs = new URLSearchParams({ tenant: tenant || "default", ...extra });
    return path + "?" + qs.toString();
  }

  // ---------- reasoning normalizers ----------
  const EVIDENCE_KIND_MAP = {
    instance_node: "fact",
    instance_edge: "fact",
    ontology_artifact: "fact",
    aggregate: "fact",
    question_scope: "fact",
    controlled_aggregate: "fact",
    graph_node: "fact",
    graph_edge: "fact",
    hypothesis: "hypothesis",
    conflict: "conflict",
    missing: "missing",
    fact: "fact",
  };
  function normalizeEvidencePath(ep) {
    return {
      kind: EVIDENCE_KIND_MAP[ep.kind] || ep.kind || "fact",
      title: ep.label || ep.title || ep.summary || ep.description || "—",
      src: ep.source_ref || ep.source || ep.src || "",
      conf: typeof ep.confidence === "number" ? ep.confidence : (ep.conf != null ? ep.conf : null),
      url: ep.url || null,
      _raw: ep,
    };
  }
  function normalizeReasoningTask(t, extra) {
    if (!t) return t;
    const scope = t.scope || {};
    const run = (extra && extra.latest_run) || t.latest_run || null;
    const findings = (extra && extra.findings) || t.findings || [];
    const out = { ...t };
    if (!out.center_node) {
      out.center_node = scope.center_node
        || (scope.object_type && scope.instance_id ? scope.object_type + ":" + scope.instance_id : null)
        || null;
    }
    if (out.depth == null) out.depth = scope.depth || 1;
    if (out.limit == null) out.limit = scope.node_limit || scope.limit || 200;
    if (!out.source) {
      const rawSource = scope.source
        || (t.canonical_key && t.canonical_key.includes("graph-scope") ? "graph_explorer" : "manual");
      const sourceMap = { question_center: "manual", graph_explorer: "graph", manual: "manual", graph: "graph" };
      out.source = sourceMap[rawSource] || rawSource;
    }
    if (!out.name) out.name = out.question;
    if (run) {
      out.latest_run = run;
      if (!out.evidence_paths || out.evidence_paths.length === 0) {
        out.evidence_paths = (run.evidence_paths || []).map(normalizeEvidencePath);
      }
    }
    if (!out.evidence_paths) out.evidence_paths = [];
    if (findings.length > 0 && !out.finding) {
      const latest = findings[0];
      let actionText = latest.action_proposal || latest.recommended_action || null;
      if (actionText && typeof actionText === "object") {
        actionText = actionText.description || actionText.summary || JSON.stringify(actionText);
      }
      let counterText = latest.counter_evidence;
      if (Array.isArray(counterText)) {
        counterText = counterText.map(c => c.summary || c.description || JSON.stringify(c)).join(" · ");
      } else if (counterText && typeof counterText === "object") {
        counterText = counterText.summary || counterText.description || JSON.stringify(counterText);
      }
      out.finding = {
        ...latest,
        action_proposal: actionText,
        counter_evidence: counterText || null,
      };
      out.findings = findings;
    }
    if (out.finding && !out.confidence && out.finding.confidence != null) {
      out.confidence = out.finding.confidence;
    }
    return out;
  }

  // ---------- artifact normalizers ----------
  function compactArtifactText(value, maxLen) {
    const text = String(value || "").replace(/\s+/g, " ").trim();
    if (!text) return "";
    return text.length > maxLen ? text.slice(0, Math.max(0, maxLen - 1)).trimEnd() + "…" : text;
  }
  function hostFromUrl(value) {
    try { return new URL(value).hostname.replace(/^www\./, ""); }
    catch { return ""; }
  }
  function webEnrichmentArtifactTitle(a) {
    const payload = a?.payload || {};
    const source = payload.source || {};
    const target = payload.target_name || payload.target_artifact_key || "ontology artifact";
    const evidence = payload.proposed_enrichment || source.snippet || source.title || source.url || a?.canonical_key;
    return `${target} enrichment · ${compactArtifactText(evidence, 72)}`;
  }
  function webEnrichmentArtifactDescription(a) {
    const payload = a?.payload || {};
    const source = payload.source || {};
    const sourceLabel = source.title || hostFromUrl(source.url) || source.url || "external source";
    const retrieved = source.retrieved_at ? String(source.retrieved_at).slice(0, 10) : "";
    const query = source.search_query ? ` Query: ${compactArtifactText(source.search_query, 100)}` : "";
    return `Review external evidence from ${sourceLabel}${retrieved ? ` (${retrieved})` : ""}.${query}`;
  }
  // Convert real artifact (snake_case) → the prototype's shape.
  function normalizeArtifact(a) {
    if (!a) return null;
    const typeMap = {
      object: "ObjectType", link: "LinkType", property: "Property", action: "Action",
      ObjectType: "ObjectType", LinkType: "LinkType", Property: "Property",
    };
    const statusMap = {
      approved: "approved",
      proposed: "proposed",
      needs_changes: "changes",
      rejected: "rejected",
      draft: "proposed",
    };
    const isWebEnrichment = String(a.artifact_type || "").toLowerCase() === "webenrichment";
    const ontologyPart = String((a.payload || {}).ontology_part || "").toLowerCase();
    const title = isWebEnrichment ? webEnrichmentArtifactTitle(a) : (a.name || a.canonical_key || "Untitled");
    const desc = isWebEnrichment ? webEnrichmentArtifactDescription(a) : (a.description || "");
    return {
      id: a.canonical_key || a.id,
      canonical_key: a.canonical_key || a.id,
      type: String(a.artifact_type || "").toLowerCase() === "object" && ontologyPart === "concrete_object"
        ? "Object"
        : typeMap[a.artifact_type] || a.artifact_type || "ObjectType",
      key: a.name || a.canonical_key || "",
      title,
      desc,
      status: statusMap[a.status] || a.status || "proposed",
      rawStatus: a.status,
      confidence: typeof a.confidence === "number" ? a.confidence : (a.confidence ? parseFloat(a.confidence) : 0),
      agent: a.source_agent || "unknown",
      version: a.version != null ? String(a.version) : "1",
      updated: a.updated_at || a.created_at || "",
      created: a.created_at || "",
      payload: a.payload || {},
      sourceSchema: a.source_schema || null,
      canonical: a.canonical || null,
      usedBy: a.used_by || [],
      webEnrichment: a.web_enrichment || [],
      evidence: (a.evidence || []).map(normalizeEvidence),
      audit:    (a.reviews  || []).map(normalizeAudit),
      sourceRefs: a.source_refs || [],
      _raw: a,
    };
  }
  function normalizeEvidence(e) {
    const kindMap = { fact: "fact", hypothesis: "hypothesis", conflict: "conflict", missing: "missing" };
    const rawKind = e.kind || e.evidence_type || e.type;
    return {
      kind: kindMap[rawKind] || rawKind || "fact",
      title: e.title || e.summary || e.description || "(unlabeled evidence)",
      src: e.source_ref || e.source || e.path || "",
      conf: typeof e.confidence === "number" ? e.confidence : null,
      contentHash: e.content_hash || null,
      rawPayload: e.raw_payload || e.raw_payload_json || null,
      created: e.created_at || "",
      _raw: e,
    };
  }
  function normalizeAudit(r) {
    const actMap = {
      approved: "approved", approve: "approved",
      rejected: "rejected", reject: "rejected",
      needs_changes: "changes",
      edit: "changes",
      comment: "comment", commented: "comment",
      proposed: "proposed", drafted: "draft", draft: "draft",
    };
    const ts = r.created_at || r.timestamp || r.at || "";
    return {
      ts: typeof ts === "string" ? ts.slice(11, 16) || ts.slice(0, 10) : "—",
      act: actMap[r.decision] || actMap[r.action] || actMap[r.status] || r.decision || r.action || "comment",
      who: r.reviewer || r.actor || r.source_agent || "system",
      detail: r.reason || r.note || r.comment || "",
      beforeStatus: r.before_status || null,
      afterStatus: r.after_status || null,
      beforeVersion: r.before_version || null,
      afterVersion: r.after_version || null,
      created: r.created_at || "",
      _raw: r,
    };
  }
  function normalizeTenant(t) {
    return {
      id: t.tenant_id || t.id,
      name: (t.display_name || t.tenant_id || "tenant") + (t.namespace ? " · " + t.namespace : ""),
      namespace: t.namespace || "",
      graph: t.graph_db || t.graph_database || t.graph || "",
      _raw: t,
    };
  }

  // ---------- endpoint wrappers ----------
  const api = {
    LS_KEY,
    getBaseUrl, setBaseUrl,
    isMockAllowed, setMockAllowed,
    fetchJson,

    async ping() {
      // not all backends have a dedicated ping — /api/tenants is cheap
      const data = await fetchJson("/api/tenants");
      return { ok: true, tenants: (data.tenants || data || []).length };
    },

    async tenants() {
      const data = await fetchJson("/api/tenants");
      return (data.tenants || data || []).map(normalizeTenant);
    },

    async artifacts(tenant, filters = {}) {
      const qs = new URLSearchParams({ tenant: tenant || "default" });
      if (filters.type) qs.set("type", filters.type);
      if (filters.status) qs.set("status", filters.status);
      if (filters.search) qs.set("q", filters.search);
      const data = await fetchJson("/api/artifacts?" + qs.toString());
      return (data.artifacts || data || []).map(normalizeArtifact);
    },

    async artifact(canonicalKey, tenant) {
      const data = await fetchJson(withTenantQs(
        `/api/artifacts/${encodeURIComponent(canonicalKey)}`, tenant));
      return normalizeArtifact(data.artifact || data);
    },

    async reviewAction(canonicalKey, action, body, tenant) {
      // action: "approve" | "reject" | "needs-changes" | "comment"
      const data = await fetchJson(withTenantQs(
        `/api/artifacts/${encodeURIComponent(canonicalKey)}/${action}`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
      return normalizeArtifact(data.artifact || data);
    },

    async webEnrichmentProposals(tenant, artifact, limit = 50) {
      const qs = {};
      if (artifact) qs.artifact = artifact;
      if (limit) qs.limit = String(limit);
      const data = await fetchJson(withTenantQs("/api/web-enrichment/proposals", tenant, qs));
      return data;
    },

    async graphContext(tenant, { type, id, depth = 1, limit = 200, view = "" } = {}) {
      const data = await fetchJson(withTenantQs("/api/graph/context", tenant, {
        type: type || "",
        id: id || "",
        depth: String(depth),
        limit: String(limit),
        view: view || "",
      }));
      return data;
    },

    async githubClosesPreview(tenant, type, number) {
      return fetchJson(withTenantQs("/api/ontology/github-closes-preview", tenant, number ? { type, number } : { type }));
    },

    async githubActionReplay(tenant, action, condition) {
      return fetchJson(withTenantQs("/api/ontology/github-action-replay", tenant, { action, ...condition }));
    },

    async githubSchemaImpact(tenant, change) {
      return fetchJson(withTenantQs("/api/ontology/github-schema-impact", tenant, {
        relation: change.relation,
        candidate_name: change.candidate.name,
        domain: change.candidate.domain.join(","),
        range: change.candidate.range.join(","),
      }));
    },

    async domainPackActionTrial(tenant, action, type, relation, number, packId = "kubeblocks-github", snapshot = "") {
      const params = { action, type };
      if (relation) params.relation = relation;
      if (number) params.number = number;
      if (snapshot) params.snapshot = snapshot;
      const data = await fetchJson(withTenantQs(`/api/domain-packs/${encodeURIComponent(packId)}/actions/${encodeURIComponent(action)}/trial`, tenant, params));
      return data.result;
    },

    async domainPacks(tenant) {
      const data = await fetchJson(withTenantQs("/api/domain-packs", tenant));
      return data.packs || [];
    },

    async domainPack(tenant, packId) {
      const data = await fetchJson(withTenantQs(`/api/domain-packs/${encodeURIComponent(packId)}`, tenant));
      return data.pack || null;
    },

    async domainPackSchemaImpact(tenant, packId, relation, candidate) {
      return fetchJson(withTenantQs(`/api/domain-packs/${encodeURIComponent(packId)}/actions/${encodeURIComponent(relation)}/schema-impact`, tenant, {
        relation,
        candidate_name: candidate.name,
        domain: candidate.domain.join(","),
        range: candidate.range.join(","),
      }));
    },

    async domainPackConditionImpact(tenant, packId, action, condition) {
      return fetchJson(withTenantQs(`/api/domain-packs/${encodeURIComponent(packId)}/actions/${encodeURIComponent(action)}/condition-impact`, tenant, condition));
    },

    async domainPackImpactReviews(tenant, packId, candidateKind, candidateKey, candidateHash) {
      return fetchJson(withTenantQs(`/api/domain-packs/${encodeURIComponent(packId)}/replay-reviews`, tenant, {
        candidate_kind: candidateKind,
        candidate_key: candidateKey,
        candidate_hash: candidateHash,
      }));
    },

    async saveDomainPackImpactReview(tenant, packId, payload) {
      return fetchJson(`/api/domain-packs/${encodeURIComponent(packId)}/replay-reviews?tenant=${encodeURIComponent(tenant || "default")}`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    },

    async githubConditionPreview(tenant, type, relation, number) {
      const params = { type, relation };
      if (number) params.number = number;
      return fetchJson(withTenantQs("/api/ontology/github-condition-preview", tenant, params));
    },

    async ontologyModelGraph(tenant, { limit = 300 } = {}) {
      const data = await fetchJson(withTenantQs("/api/graph/ontology-model", tenant, {
        limit: String(limit),
      }));
      return data;
    },

    async graphLeidenCommunities(tenant, { limit = 300, resolution = 1.0 } = {}) {
      const data = await fetchJson(withTenantQs("/api/graph/leiden-communities", tenant, {
        limit: String(limit),
        resolution: String(resolution),
      }));
      return data;
    },

    async graphNodeDetail(tenant, nodeKey) {
      const data = await fetchJson(withTenantQs(`/api/graph/node/${encodeURIComponent(nodeKey)}`, tenant));
      return data.node || data;
    },

    async graphProposedElements(tenant, { runKey = "", limit = null, status = "pending", elementType = "", compact = false } = {}) {
      return await window.AL_API.knowledgeCandidates(tenant, { runKey, limit, status, elementType, compact });
    },

    async knowledgeCandidates(tenant, { runKey = "", limit = null, status = "pending", elementType = "", compact = false } = {}) {
      const qs = {};
      if (limit !== null && limit !== undefined && limit !== "") qs.limit = String(limit);
      if (runKey) qs.run_key = runKey;
      if (status) qs.status = status;
      if (elementType) qs.element_type = elementType;
      if (compact) qs.compact = "1";
      const data = await fetchJson(withTenantQs("/api/knowledge/candidates", tenant, qs));
      return data || { runs: [], elements: [] };
    },

    async agentRunsConsole(tenant, { limit = 20 } = {}) {
      const data = await fetchJson(withTenantQs("/api/agent-runs/console", tenant, { limit: String(limit) }));
      return data || { sessions: [], runs: [] };
    },

    async reviewGraphProposedElement(tenant, elementKey, action, body = {}) {
      return await window.AL_API.reviewKnowledgeCandidate(tenant, elementKey, action, body);
    },

    async reviewKnowledgeCandidate(tenant, elementKey, action, body = {}) {
      return await fetchJson(withTenantQs(
        `/api/knowledge/candidates/${encodeURIComponent(elementKey)}/${encodeURIComponent(action)}`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async reviewGraphProposedElementsBatch(tenant, elementKeys, action, body = {}) {
      return await window.AL_API.reviewKnowledgeCandidatesBatch(tenant, elementKeys, action, body);
    },

    async reviewKnowledgeCandidatesBatch(tenant, elementKeys, action, body = {}) {
      return await fetchJson(withTenantQs("/api/knowledge/candidates/batch-review", tenant), {
        method: "POST",
        body: JSON.stringify({ ...(body || {}), element_keys: elementKeys || [], action }),
      });
    },

    async continuousEnrichmentSessions(tenant) {
      const data = await fetchJson(withTenantQs("/api/enrichment/sessions", tenant));
      return data || { sessions: [] };
    },

    async runContinuousEnrichmentCycle(tenant, sessionKey, body = {}) {
      return await fetchJson(withTenantQs(
        `/api/enrichment/sessions/${encodeURIComponent(sessionKey)}/run-cycle`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async updateContinuousEnrichmentSession(tenant, sessionKey, action) {
      return await fetchJson(withTenantQs(
        `/api/enrichment/sessions/${encodeURIComponent(sessionKey)}/${encodeURIComponent(action)}`, tenant), {
        method: "POST",
        body: JSON.stringify({}),
      });
    },

    async configureContinuousEnrichmentSession(tenant, sessionKey, body = {}) {
      return await fetchJson(withTenantQs(
        `/api/enrichment/sessions/${encodeURIComponent(sessionKey)}/configure`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async instanceTypes(tenant, { includeDraft = false } = {}) {
      const data = await fetchJson(withTenantQs("/api/instances/types", tenant, {
        include_draft: includeDraft ? "1" : "0",
      }));
      return data.types || [];
    },

    async instanceSearch(tenant, type, q = "", limit = 25, { includeDraft = false } = {}) {
      const data = await fetchJson(withTenantQs("/api/instances/search", tenant, {
        type: type || "",
        q,
        limit: String(limit),
        include_draft: includeDraft ? "1" : "0",
      }));
      return data.instances || [];
    },

    async overview(tenant) {
      const data = await fetchJson(withTenantQs("/api/portal/overview", tenant));
      return data;
    },

    async reasoningTasks(tenant) {
      const data = await fetchJson(withTenantQs("/api/reasoning/tasks", tenant));
      const list =
        Array.isArray(data) ? data :
        Array.isArray(data?.tasks) ? data.tasks :
        Array.isArray(data?.items) ? data.items :
        Array.isArray(data?.questions) ? data.questions :
        Array.isArray(data?.results) ? data.results :
        [];
      return list.map(t => normalizeReasoningTask(t)).sort((a, b) => {
        const au = a.updated_at || a.created_at || "";
        const bu = b.updated_at || b.created_at || "";
        if (au !== bu) return au < bu ? 1 : -1;
        return (a.canonical_key || "").localeCompare(b.canonical_key || "");
      });
    },

    async reasoningTask(canonicalKey, tenant) {
      const data = await fetchJson(withTenantQs(
        `/api/reasoning/tasks/${encodeURIComponent(canonicalKey)}`, tenant));
      const task = data.task || data;
      return normalizeReasoningTask(task, {
        latest_run: data.latest_run || task.latest_run,
        findings: data.findings || [],
      });
    },

    async runReasoning(canonicalKey, tenant) {
      const data = await fetchJson(withTenantQs(
        `/api/reasoning/tasks/${encodeURIComponent(canonicalKey)}/run`, tenant),
        { method: "POST", body: JSON.stringify({}) });
      return data;
    },

    async submitQuestion(tenant, body) {
      const b = body || {};
      const scope = b.scope || {
        center_node: b.center_node,
        depth: b.depth,
        limit: b.limit,
      };
      if (b.nonce) scope.nonce = b.nonce;
      if (b.language) scope.language = b.language;
      const wrapped = { question: b.question, scope };
      const data = await fetchJson(withTenantQs("/api/reasoning/questions", tenant), {
        method: "POST",
        body: JSON.stringify(wrapped),
      });
      return normalizeReasoningTask(data.task || data, { findings: data.findings || [] });
    },

    async reviewFinding(canonicalKey, action, body, tenant) {
      const data = await fetchJson(withTenantQs(
        `/api/reasoning/findings/${encodeURIComponent(canonicalKey)}/${action}`, tenant),
        { method: "POST", body: JSON.stringify(body || {}) });
      return data;
    },

    async reasoningFindings(tenant, options) {
      const query = {};
      const opts = options || {};
      if (opts.status) query.status = opts.status;
      if (opts.context) query.context = opts.context;
      if (opts.limit) query.limit = opts.limit;
      ["finding_type", "source", "action_state", "freshness", "sort", "group", "min_confidence", "max_confidence", "min_value", "max_value"].forEach(key => {
        if (opts[key] != null && opts[key] !== "") query[key] = opts[key];
      });
      const data = await fetchJson(withTenantQs("/api/reasoning/findings", tenant, query));
      return data;
    },

    async createFindingAction(canonicalKey, body, tenant) {
      return await fetchJson(withTenantQs(
        `/api/reasoning/findings/${encodeURIComponent(canonicalKey)}/actions`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async updateFindingAction(actionKey, action, body, tenant) {
      return await fetchJson(withTenantQs(
        `/api/reasoning/finding-actions/${encodeURIComponent(actionKey)}/${action}`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async findingRevalidationQueue(tenant, options) {
      const query = {};
      const opts = options || {};
      if (opts.status) query.status = opts.status;
      if (opts.limit) query.limit = opts.limit;
      return await fetchJson(withTenantQs("/api/reasoning/findings/revalidation-queue", tenant, query));
    },

    async batchRevalidateFindings(tenant, body) {
      return await fetchJson(withTenantQs("/api/reasoning/findings/revalidation-batch", tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async createFindingChangeProposal(canonicalKey, body, tenant) {
      return await fetchJson(withTenantQs(
        `/api/reasoning/findings/${encodeURIComponent(canonicalKey)}/change-proposals`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async autopilotSessions(tenant, status) {
      const query = {};
      if (status) query.status = status;
      const data = await fetchJson(withTenantQs("/api/reasoning/autopilot/sessions", tenant, query));
      return Array.isArray(data?.sessions) ? data.sessions : [];
    },

    async autopilotSession(sessionKey, tenant) {
      return await fetchJson(withTenantQs(
        `/api/reasoning/autopilot/sessions/${encodeURIComponent(sessionKey)}`, tenant));
    },

    async createAutopilotSession(tenant, body) {
      return await fetchJson(withTenantQs("/api/reasoning/autopilot/sessions", tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async addAutopilotHypothesis(tenant, sessionKey, body) {
      return await fetchJson(withTenantQs(
        `/api/reasoning/autopilot/sessions/${encodeURIComponent(sessionKey)}/hypotheses`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async addAutopilotCandidateFinding(tenant, sessionKey, body) {
      return await fetchJson(withTenantQs(
        `/api/reasoning/autopilot/sessions/${encodeURIComponent(sessionKey)}/candidate-findings`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async reviewAutopilotCandidate(candidateKey, action, body, tenant) {
      return await fetchJson(withTenantQs(
        `/api/reasoning/autopilot/candidate-findings/${encodeURIComponent(candidateKey)}/${action}`, tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    async runCreditcardfraudAutopilotPlaybook(tenant, body) {
      return await fetchJson(withTenantQs("/api/reasoning/autopilot/playbooks/creditcardfraud/run", tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
    },

    // ---- task lifecycle (new API) ----
    // status filter: undefined | "active" | "completed" | "closed"
    async reasoningTasksFiltered(tenant, status) {
      const path = "/api/reasoning/tasks";
      const qs = new URLSearchParams({ tenant: tenant || "default" });
      if (status) qs.set("status", status);
      const data = await fetchJson(path + "?" + qs.toString());
      const list =
        Array.isArray(data) ? data :
        Array.isArray(data?.tasks) ? data.tasks :
        Array.isArray(data?.items) ? data.items :
        Array.isArray(data?.questions) ? data.questions :
        Array.isArray(data?.results) ? data.results :
        [];
      return list.map(t => normalizeReasoningTask(t)).sort((a, b) => {
        const au = a.updated_at || a.created_at || "";
        const bu = b.updated_at || b.created_at || "";
        if (au !== bu) return au < bu ? 1 : -1;
        return (a.canonical_key || "").localeCompare(b.canonical_key || "");
      });
    },

    async closeTask(taskKey, tenant) {
      const data = await fetchJson(withTenantQs(
        `/api/reasoning/tasks/${encodeURIComponent(taskKey)}/close`, tenant), {
        method: "POST",
        body: JSON.stringify({}),
      });
      return data;
    },

    async reopenTask(taskKey, tenant) {
      const data = await fetchJson(withTenantQs(
        `/api/reasoning/tasks/${encodeURIComponent(taskKey)}/reopen`, tenant), {
        method: "POST",
        body: JSON.stringify({}),
      });
      return data;
    },

    async bulkDeleteClosed(tenant) {
      const data = await fetchJson(withTenantQs("/api/reasoning/tasks/bulk-delete-closed", tenant), {
        method: "POST",
        body: JSON.stringify({}),
      });
      return data;
    },

    async deleteTask(taskKey, tenant) {
      const data = await fetchJson(withTenantQs(
        `/api/reasoning/tasks/${encodeURIComponent(taskKey)}/delete`, tenant), {
        method: "POST",
        body: JSON.stringify({}),
      });
      return data;
    },

    // body: { keys: [...] }  OR  { before: "2026-05-14" }
    async bulkCloseTasks(tenant, body) {
      const data = await fetchJson(withTenantQs(
        "/api/reasoning/tasks/bulk-close", tenant), {
        method: "POST",
        body: JSON.stringify(body || {}),
      });
      return data;
    },

    // legacy alias kept for any older callers
    async cancelTask(taskKey, tenant) {
      return await this.closeTask(taskKey, tenant);
    },

    // ---- SSE streaming run ----
    // POST /api/reasoning/tasks/{key}/run/stream — text/event-stream
    // callbacks: { onEvent(eventName, data), onError(err), onComplete(), onDiag(stage, info) }
    // onDiag is for surface-able transport events: "request_start", "response_headers",
    // "first_chunk", "parse_error" — so the UI can show what's happening before
    // application-level events start flowing.
    // returns: { close() } so caller can abort the stream
    runReasoningStream(taskKey, tenant, callbacks) {
      const cb = callbacks || {};
      const controller = new AbortController();
      const url = getBaseUrl()
        + `/api/reasoning/tasks/${encodeURIComponent(taskKey)}/run/stream`
        + `?${new URLSearchParams({ tenant: tenant || "default" }).toString()}`;

      (async () => {
        const t0 = performance.now();
        try {
          if (cb.onDiag) cb.onDiag("request_start", { url });
          let res;
          try {
            res = await fetch(url, {
              method: "POST",
              headers: {
                "Accept": "text/event-stream",
                "Content-Type": "application/json",
                "Cache-Control": "no-cache",
              },
              body: JSON.stringify({}),
              signal: controller.signal,
            });
          } catch (err) {
            throw normalizeFetchError(err, url, `/api/reasoning/tasks/${encodeURIComponent(taskKey)}/run/stream`);
          }
          if (cb.onDiag) cb.onDiag("response_headers", {
            status: res.status,
            statusText: res.statusText,
            contentType: res.headers.get("content-type"),
            elapsed_ms: Math.round(performance.now() - t0),
          });
          if (!res.ok || !res.body) {
            let detail = "";
            try {
              const body = await res.clone().json();
              detail = body.error || body.message || body.detail || "";
            } catch {}
            const msg = detail || `HTTP ${res.status} ${res.statusText}`;
            const err = new Error(`${msg} · /run/stream`);
            err.status = res.status;
            throw err;
          }
          // Some proxies / Cloudflare set buffering; warn if content-type isn't SSE
          const ct = res.headers.get("content-type") || "";
          if (!ct.includes("text/event-stream")) {
            // try to fall through anyway, but warn
            if (cb.onDiag) cb.onDiag("warning", { message: `Content-Type is "${ct}", expected text/event-stream — server may be buffering.` });
          }

          const reader = res.body.getReader();
          const decoder = new TextDecoder("utf-8");
          let buffer = "";
          let currentEvent = "message";
          let dataLines = [];
          let totalBytes = 0;
          let firstChunk = true;

          function flushEvent() {
            if (!dataLines.length) return;
            const raw = dataLines.join("\n");
            let parsed;
            try { parsed = JSON.parse(raw); }
            catch (e) {
              if (cb.onDiag) cb.onDiag("parse_error", { event: currentEvent, raw, error: e.message });
              parsed = raw;
            }
            if (cb.onEvent) cb.onEvent(currentEvent, parsed);
            currentEvent = "message";
            dataLines = [];
          }

          while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            if (firstChunk) {
              firstChunk = false;
              if (cb.onDiag) cb.onDiag("first_chunk", {
                bytes: value.length,
                elapsed_ms: Math.round(performance.now() - t0),
              });
            }
            totalBytes += value.length;
            buffer += decoder.decode(value, { stream: true });
            // SSE events separated by blank line; lines split on \n
            let lineEnd;
            while ((lineEnd = buffer.indexOf("\n")) !== -1) {
              const line = buffer.slice(0, lineEnd).replace(/\r$/, "");
              buffer = buffer.slice(lineEnd + 1);
              if (line === "") {
                flushEvent();
              } else if (line.startsWith(":")) {
                // SSE comment, ignore
              } else if (line.startsWith("event:")) {
                currentEvent = line.slice(6).trim();
              } else if (line.startsWith("data:")) {
                dataLines.push(line.slice(5).replace(/^ /, ""));
              }
            }
          }
          // any tail
          flushEvent();
          if (cb.onDiag) cb.onDiag("stream_closed", { totalBytes, elapsed_ms: Math.round(performance.now() - t0) });
          if (cb.onComplete) cb.onComplete();
        } catch (e) {
          if (e.name === "AbortError") {
            if (cb.onDiag) cb.onDiag("aborted", { elapsed_ms: Math.round(performance.now() - t0) });
            return;
          }
          if (cb.onDiag) cb.onDiag("error", {
            message: e.message || String(e),
            name: e.name,
            elapsed_ms: Math.round(performance.now() - t0),
          });
          if (cb.onError) cb.onError(e);
        }
      })();

      return { close: () => controller.abort() };
    },
  };

  window.AL_API = api;
})();
