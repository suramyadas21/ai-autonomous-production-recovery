import { describe, expect, it } from "vitest";
import { formatIncidentSerialNumber, sortIncidentsNewestFirst } from "./incidentOrdering";

describe("sortIncidentsNewestFirst", () => {
  it("orders incidents by their creation timestamp without mutating the input", () => {
    const incidents = [
      { incident_id: "old", created_at: "2026-12-03T16:41:40.077932" },
      { incident_id: "new", created_at: "2026-12-15T11:14:58.715403" },
      { incident_id: "middle", created_at: "2026-12-09T10:35:25.933303" },
    ];

    const ordered = sortIncidentsNewestFirst(incidents);

    expect(ordered.map((incident) => incident.incident_id)).toEqual([
      "new",
      "middle",
      "old",
    ]);
    expect(incidents.map((incident) => incident.incident_id)).toEqual([
      "old",
      "new",
      "middle",
    ]);
  });

  it("numbers the newest incident 001 and recalculates serials after refresh", () => {
    const incidents = [
      { incident_id: "old", created_at: "2026-12-03T16:41:40.077932" },
      { incident_id: "new", created_at: "2026-12-15T11:14:58.715403" },
      { incident_id: "middle", created_at: "2026-12-09T10:35:25.933303" },
    ];
    const ordered = sortIncidentsNewestFirst(incidents);
    const numbered = ordered.map((incident, index) => ({
      incident_id: incident.incident_id,
      serial: formatIncidentSerialNumber(index),
    }));
    expect(numbered).toEqual([
      { incident_id: "new", serial: "001" },
      { incident_id: "middle", serial: "002" },
      { incident_id: "old", serial: "003" },
    ]);

    const refreshed = sortIncidentsNewestFirst([
      ...incidents,
      { incident_id: "newly-created", created_at: "2026-12-16T00:00:00.000000" },
    ]);
    expect(refreshed.map((incident, index) => ({
      incident_id: incident.incident_id,
      serial: formatIncidentSerialNumber(index),
    }))).toEqual([
      { incident_id: "newly-created", serial: "001" },
      { incident_id: "new", serial: "002" },
      { incident_id: "middle", serial: "003" },
      { incident_id: "old", serial: "004" },
    ]);
  });
});
