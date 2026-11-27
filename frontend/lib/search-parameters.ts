import type { EquipmentCategory, MatchRequest, RequirementOperator, SpecificationRequirement } from "./contracts";

export const INITIAL_SEARCH_CATEGORY: EquipmentCategory | null = null;
export const NO_CATEGORY_OPTION_LABEL = "Не определена — поиск по всем категориям";

export type CategorySelectionOrigin = "unselected" | "manual" | "classification";

export function categoryFilterStatus(
  category: EquipmentCategory | null,
  origin: CategorySelectionOrigin,
  labels: Record<EquipmentCategory, string>,
): string {
  if (category === null) return NO_CATEGORY_OPTION_LABEL;
  const label = labels[category] ?? category;
  if (origin === "classification") {
    return `Категория «${label}» предложена анализатором и подтверждена пользователем.`;
  }
  if (origin === "manual") {
    return `Категория «${label}» выбрана вручную и применяется как фильтр.`;
  }
  return `Поиск ограничен категорией «${label}».`;
}

export function makeMatchRequest(
  query: string,
  category: EquipmentCategory | null,
  equipmentType: string,
  requirements: Record<string, SpecificationRequirement>,
  exact: boolean,
): MatchRequest | null {
  const normalizedQuery = query.trim();
  if (!normalizedQuery) return null;
  return {
    query: normalizedQuery,
    category,
    ...(category && equipmentType ? { equipment_type: equipmentType } : {}),
    requirements: category ? requirements : {},
    top_k: 5,
    exact,
  };
}

export type RequirementField = {
  key: string;
  label: string;
  type: "number" | "integer" | "text";
  unit: string | null;
  operator: RequirementOperator;
};

export const sensorRangeUnits: Record<string, string> = {
  pressure: "bar",
  level: "m",
  temperature: "°C",
  moisture: "%",
};

const apiUnits: Record<EquipmentCategory, Record<string, string | null>> = {
  pump: { flow: "m3/h", head: "m", voltage: "V", purpose: null, medium: null },
  valve: { nominal_diameter: "mm", pressure_class: "bar", body_material: null, valve_design: null, connection: null },
  flow_meter: { measuring_range: "m3/h", nominal_diameter: "mm", accuracy: "%", medium: null, output_signal: null },
  sensor: { measured_parameter: null, range_min: null, range_max: null, supply_voltage: "V", output_signal: null, ip_rating: null },
  control_cabinet: { rated_voltage: "V", rated_current: "A", motor_count: "units", protection_rating: null, control_mode: null },
};

export function matchRequestFingerprint(request: MatchRequest): string {
  return JSON.stringify(request);
}

export function isSearchResultCurrent(resultFingerprint: string | null, currentFingerprint: string | null): boolean {
  return resultFingerprint !== null && resultFingerprint === currentFingerprint;
}

export function makeRequirements(
  values: Record<string, string>,
  fields: RequirementField[],
  category: EquipmentCategory | null,
  equipmentType: string,
  operators: Record<string, RequirementOperator> = {},
  upperValues: Record<string, string> = {},
): Record<string, SpecificationRequirement> {
  const requirements: Record<string, SpecificationRequirement> = {};
  if (category === null) return requirements;
  for (const field of fields) {
    const raw = values[field.key]?.trim();
    if (!raw) continue;
    const value = field.type === "text" ? raw : Number(raw);
    if (typeof value === "number" && !Number.isFinite(value)) continue;
    if (field.type === "integer" && typeof value === "number" && !Number.isInteger(value)) continue;
    const operator = field.type === "text" ? "eq" : operators[field.key] ?? field.operator;
    const upperValue = operator === "between" ? Number(upperValues[field.key]) : undefined;
    if (operator === "between" && (!Number.isFinite(upperValue) || (upperValue as number) < (value as number))) continue;
    if (operator === "between" && field.type === "integer" && !Number.isInteger(upperValue)) continue;
    requirements[field.key] = {
      type: field.type,
      unit: (field.key === "range_max" || field.key === "range_min") && category === "sensor"
        ? sensorRangeUnits[equipmentType] ?? null
        : apiUnits[category][field.key],
      operator,
      value,
      ...(operator === "between" ? { upper_value: upperValue } : {}),
    };
  }
  return requirements;
}
