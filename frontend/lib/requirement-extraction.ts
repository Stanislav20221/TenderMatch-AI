import { apiRequest } from "./api.ts";
import type {
  EquipmentCategory,
  RequirementOperator,
  RequirementsExtractionResponse,
  ClassificationAnalysisResponse,
  ClassificationMode,
} from "./contracts";

export type ExtractionDraftItem = {
  id: string;
  field: string;
  type: "number" | "integer" | "text";
  value: string;
  upperValue: string;
  unit: string | null;
  sourceUnit: string | null;
  unitCompatible: boolean;
  operator: RequirementOperator | "";
  confidence: number;
  unambiguous: boolean;
  sourceText: string;
  clarification: string | null;
  selected: boolean;
  replaceExisting: boolean;
};

export type RequirementFormSnapshot = {
  values: Record<string, string>;
  operators: Record<string, RequirementOperator>;
  upperValues: Record<string, string>;
};

export type ApplyDraftResult = RequirementFormSnapshot & {
  appliedFields: string[];
  skippedFields: string[];
};

export type EquipmentSelectionSnapshot = {
  category: EquipmentCategory | null;
  equipmentType: string;
  categoryManuallySelected: boolean;
  typeManuallySelected: boolean;
  hasExistingRequirements: boolean;
  hasTypeDependentRequirements: boolean;
};

export type EquipmentSelectionDraft = {
  category: EquipmentCategory | null;
  equipmentType: string | null;
  applyCategory: boolean;
  applyType: boolean;
  replaceCategory: boolean;
  replaceType: boolean;
  replaceRequirements: boolean;
};

export type EquipmentSelectionResult = EquipmentSelectionSnapshot & {
  appliedFields: string[];
  skippedFields: string[];
};

export function manuallySelectEquipmentCategory(
  current: EquipmentSelectionSnapshot,
  category: EquipmentCategory | null,
): EquipmentSelectionSnapshot {
  if (current.category === category) {
    return { ...current, categoryManuallySelected: true };
  }
  return {
    ...current,
    category,
    equipmentType: "",
    categoryManuallySelected: true,
    typeManuallySelected: false,
  };
}

export function canApplyExtractedRequirements(
  extractedCategory: EquipmentCategory | null,
  selectedCategory: EquipmentCategory | null,
): boolean {
  return selectedCategory !== null && extractedCategory === selectedCategory;
}

export function equipmentTypeLabel(
  equipmentType: string | null,
  options: { value: string; label: string }[],
): string {
  if (!equipmentType) return "Любой тип";
  return options.find((option) => option.value === equipmentType)?.label ?? equipmentType;
}

export function requestRequirementExtraction(query: string) {
  return apiRequest<RequirementsExtractionResponse>("/api/requirements/extract", {
    method: "POST",
    body: JSON.stringify({ text: query.trim() }),
  });
}

export function makeClassificationPayload(
  query: string,
  mode: ClassificationMode,
  explicitlyConfirmedPaidCall: boolean,
) {
  const paidMode = mode === "llm" || mode === "hybrid";
  if (paidMode && !explicitlyConfirmedPaidCall) {
    throw new Error("Explicit confirmation is required for a paid LLM request.");
  }
  return {
    text: query.trim(),
    mode,
    allow_paid_api_call: paidMode && explicitlyConfirmedPaidCall,
  } as const;
}

export function requestClassification(
  query: string,
  mode: ClassificationMode,
  explicitlyConfirmedPaidCall: boolean,
) {
  const payload = makeClassificationPayload(query, mode, explicitlyConfirmedPaidCall);
  return apiRequest<ClassificationAnalysisResponse>("/api/classification/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function applyEquipmentSelection(
  current: EquipmentSelectionSnapshot,
  draft: EquipmentSelectionDraft,
  allowedTypes: Record<EquipmentCategory, string[]>,
  explicitlyConfirmed: boolean,
): EquipmentSelectionResult {
  const result: EquipmentSelectionResult = {
    ...current,
    appliedFields: [],
    skippedFields: [],
  };
  if (!explicitlyConfirmed) return result;

  let proposedCategory = current.category;
  if (draft.applyCategory && draft.category) {
    const conflictingManualCategory = current.categoryManuallySelected
      && current.category !== draft.category
      && !draft.replaceCategory;
    const replacingManualTypeWithoutConfirmation = current.typeManuallySelected
      && Boolean(current.equipmentType)
      && draft.category !== current.category
      && !draft.replaceType;
    const clearingExistingRequirementsWithoutConfirmation = current.hasExistingRequirements
      && draft.category !== current.category
      && !draft.replaceRequirements;
    if (conflictingManualCategory || replacingManualTypeWithoutConfirmation || clearingExistingRequirementsWithoutConfirmation) {
      result.skippedFields.push("category");
    } else {
      proposedCategory = draft.category;
      result.category = draft.category;
      result.appliedFields.push("category");
      if (proposedCategory !== current.category) result.equipmentType = "";
    }
  }

  if (draft.applyType && draft.equipmentType) {
    const validForCategory = proposedCategory !== null
      && (allowedTypes[proposedCategory]?.includes(draft.equipmentType) ?? false);
    const conflictingManualType = current.typeManuallySelected
      && current.equipmentType !== draft.equipmentType
      && !draft.replaceType;
    const clearingTypeDependentRequirementsWithoutConfirmation = current.hasTypeDependentRequirements
      && current.category === "sensor"
      && current.equipmentType !== draft.equipmentType
      && !draft.replaceRequirements;
    if (!validForCategory || conflictingManualType || clearingTypeDependentRequirementsWithoutConfirmation) {
      result.skippedFields.push("equipment_type");
    } else {
      result.equipmentType = draft.equipmentType;
      result.appliedFields.push("equipment_type");
    }
  }

  if (result.category !== current.category) {
    result.categoryManuallySelected = true;
  }
  if (result.equipmentType !== current.equipmentType) {
    result.typeManuallySelected = true;
  }
  return result;
}

/** Only merges a reviewed draft after the explicit Apply action. */
export function applyRequirementDraft(
  current: RequirementFormSnapshot,
  draft: ExtractionDraftItem[],
  explicitlyConfirmed: boolean,
): ApplyDraftResult {
  const result: ApplyDraftResult = {
    values: { ...current.values },
    operators: { ...current.operators },
    upperValues: { ...current.upperValues },
    appliedFields: [],
    skippedFields: [],
  };
  if (!explicitlyConfirmed) return result;

  for (const item of draft) {
    if (!item.selected) continue;
    if (!item.unitCompatible || (item.type !== "text" && !item.operator)) {
      result.skippedFields.push(item.field);
      continue;
    }
    if (result.values[item.field]?.trim() && !item.replaceExisting) {
      result.skippedFields.push(item.field);
      continue;
    }
    const numeric = Number(item.value);
    if (item.type !== "text" && !Number.isFinite(numeric)) {
      result.skippedFields.push(item.field);
      continue;
    }
    let upper: number | undefined;
    if (item.operator === "between") {
      upper = Number(item.upperValue);
      if (!Number.isFinite(upper) || upper < numeric) {
        result.skippedFields.push(item.field);
        continue;
      }
    }
    result.values[item.field] = item.type === "text" ? item.value.trim() : item.value;
    result.operators[item.field] = item.type === "text" ? "eq" : item.operator as RequirementOperator;
    if (item.operator === "between") {
      result.upperValues[item.field] = item.upperValue;
    } else {
      delete result.upperValues[item.field];
    }
    result.appliedFields.push(item.field);
  }
  return result;
}
