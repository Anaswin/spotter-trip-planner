export const RISK_LEVELS = [
  { id: "low", label: "Low", color: "#3dd68c", score: 1 },
  { id: "moderate", label: "Moderate", color: "#e4c15a", score: 2 },
  { id: "high", label: "High", color: "#f08a3c", score: 3 },
  { id: "severe", label: "Severe", color: "#ef5350", score: 4 },
  { id: "no_travel", label: "No travel", color: "#c77dff", score: 5 },
];

export const RISK_BY_ID = Object.fromEntries(RISK_LEVELS.map((level) => [level.id, level]));

export function riskColor(id) {
  return RISK_BY_ID[id]?.color || "#8ea0b3";
}

export function riskLabel(id) {
  return RISK_BY_ID[id]?.label || id;
}
