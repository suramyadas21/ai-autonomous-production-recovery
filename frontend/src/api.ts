export type IncidentPayload = {
  application_name: string;
  environment: string;
  error_type: string;
  error_message: string;
  source: string;
  evidence?: Record<string, unknown>;
};

export type CreateIncidentResponse = {
  incident_id: string;
  status: string;
  message: string;
  request_id: string;
  correlation_id: string;
};

export type InvestigationResult = {
  investigation_id: string;
  probable_root_cause: string;
  confidence: number | null;
  findings: string[];
  recommended_actions: string[];
  relevant_files: string[];
  potential_risks: string[];
  missing_information: string[];
  requires_human_review: boolean;
  request_id: string;
  correlation_id: string;
};

export type PatchResult = {
  patch_id: string;
  incident_id: string;
  investigation_id: string;
  patch_version: number;
  source_revision: string;
  generation_status: string;
  status: string;
  description: string | null;
  patch_diff: string | null;
  risk_level: string | null;
  request_id: string;
  correlation_id: string;
};

export type PatchDecision = "APPROVE" | "REJECT";

export type PatchValidationResult = {
  outcome: "PASSED" | "FAILED" | "ABANDONED" | "BLOCKED";
  validation_id: string | null;
  validation_status: string | null;
  patch_id: string;
  patch_version: number | null;
  source_revision: string | null;
  failure_category: string | null;
  test_results: Record<string, { passed?: boolean; evidence?: Record<string, unknown> }> | null;
  evidence: Record<string, unknown>;
  details: string | null;
  request_id: string;
  correlation_id: string;
};

export const DEMO_SAMPLE_SOURCE_REVISION = "demo-baseline-v1";

type ApiErrorBody = {
  detail?: string | { message?: string };
  message?: string;
  error?: { message?: string };
};

async function readResponse<T>(response: Response, fallback: string): Promise<T> {
  const body = await response.json().catch(() => ({})) as ApiErrorBody & T;
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : body.detail?.message;
    throw new Error(body.error?.message ?? body.message ?? detail ?? fallback);
  }
  return body as T;
}

export async function createIncident(
  payload: IncidentPayload,
  request: typeof fetch = fetch,
): Promise<CreateIncidentResponse> {
  const response = await request("/api/v1/incidents", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify(payload),
  });
  return readResponse<CreateIncidentResponse>(response, "Incident creation failed");
}

export async function startInvestigation(
  incidentId: string,
  request: typeof fetch = fetch,
  sourceRevision?: string,
): Promise<InvestigationResult> {
  const response = await request(`/api/v1/incidents/${incidentId}/investigations`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify(sourceRevision ? { source_revision: sourceRevision } : {}),
  });
  return readResponse<InvestigationResult>(response, "Investigation could not be started");
}

export async function generatePatch(
  incidentId: string,
  investigationId: string,
  request: typeof fetch = fetch,
): Promise<PatchResult> {
  const response = await request(`/api/v1/incidents/${incidentId}/patches`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: JSON.stringify({ investigation_id: investigationId }),
  });
  return readResponse<PatchResult>(response, "Patch generation failed");
}

export async function getPatch(
  incidentId: string,
  patchId: string,
  request: typeof fetch = fetch,
): Promise<PatchResult> {
  const response = await request(`/api/v1/incidents/${incidentId}/patches/${patchId}`);
  return readResponse<PatchResult>(response, "Patch retrieval failed");
}

export async function validatePatch(
  incidentId: string,
  patchId: string,
  request: typeof fetch = fetch,
): Promise<PatchValidationResult> {
  const response = await request(`/api/v1/incidents/${incidentId}/patches/${patchId}/validations`, {
    method: "POST",
    headers: { "Idempotency-Key": crypto.randomUUID() },
  });
  return readResponse<PatchValidationResult>(response, "Patch validation failed");
}

export async function decidePatch(
  incidentId: string,
  patchId: string,
  decision: PatchDecision,
  request: typeof fetch = fetch,
): Promise<PatchResult> {
  const response = await request(`/api/v1/incidents/${incidentId}/patches/${patchId}/approval`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision }),
  });
  return readResponse<PatchResult>(response, "Patch decision could not be recorded");
}
