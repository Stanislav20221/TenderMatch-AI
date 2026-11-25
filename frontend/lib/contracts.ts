export type EquipmentCategory =
  | "pump"
  | "valve"
  | "flow_meter"
  | "sensor"
  | "control_cabinet";

export type TypedSpecification = {
  value: string | number | boolean;
  type: "number" | "integer" | "text" | "boolean";
  unit: string | null;
};

export type Equipment = {
  id: number;
  sku: string;
  category: EquipmentCategory;
  equipment_type: string;
  model_name: string;
  vendor: string;
  description: string;
  specifications: Record<string, unknown>;
  embedding_model: string | null;
  created_at: string;
};

export type EquipmentPage = {
  items: Equipment[];
  total: number;
  limit: number;
  offset: number;
};

export type CatalogStats = {
  total: number;
  with_embeddings: number;
  by_category: Record<string, number>;
};

export type SpecificationRequirement = {
  type: "number" | "integer" | "text" | "boolean";
  unit: string | null;
  operator: "eq" | "gte" | "lte" | "between";
  value: string | number | boolean;
  upper_value?: string | number | boolean | null;
};

export type RequirementOperator = SpecificationRequirement["operator"];

export type ExtractedRequirement = {
  field: string;
  type: "number" | "integer" | "text";
  value: string | number;
  upper_value?: string | number | null;
  unit: string | null;
  source_unit?: string | null;
  unit_compatible: boolean;
  operator: RequirementOperator | null;
  confidence: number;
  unambiguous: boolean;
  source_text: string;
  clarification: string | null;
};

export type RequirementsExtractionResponse = {
  query: string;
  category: EquipmentCategory | null;
  category_confidence: number;
  category_unambiguous: boolean;
  equipment_type: string | null;
  equipment_type_confidence: number;
  equipment_type_unambiguous: boolean;
  requirements: ExtractedRequirement[];
  ambiguous_fragments: { text: string; reason: string }[];
  warnings: string[];
};

export type MatchRequest = {
  query: string;
  category: EquipmentCategory;
  equipment_type?: string;
  requirements: Record<string, SpecificationRequirement>;
  top_k: 5;
  exact: boolean;
};

export type MatchItem = {
  equipment: Equipment;
  similarity: number;
  compatibility_status: "confirmed" | "unknown" | "not_specified";
  compatible: boolean | null;
  matched_requirements: string[];
  unknown_requirements: string[];
  pump_working_point_verified: boolean | null;
  technical_note: string | null;
};

export type MatchResponse = {
  query: string;
  embedding_model: string;
  top_k: number;
  count: number;
  eligible_count: number;
  embedded_eligible_count: number;
  unknown_candidate_count: number;
  items: MatchItem[];
  unknown_items: MatchItem[];
};
