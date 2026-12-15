
import { Fragment, useCallback, useEffect, useState } from "react";
import {
  createIncident,
  decidePatch,
  DEMO_SAMPLE_SOURCE_REVISION,
  generatePatch,
  getPatch,
  startInvestigation,
  validatePatch,
  type InvestigationResult,
  type PatchResult,
  type PatchDecision,
  type PatchValidationResult,
} from "./api";
import { formatIncidentSerialNumber, sortIncidentsNewestFirst } from "./incidentOrdering";

type Incident = {
  incident_id: string;
  application_name: string;
  environment: string;
  error_type: string;
  status: string;
  created_at: string;
};

const initialForm = {
  application_name: "",
  environment: "production",
  error_type: "",
  error_message: "",
  source: "infrastructure",
  evidence_json: "",
};

const sampleScenario = {
  application_name: "dashboard-react-app",
  environment: "staging",
  error_type: "rendering_failure",
  error_message: "React Dashboard component renders blank page when API data is null",
  source: "frontend",
  evidence_json: JSON.stringify({
    component: "Dashboard",
    trigger: "null API response on initial render",
    affected_version: "1.0.0",
  }, null, 2),
};

export default function App() {
  const [health, setHealth] = useState("connecting...");
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [form, setForm] = useState(initialForm);
  const [loading, setLoading] = useState(false);
  const [listLoading, setListLoading] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [created, setCreated] = useState<{ incident_id: string; status: string; correlation_id: string } | null>(null);
  const [investigationResults, setInvestigationResults] = useState<Record<string, InvestigationResult>>({});
  const [investigationErrors, setInvestigationErrors] = useState<Record<string, string>>({});
  const [investigatingId, setInvestigatingId] = useState<string | null>(null);
  const [patches, setPatches] = useState<Record<string, PatchResult>>({});
  const [patchErrors, setPatchErrors] = useState<Record<string, string>>({});
  const [generatingPatchId, setGeneratingPatchId] = useState<string | null>(null);
  const [validations, setValidations] = useState<Record<string, PatchValidationResult>>({});
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});
  const [validatingPatchId, setValidatingPatchId] = useState<string | null>(null);
  const [decidingPatchId, setDecidingPatchId] = useState<string | null>(null);
  const [decisionErrors, setDecisionErrors] = useState<Record<string, string>>({});

  const loadIncidents = useCallback(async () => {
    setListLoading(true);
    try {
      const response = await fetch("/api/v1/incidents");
      if (!response.ok) throw new Error("Unable to load incidents");
      const data = await response.json();
      setIncidents(sortIncidentsNewestFirst(data.incidents ?? []));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Incident loading failed");
    } finally {
      setListLoading(false);
    }
  }, []);

  useEffect(() => {
    fetch("/api/v1/health")
      .then((response) => {
        if (!response.ok) throw new Error("Backend unavailable");
        return response.json();
      })
      .then((data) => setHealth(`${data.service}: ${data.status}`))
      .catch(() => setHealth("backend unavailable"));

    void loadIncidents();
  }, [loadIncidents]);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError("");
    setMessage("");
    setCreated(null);

    try {
      let evidence: Record<string, unknown> | undefined;
      if (form.evidence_json.trim()) {
        const parsed: unknown = JSON.parse(form.evidence_json);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          throw new Error("Evidence must be a JSON object, for example {\"component\": \"Dashboard\"}.");
        }
        evidence = parsed as Record<string, unknown>;
      }

      const data = await createIncident({
        application_name: form.application_name,
        environment: form.environment,
        error_type: form.error_type,
        error_message: form.error_message,
        source: form.source,
        ...(evidence ? { evidence } : {}),
      });
      setCreated(data);
      setMessage("Incident registered successfully.");
      setForm(initialForm);
      await loadIncidents();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong");
    } finally {
      setLoading(false);
    }
  }

  async function handleStartInvestigation(incidentId: string) {
    setInvestigatingId(incidentId);
    setInvestigationErrors((current) => ({ ...current, [incidentId]: "" }));
    try {
      const incident = incidents.find((item) => item.incident_id === incidentId);
      const sourceRevision = incident?.application_name === "dashboard-react-app"
        ? DEMO_SAMPLE_SOURCE_REVISION
        : undefined;
      const data = await startInvestigation(incidentId, fetch, sourceRevision);
      setInvestigationResults((current) => ({ ...current, [incidentId]: data }));
    } catch (err) {
      setInvestigationErrors((current) => ({
        ...current,
        [incidentId]: err instanceof Error ? err.message : "Investigation failed",
      }));
    } finally {
      setInvestigatingId(null);
    }
  }

  async function handleGeneratePatch(incidentId: string) {
    const investigation = investigationResults[incidentId];
    if (!investigation) return;
    setGeneratingPatchId(incidentId);
    setPatchErrors((current) => ({ ...current, [incidentId]: "" }));
    setValidationErrors((current) => ({ ...current, [incidentId]: "" }));
    setValidations((current) => {
      const next = { ...current };
      delete next[incidentId];
      return next;
    });
    try {
      const generated = await generatePatch(incidentId, investigation.investigation_id);
      if (generated.incident_id !== incidentId || generated.investigation_id !== investigation.investigation_id) {
        throw new Error("Patch response did not match this incident and investigation.");
      }
      const patch = await getPatch(incidentId, generated.patch_id);
      if (patch.incident_id !== incidentId || patch.investigation_id !== investigation.investigation_id) {
        throw new Error("Retrieved patch did not match this incident and investigation.");
      }
      setPatches((current) => ({ ...current, [incidentId]: patch }));
    } catch (err) {
      setPatchErrors((current) => ({
        ...current,
        [incidentId]: err instanceof Error ? err.message : "Patch generation or retrieval failed",
      }));
    } finally {
      setGeneratingPatchId(null);
    }
  }

  async function handleValidatePatch(incidentId: string, patchId: string) {
    setValidatingPatchId(patchId);
    setValidationErrors((current) => ({ ...current, [incidentId]: "" }));
    try {
      const result = await validatePatch(incidentId, patchId);
      if (result.patch_id !== patchId) {
        throw new Error("Validation response did not match the selected patch.");
      }
      setValidations((current) => ({ ...current, [incidentId]: result }));
      if (result.outcome === "PASSED") {
        try {
          const refreshed = await getPatch(incidentId, patchId);
          setPatches((current) => ({ ...current, [incidentId]: refreshed }));
        } catch {
          // Keep the actual validation result visible if patch status refresh fails.
        }
      }
    } catch (err) {
      setValidationErrors((current) => ({
        ...current,
        [incidentId]: err instanceof Error ? err.message : "Patch validation failed",
      }));
    } finally {
      setValidatingPatchId(null);
    }
  }

  async function handlePatchDecision(incidentId: string, patch: PatchResult, decision: PatchDecision) {
    if (decision === "APPROVE" && patch.status !== "VALIDATED") return;
    if (decision === "REJECT" && !["AWAITING_APPROVAL", "VALIDATED", "PROPOSED"].includes(patch.status)) return;
    setDecidingPatchId(patch.patch_id);
    setDecisionErrors((current) => ({ ...current, [incidentId]: "" }));
    try {
      const result = await decidePatch(incidentId, patch.patch_id, decision);
      if (result.incident_id !== incidentId || result.patch_id !== patch.patch_id) {
        throw new Error("Decision response did not match the selected patch.");
      }
      setPatches((current) => ({ ...current, [incidentId]: result }));
    } catch (err) {
      setDecisionErrors((current) => ({
        ...current,
        [incidentId]: err instanceof Error ? err.message : "Patch decision failed",
      }));
    } finally {
      setDecidingPatchId(null);
    }
  }

  return (
    <main style={{ maxWidth: 1100, margin: "40px auto", padding: 24, fontFamily: "Arial, sans-serif" }}>
      <h1>AI Autonomous Production Recovery</h1>
      <p>
        Backend status:{" "}
        <strong style={{ color: health.includes("healthy") ? "green" : "darkorange" }}>
          {health}
        </strong>
      </p>

      <section style={{ marginTop: 32, padding: 24, border: "1px solid #ddd", borderRadius: 10 }}>
        <h2>Register New Incident</h2>
        <p>Recovery mode: <strong>Human-Approved</strong></p>
        <button type="button" onClick={() => { setForm(sampleScenario); setError(""); setMessage(""); }}>
          Load sample scenario: React Dashboard Blank Page
        </button>
        <form onSubmit={handleSubmit}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 16 }}>
            <label>
              Application name *
              <input required maxLength={255} value={form.application_name}
                onChange={(e) => setForm({ ...form, application_name: e.target.value })}
                style={inputStyle} />
            </label>

            <label>
              Environment *
              <select value={form.environment}
                onChange={(e) => setForm({ ...form, environment: e.target.value })}
                style={inputStyle}>
                <option value="production">Production</option>
                <option value="staging">Staging</option>
                <option value="development">Development</option>
              </select>
            </label>

            <label>
              Error type *
              <input required maxLength={255} value={form.error_type}
                onChange={(e) => setForm({ ...form, error_type: e.target.value })}
                style={inputStyle} />
            </label>

            <label>
              Source *
              <input required maxLength={50} value={form.source}
                onChange={(e) => setForm({ ...form, source: e.target.value })}
                style={inputStyle} />
            </label>
          </div>

          <label style={{ display: "block", marginTop: 16 }}>
            Error message *
            <textarea required value={form.error_message}
              onChange={(e) => setForm({ ...form, error_message: e.target.value })}
              rows={4} style={{ ...inputStyle, resize: "vertical" }} />
          </label>

          <label style={{ display: "block", marginTop: 16 }}>
            Structured evidence (JSON object, optional)
            <textarea aria-label="Structured evidence (JSON object, optional)" value={form.evidence_json}
              onChange={(e) => setForm({ ...form, evidence_json: e.target.value })}
              rows={5} placeholder={'{\n  "component": "Dashboard"\n}'}
              style={{ ...inputStyle, resize: "vertical", fontFamily: "monospace" }} />
          </label>

          <button type="submit" disabled={loading}
            style={{ marginTop: 16, padding: "12px 22px", background: "#155eef", color: "white", border: 0, borderRadius: 6, cursor: "pointer" }}>
            {loading ? "Registering..." : "Register Incident"}
          </button>
        </form>

        {message && <p style={{ color: "green" }}>{message}</p>}
        {error && <p style={{ color: "crimson" }}>{error}</p>}

        {created && (
          <div style={{ background: "#f0f7ff", padding: 16, borderRadius: 8 }}>
            <strong>Incident created</strong>
            <p>Incident ID: {created.incident_id}</p>
            <p>Status: {created.status}</p>
            <p>Correlation ID: {created.correlation_id}</p>
          </div>
        )}
      </section>

      <section style={{ marginTop: 32 }}>
        <h2>Incidents</h2>
        <button onClick={() => void loadIncidents()} disabled={listLoading}>
          {listLoading ? "Refreshing..." : "Refresh incidents"}
        </button>

        {incidents.length === 0 && !listLoading ? (
          <p>No incidents registered yet.</p>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", marginTop: 16 }}>
              <thead>
                <tr>
                  {["Serial No.", "Incident ID", "Application", "Environment", "Error type", "Status", "Created", "Investigation"].map((heading) => (
                    <th key={heading} style={cellStyle}>{heading}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {incidents.map((incident, index) => (
                  <Fragment key={incident.incident_id}>
                  <tr>
                    <td style={cellStyle}>{formatIncidentSerialNumber(index)}</td>
                    <td style={cellStyle}>{incident.incident_id}</td>
                    <td style={cellStyle}>{incident.application_name}</td>
                    <td style={cellStyle}>{incident.environment}</td>
                    <td style={cellStyle}>{incident.error_type}</td>
                    <td style={cellStyle}>{incident.status}</td>
                    <td style={cellStyle}>{new Date(incident.created_at).toLocaleString()}</td>
                    <td style={cellStyle}>
                      <button
                        onClick={() => void handleStartInvestigation(incident.incident_id)}
                        disabled={investigatingId !== null}
                      >
                        {investigatingId === incident.incident_id ? "Investigating..." : "Start Investigation"}
                      </button>
                    </td>
                  </tr>
                  <tr>
                    <td colSpan={8} style={{ ...cellStyle, textAlign: "left" }}>
                      {investigationErrors[incident.incident_id] && (
                        <p role="alert" style={{ color: "crimson" }}>{investigationErrors[incident.incident_id]}</p>
                      )}
                      {investigatingId === incident.incident_id && (
                        <p role="status">Investigation is running. Waiting for fixture-backed findings...</p>
                      )}
                      {investigationResults[incident.incident_id] && (
                        <div>
                          <h3>Investigation findings</h3>
                          <strong>Investigation result</strong>
                          <p>Probable root cause: {investigationResults[incident.incident_id].probable_root_cause}</p>
                          <p>Confidence: {formatConfidence(investigationResults[incident.incident_id].confidence)}</p>
                          <p>Findings: {investigationResults[incident.incident_id].findings.join("; ") || "None"}</p>
                          <p>Recommended actions: {investigationResults[incident.incident_id].recommended_actions.join("; ") || "None"}</p>
                          <p>Relevant files: {investigationResults[incident.incident_id].relevant_files.join(", ") || "None"}</p>
                          <p>Potential risks: {investigationResults[incident.incident_id].potential_risks.join("; ") || "None"}</p>
                          <p>Missing information: {investigationResults[incident.incident_id].missing_information.join("; ") || "None reported"}</p>
                          <p>Investigation finding — human review: {investigationResults[incident.incident_id].requires_human_review ? "Required" : "Not flagged"}. This finding does not grant approval; explicit operator approval remains mandatory before any patch execution.</p>
                          <section aria-label="CLI recovery handoff" style={{ marginTop: 16, padding: 12, background: "#fff8e1", borderRadius: 6 }}>
                            <strong>Continue in the terminal for operator approval and isolated recovery</strong>
                            <p>Copy and run this command from the project root. It reuses this incident and investigation; it does not create duplicates.</p>
                            <code style={{ display: "block", overflowWrap: "anywhere" }}>
                              .venv\Scripts\python.exe demo\run_sme_demo.py --incident-id {incident.incident_id} --investigation-id {investigationResults[incident.incident_id].investigation_id}
                            </code>
                          </section>
                          <small>Request: {investigationResults[incident.incident_id].request_id} · Correlation: {investigationResults[incident.incident_id].correlation_id}</small>
                          <section aria-label="Patch generation and review" style={{ marginTop: 20, padding: 16, background: "#f7f9fc", borderRadius: 8 }}>
                            <h3>Patch generation and review</h3>
                            <p>Generate a proposal from the trusted React sample source, then review the returned diff and risk. No patch is applied in this phase.</p>
                            <button
                              onClick={() => void handleGeneratePatch(incident.incident_id)}
                              disabled={!investigationResults[incident.incident_id] || generatingPatchId !== null}
                            >
                              {generatingPatchId === incident.incident_id ? "Generating and retrieving patch..." : "Generate Patch"}
                            </button>
                            {patchErrors[incident.incident_id] && <p role="alert" style={{ color: "crimson" }}>{patchErrors[incident.incident_id]}</p>}
                            {patches[incident.incident_id] && (
                              <div>
                                <h4>Generated patch</h4>
                                <p>Generation status: <strong>{patches[incident.incident_id].generation_status}</strong></p>
                                <p>Patch status: <strong>{formatPatchApprovalStatus(patches[incident.incident_id].status)}</strong></p>
                                <p>Patch version: {patches[incident.incident_id].patch_version}</p>
                                <p>Description: {patches[incident.incident_id].description || "Not provided"}</p>
                                <p>Risk level: <strong>{patches[incident.incident_id].risk_level || "Not classified"}</strong></p>
                                <p>Affected file(s): {extractPatchPaths(patches[incident.incident_id].patch_diff || "").join(", ") || "Not identified in diff"}</p>
                                <h4>Unified diff</h4>
                                <pre style={{ whiteSpace: "pre-wrap", overflowX: "auto", padding: 12, background: "#101828", color: "#f2f4f7", borderRadius: 6 }}>
                                  {patches[incident.incident_id].patch_diff || "No diff returned by patch service."}
                                </pre>
                                <h4>Patch validation</h4>
                                <button
                                  onClick={() => void handleValidatePatch(incident.incident_id, patches[incident.incident_id].patch_id)}
                                  disabled={!patches[incident.incident_id].patch_diff || validatingPatchId !== null}
                                >
                                  {validatingPatchId === patches[incident.incident_id].patch_id ? "Validating..." : "Validate Patch"}
                                </button>
                                {validationErrors[incident.incident_id] && <p role="alert" style={{ color: "crimson" }}>{validationErrors[incident.incident_id]}</p>}
                                {validations[incident.incident_id] && (
                                  <div role="status">
                                    <p>Actual validation outcome: <strong>{validations[incident.incident_id].outcome}</strong></p>
                                    {validations[incident.incident_id].details && <p>{validations[incident.incident_id].details}</p>}
                                    {validations[incident.incident_id].test_results && (
                                      <ul>
                                        {Object.entries(validations[incident.incident_id].test_results ?? {}).map(([name, result]) => (
                                          <li key={name}>{name}: {result.passed === true ? "PASSED" : result.passed === false ? "FAILED" : "Not recorded"}</li>
                                        ))}
                                      </ul>
                                    )}
                                    <p>Validation status: {validations[incident.incident_id].validation_status || "No persisted validation run"}</p>
                                  </div>
                                )}
                                <h4>Operator decision</h4>
                                <p>Approval requires successful validation and an authenticated operator action. Rejection is also explicit. Loading or refreshing this page never submits a decision.</p>
                                {decisionErrors[incident.incident_id] && <p role="alert" style={{ color: "crimson" }}>{decisionErrors[incident.incident_id]}</p>}
                                {["AWAITING_APPROVAL", "VALIDATED", "PROPOSED"].includes(patches[incident.incident_id].status) ? (
                                  <div>
                                    {patches[incident.incident_id].status === "VALIDATED" && <button
                                      onClick={() => void handlePatchDecision(incident.incident_id, patches[incident.incident_id], "APPROVE")}
                                      disabled={decidingPatchId !== null}
                                    >
                                      {decidingPatchId === patches[incident.incident_id].patch_id ? "Recording decision..." : "Approve patch"}
                                    </button>}{" "}
                                    <button
                                      onClick={() => void handlePatchDecision(incident.incident_id, patches[incident.incident_id], "REJECT")}
                                      disabled={decidingPatchId !== null}
                                    >Reject patch</button>
                                  </div>
                                ) : (
                                  <p role="status">Decision recorded: {formatPatchApprovalStatus(patches[incident.incident_id].status)}</p>
                                )}
                              </div>
                            )}
                            <p><strong>Execution remains unavailable in the dashboard.</strong> Approval alone does not apply a patch; the existing CLI execution flow remains separate.</p>
                          </section>
                        </div>
                      )}
                    </td>
                  </tr>
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}

const inputStyle: React.CSSProperties = {
  display: "block",
  width: "100%",
  boxSizing: "border-box",
  marginTop: 6,
  padding: 10,
  border: "1px solid #bbb",
  borderRadius: 5,
};

const cellStyle: React.CSSProperties = {
  padding: 10,
  textAlign: "left",
  borderBottom: "1px solid #ddd",
};

function formatConfidence(confidence: number | null): string {
  return confidence === null ? "not provided" : `${Math.round(confidence * 100)}%`;
}

function formatPatchApprovalStatus(status: string): string {
  if (status === "APPROVED") return "APPROVED";
  if (status === "REJECTED") return "REJECTED — execution blocked";
  if (status === "VALIDATED") return "VALIDATED — AWAITING OPERATOR APPROVAL";
  if (["AWAITING_APPROVAL", "PROPOSED"].includes(status)) return "AWAITING VALIDATION AND OPERATOR APPROVAL";
  return status;
}

function extractPatchPaths(diff: string): string[] {
  return [...diff.matchAll(/^diff --git a\/.+ b\/(.+)$/gm)].map((match) => match[1]);
}
