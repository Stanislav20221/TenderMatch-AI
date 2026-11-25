import type { MatchItem } from "./contracts";

export type CompatibilityPresentation = {
  label: string;
  badgeClass: "badge-confirmed" | "badge-unknown" | "badge-not-specified";
  cardClass: "" | "result-card-unknown";
};

export function compatibilityPresentation(
  status: MatchItem["compatibility_status"],
): CompatibilityPresentation {
  if (status === "unknown") {
    return {
      label: "Недостаточно данных",
      badgeClass: "badge-unknown",
      cardClass: "result-card-unknown",
    };
  }
  if (status === "not_specified") {
    return {
      label: "Ограничения не заданы",
      badgeClass: "badge-not-specified",
      cardClass: "",
    };
  }
  return {
    label: "Требования подтверждены",
    badgeClass: "badge-confirmed",
    cardClass: "",
  };
}
