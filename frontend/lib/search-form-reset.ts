import type { ClassificationMode, EquipmentCategory, MatchResponse, RequirementOperator } from "./contracts";
import type { CategorySelectionOrigin } from "./search-parameters";
import type { EquipmentSelectionDraft, ExtractionDraftItem } from "./requirement-extraction";

type SearchSnapshot = { fingerprint: string; response: MatchResponse } | null;
type SearchError = { title: string; description: string } | null;

export type SearchFormResetActions<TExtraction> = {
  setQuery: (value: string) => void;
  setCategory: (value: EquipmentCategory | null) => void;
  setCategoryOrigin: (value: CategorySelectionOrigin) => void;
  setCategoryManuallySelected: (value: boolean) => void;
  setEquipmentType: (value: string) => void;
  setEquipmentTypeManuallySelected: (value: boolean) => void;
  setEquipmentTypeOrigin: (value: CategorySelectionOrigin) => void;
  setValues: (value: Record<string, string>) => void;
  setOperators: (value: Record<string, RequirementOperator>) => void;
  setUpperValues: (value: Record<string, string>) => void;
  setExact: (value: boolean) => void;
  setClassificationMode: (value: ClassificationMode) => void;
  setPaidConfirmationQuery: (value: string | null) => void;
  setLoading: (value: boolean) => void;
  setSearchSnapshot: (value: SearchSnapshot) => void;
  setSearchError: (value: SearchError) => void;
  setExtracting: (value: boolean) => void;
  setExtraction: (value: TExtraction | null) => void;
  setExtractionDraft: (value: ExtractionDraftItem[]) => void;
  setSelectionDraft: (value: EquipmentSelectionDraft) => void;
  setExtractionError: (value: SearchError) => void;
  setExtractionMessage: (value: string | null) => void;
};

export function resetSearchForm<TExtraction>(
  actions: SearchFormResetActions<TExtraction>,
  invalidateRequests: () => void,
): void {
  invalidateRequests();
  actions.setQuery("");
  actions.setCategory(null);
  actions.setCategoryOrigin("unselected");
  actions.setCategoryManuallySelected(false);
  actions.setEquipmentType("");
  actions.setEquipmentTypeManuallySelected(false);
  actions.setEquipmentTypeOrigin("unselected");
  actions.setValues({});
  actions.setOperators({});
  actions.setUpperValues({});
  actions.setExact(false);
  actions.setClassificationMode("rules");
  actions.setPaidConfirmationQuery(null);
  actions.setLoading(false);
  actions.setSearchSnapshot(null);
  actions.setSearchError(null);
  actions.setExtracting(false);
  actions.setExtraction(null);
  actions.setExtractionDraft([]);
  actions.setSelectionDraft({
    category: null,
    equipmentType: null,
    applyCategory: false,
    applyType: false,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  });
  actions.setExtractionError(null);
  actions.setExtractionMessage(null);
}

/** Invalidates pending async work without needing to abort the underlying request. */
export class RequestGeneration {
  private generation = 0;

  begin(): number {
    this.generation += 1;
    return this.generation;
  }

  invalidate(): void {
    this.generation += 1;
  }

  isCurrent(token: number): boolean {
    return token === this.generation;
  }
}
