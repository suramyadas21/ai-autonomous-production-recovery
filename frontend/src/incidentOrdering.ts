export type IncidentWithCreationTime = {
  created_at: string;
};

/** Format a zero-based list index as a one-based, minimum-three-digit serial. */
export function formatIncidentSerialNumber(index: number): string {
  return String(index + 1).padStart(3, "0");
}

/** Return a copy ordered by the actual creation timestamp, newest first. */
export function sortIncidentsNewestFirst<T extends IncidentWithCreationTime>(
  incidents: readonly T[],
): T[] {
  return [...incidents].sort((left, right) => {
    const leftTime = Date.parse(left.created_at);
    const rightTime = Date.parse(right.created_at);
    const safeLeftTime = Number.isFinite(leftTime) ? leftTime : Number.NEGATIVE_INFINITY;
    const safeRightTime = Number.isFinite(rightTime) ? rightTime : Number.NEGATIVE_INFINITY;
    return safeRightTime - safeLeftTime;
  });
}
