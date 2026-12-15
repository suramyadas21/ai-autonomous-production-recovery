import { describe, expect, it, vi } from "vitest";
import {
  createIncident,
  decidePatch,
  generatePatch,
  getPatch,
  startInvestigation,
  validatePatch,
} from "./api";

function response(body: unknown, ok = true): Response {
  return { ok, json: async () => body } as Response;
}

describe("dashboard API requests", () => {
  it("sends structured incident evidence and returns the created incident", async () => {
    const request = vi.fn<typeof fetch>().mockResolvedValue(response({
      incident_id: "incident-1",
      status: "CREATED",
      message: "Incident created successfully",
      request_id: "request-1",
      correlation_id: "correlation-1",
    }));
    const evidence = {
      component: "Dashboard",
      trigger: "null API response on initial render",
      affected_version: "1.0.0",
    };

    const result = await createIncident({
      application_name: "dashboard-react-app",
      environment: "staging",
      error_type: "rendering_failure",
      error_message: "React Dashboard component renders blank page when API data is null",
      source: "frontend",
      evidence,
    }, request);

    expect(request).toHaveBeenCalledWith("/api/v1/incidents", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        application_name: "dashboard-react-app",
        environment: "staging",
        error_type: "rendering_failure",
        error_message: "React Dashboard component renders blank page when API data is null",
        source: "frontend",
        evidence,
      }),
    }));
    expect(result.incident_id).toBe("incident-1");
  });

  it("returns investigation findings and reports useful API errors", async () => {
    const request = vi.fn<typeof fetch>().mockResolvedValueOnce(response({
      investigation_id: "investigation-1",
      probable_root_cause: "Null data is accessed without a guard",
      confidence: 0.85,
      findings: ["extractDashboardItems() accesses data.items"],
      recommended_actions: ["Guard null input"],
      relevant_files: ["src/lib/dashboard-data.mjs"],
      potential_risks: [],
      missing_information: [],
      requires_human_review: true,
      request_id: "request-1",
      correlation_id: "correlation-1",
    }));

    const result = await startInvestigation("incident-1", request);
    expect(request).toHaveBeenCalledWith(
      "/api/v1/incidents/incident-1/investigations",
      expect.objectContaining({ method: "POST", body: "{}" }),
    );
    expect(result.probable_root_cause).toContain("Null data");
    expect(result.requires_human_review).toBe(true);

    request.mockResolvedValueOnce(response({ detail: "Recovery Orchestrator is unavailable" }, false));
    await expect(startInvestigation("incident-1", request)).rejects.toThrow(
      "Recovery Orchestrator is unavailable",
    );
  });

  it("attaches the immutable sample revision to sample investigations", async () => {
    const request = vi.fn<typeof fetch>().mockResolvedValue(response({
      investigation_id: "investigation-2",
      source_revision: "demo-baseline-v1",
      probable_root_cause: "Known sample defect",
      confidence: 0.85,
      findings: [],
      recommended_actions: [],
      relevant_files: [],
      potential_risks: [],
      missing_information: [],
      requires_human_review: true,
      request_id: "request-2",
      correlation_id: "correlation-2",
    }));

    await startInvestigation("incident-2", request, "demo-baseline-v1");

    expect(JSON.parse(String(request.mock.calls[0][1]?.body))).toEqual({
      source_revision: "demo-baseline-v1",
    });
  });

  it("generates, retrieves, and validates the patch through Core API", async () => {
    const patch = {
      patch_id: "patch-1",
      incident_id: "incident-1",
      investigation_id: "investigation-1",
      patch_version: 1,
      source_revision: "demo-baseline-v1",
      generation_status: "COMPLETED",
      status: "AWAITING_APPROVAL",
      description: "Guard null dashboard data",
      patch_diff: "diff --git a/src/lib/dashboard-data.mjs b/src/lib/dashboard-data.mjs",
      risk_level: "LOW",
      request_id: "request-1",
      correlation_id: "correlation-1",
    };
    const validation = {
      outcome: "BLOCKED" as const,
      validation_id: null,
      validation_status: null,
      patch_id: "patch-1",
      patch_version: 1,
      source_revision: "demo-baseline-v1",
      failure_category: null,
      test_results: null,
      evidence: {},
      details: "Isolated validation environment is unavailable",
      request_id: "request-1",
      correlation_id: "correlation-1",
    };
    const request = vi.fn<typeof fetch>()
      .mockResolvedValueOnce(response(patch))
      .mockResolvedValueOnce(response(patch))
      .mockResolvedValueOnce(response(validation));

    const generated = await generatePatch("incident-1", "investigation-1", request);
    const retrieved = await getPatch("incident-1", generated.patch_id, request);
    const validated = await validatePatch("incident-1", retrieved.patch_id, request);

    expect(request.mock.calls.map(([url]) => url)).toEqual([
      "/api/v1/incidents/incident-1/patches",
      "/api/v1/incidents/incident-1/patches/patch-1",
      "/api/v1/incidents/incident-1/patches/patch-1/validations",
    ]);
    expect(JSON.parse(String(request.mock.calls[0][1]?.body))).toEqual({
      investigation_id: "investigation-1",
    });
    expect(retrieved.patch_diff).toContain("dashboard-data.mjs");
    expect(validated.outcome).toBe("BLOCKED");
    expect(validated.details).toContain("unavailable");
  });

  it.each(["PASSED", "FAILED", "ABANDONED", "BLOCKED"] as const)(
    "preserves the actual %s validation outcome",
    async (outcome) => {
      const result = {
        outcome,
        validation_id: null,
        validation_status: outcome === "PASSED" || outcome === "FAILED" ? outcome : null,
        patch_id: "patch-2",
        patch_version: 1,
        source_revision: "revision",
        failure_category: null,
        test_results: { unit: { passed: outcome === "PASSED" } },
        evidence: {},
        details: null,
        request_id: "request-1",
        correlation_id: "correlation-1",
      };
      const request = vi.fn<typeof fetch>().mockResolvedValue(response(result));
      await expect(validatePatch("incident-1", "patch-2", request)).resolves.toMatchObject({ outcome });
    },
  );

  it.each([
    ["APPROVE", "APPROVED"],
    ["REJECT", "REJECTED"],
  ] as const)("submits an explicit %s decision and returns %s", async (decision, status) => {
    const request = vi.fn<typeof fetch>().mockResolvedValue(response({
      patch_id: "patch-1",
      incident_id: "incident-1",
      investigation_id: "investigation-1",
      patch_version: 1,
      source_revision: "demo-baseline-v1",
      generation_status: "COMPLETED",
      status,
      description: "Patch",
      patch_diff: "diff",
      risk_level: "LOW",
      request_id: "request-1",
      correlation_id: "correlation-1",
    }));

    const result = await decidePatch("incident-1", "patch-1", decision, request);

    expect(request).toHaveBeenCalledWith(
      "/api/v1/incidents/incident-1/patches/patch-1/approval",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ decision }) }),
    );
    expect(result.status).toBe(status);
  });
});
