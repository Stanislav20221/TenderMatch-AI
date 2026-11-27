import type { ClassificationAnalysisResponse, EquipmentCategory } from "./contracts";

type CategoryLabels = Record<EquipmentCategory, string>;
type EquipmentTypes = Record<
  EquipmentCategory,
  { types: { value: string; label: string }[] }
>;

export function classificationSourceLabel(source: ClassificationAnalysisResponse["source"]): string {
  if (source === "agreement") return "Правила и LLM совпали";
  if (source === "unresolved") return "Нужно выбрать вручную";
  if (source === "llm") return "Few-shot LLM";
  return "Правила";
}

export function classificationValue(
  category: EquipmentCategory | null,
  equipmentType: string | null,
  outOfScope: boolean,
  labels: CategoryLabels,
  types: EquipmentTypes,
): string {
  if (outOfScope) return "Вне поддерживаемых категорий";
  if (!category) return "Не определено";
  const categoryLabel = labels[category] ?? category;
  const typeLabel = equipmentType
    ? types[category].types.find((item) => item.value === equipmentType)?.label ?? equipmentType
    : "Тип не определён";
  return `${categoryLabel} · ${typeLabel}`;
}
