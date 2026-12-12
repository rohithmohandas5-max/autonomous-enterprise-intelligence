// Validated categorical order (light mode). Assign by entity, never by rank.
export const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const OTHER = "#9aa0a6";
// Sequential blue ramp (light -> dark) for magnitude (heatmaps).
export const SEQ = ["#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced", "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e"];
export const STATUS = { good: "#0aac23", warning: "#fbb315", serious: "#f18a59", critical: "#dc3c3d" } as const;
export const AXIS = "#7a7a7a";
export const GRID = "#eceef1";
export const NEUTRAL = "#c3c8cf";

/** Stable colour for a named entity given the full, sorted member list (not the filtered one). */
export function colorFor(member: string, allMembers: string[]): string {
  const i = [...allMembers].sort().indexOf(member);
  return i >= 0 && i < SERIES.length ? SERIES[i] : OTHER;
}

export function seqColor(t: number): string {
  if (!Number.isFinite(t)) return "#f1f3f5";
  const i = Math.max(0, Math.min(SEQ.length - 1, Math.round(t * (SEQ.length - 1))));
  return SEQ[i];
}
