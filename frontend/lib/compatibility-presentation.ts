import type { MatchItem } from "./contracts";

export type CompatibilityPresentation = {
  label: string;
  badgeClass: "badge-confirmed" | "badge-unknown" | "badge-not-specified";
  cardClass: "" | "result-card-unknown";
};

export type FunctionalPresentation = {
  label: string;
  className: "functional-confirmed" | "functional-review" | "functional-incompatible" | "functional-unassessed";
};

export function functionalPresentation(
  status: NonNullable<MatchItem["functional_status"]> = "not_assessed",
): FunctionalPresentation {
  if (status === "confirmed") return { label: "Функция подтверждена полями каталога", className: "functional-confirmed" };
  if (status === "review") return { label: "Требует инженерной проверки", className: "functional-review" };
  if (status === "incompatible") return { label: "Функциональное противоречие", className: "functional-incompatible" };
  return { label: "Функция отдельно не проверена", className: "functional-unassessed" };
}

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
