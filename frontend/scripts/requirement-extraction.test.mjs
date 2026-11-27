import assert from "node:assert/strict";
import test from "node:test";
import {
  applyEquipmentSelection,
  applyRequirementDraft,
  canApplyExtractedRequirements,
  equipmentTypeLabel,
  manuallySelectEquipmentCategory,
  makeClassificationPayload,
  requestClassification,
  requestRequirementExtraction,
} from "../lib/requirement-extraction.ts";
import { isSearchResultCurrent, matchRequestFingerprint } from "../lib/search-parameters.ts";
import { equipmentCategoryLabels } from "../lib/equipment-labels.ts";
import { classificationSourceLabel, classificationValue } from "../lib/classification-presentation.ts";

const baseDraft = {
  id: "flow-0",
  field: "flow",
  type: "number",
  value: "12.5",
  upperValue: "",
  unit: "m3/h",
  sourceUnit: "l/s",
  unitCompatible: true,
  operator: "gte",
  confidence: 0.97,
  unambiguous: true,
  sourceText: "расход Q не менее 12.5 л/с",
  clarification: null,
  selected: true,
  replaceExisting: false,
};

const allowedTypes = {
  pump: ["centrifugal", "submersible"],
  valve: ["gate", "ball"],
  flow_meter: ["electromagnetic", "ultrasonic"],
  sensor: ["pressure", "temperature"],
  control_cabinet: ["pump_control", "telemetry"],
};

const emptySelection = {
  category: "pump",
  equipmentType: "",
  categoryManuallySelected: false,
  typeManuallySelected: false,
  hasExistingRequirements: false,
  hasTypeDependentRequirements: false,
};

test("classification modes send the selected method and Rules never permits a paid call", () => {
  assert.deepEqual(makeClassificationPayload("  Нужен насос  ", "rules", false), {
    text: "Нужен насос",
    mode: "rules",
    allow_paid_api_call: false,
  });
  assert.deepEqual(makeClassificationPayload("Нужен насос", "llm", true), {
    text: "Нужен насос",
    mode: "llm",
    allow_paid_api_call: true,
  });
  assert.deepEqual(makeClassificationPayload("Нужен насос", "hybrid", true), {
    text: "Нужен насос",
    mode: "hybrid",
    allow_paid_api_call: true,
  });
});

test("LLM and Hybrid payloads cannot be created before paid-call confirmation", () => {
  assert.throws(() => makeClassificationPayload("Нужен насос", "llm", false), /confirmation/);
  assert.throws(() => makeClassificationPayload("Нужен насос", "hybrid", false), /confirmation/);
});

test("Rules null stays unresolved and Rules pump is displayed as a sourced proposal", () => {
  assert.equal(classificationSourceLabel("rules"), "Правила");
  assert.equal(classificationValue(null, null, false, {}, {}), "Не определено");
  assert.equal(
    classificationValue("pump", null, false, { pump: "Насосы" }, { pump: { types: [] } }),
    "Насосы · Тип не определён",
  );

  const unresolved = applyEquipmentSelection(
    { ...emptySelection, category: null, equipmentType: "" },
    {
      category: null,
      equipmentType: null,
      applyCategory: false,
      applyType: false,
      replaceCategory: false,
      replaceType: false,
      replaceRequirements: false,
    },
    allowedTypes,
    true,
  );
  assert.equal(unresolved.category, null);
  assert.deepEqual(unresolved.appliedFields, []);
});

test("manual category change clears a type that belongs to the previous category", () => {
  const current = {
    ...emptySelection,
    category: "pump",
    equipmentType: "submersible",
    categoryManuallySelected: true,
    typeManuallySelected: true,
  };
  const changed = manuallySelectEquipmentCategory(current, "valve");
  assert.equal(changed.category, "valve");
  assert.equal(changed.equipmentType, "");
  assert.equal(changed.typeManuallySelected, false);
  assert.equal(changed.categoryManuallySelected, true);
});

test("extracted category-specific requirements need a matching selected category", () => {
  assert.equal(canApplyExtractedRequirements(null, null), false);
  assert.equal(canApplyExtractedRequirements("pump", null), false);
  assert.equal(canApplyExtractedRequirements("pump", "pump"), true);
  assert.equal(canApplyExtractedRequirements("valve", "pump"), false);
});

test("classification request uses the dedicated endpoint and the chosen confirmed mode", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return new Response(JSON.stringify({}), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  try {
    await requestClassification("Нужен насос", "hybrid", true);
    assert.equal(calls.length, 1);
    const captured = calls[0];
    assert.equal(captured.url, "/api/backend/api/classification/analyze");
    assert.equal(captured.init.method, "POST");
    assert.deepEqual(JSON.parse(captured.init.body), {
      text: "Нужен насос",
      mode: "hybrid",
      allow_paid_api_call: true,
    });
    assert.equal(calls.some((call) => call.url.includes("/api/match")), false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("unknown classification type is not applied to the form or replaces a manual selection", () => {
  const manuallySelected = {
    category: "valve",
    equipmentType: "gate",
    categoryManuallySelected: true,
    typeManuallySelected: true,
    hasExistingRequirements: false,
    hasTypeDependentRequirements: false,
  };
  const unknownTypeDraft = {
    category: "pump",
    equipmentType: null,
    applyCategory: false,
    applyType: false,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  };
  const result = applyEquipmentSelection(manuallySelected, unknownTypeDraft, allowedTypes, true);
  assert.equal(result.category, "valve");
  assert.equal(result.equipmentType, "gate");
  assert.deepEqual(result.appliedFields, []);
});

test("draft values are not applied before explicit confirmation", () => {
  const current = { values: {}, operators: {}, upperValues: {} };
  const result = applyRequirementDraft(current, [baseDraft], false);

  assert.deepEqual(result.values, {});
  assert.deepEqual(result.appliedFields, []);
});

test("hybrid category suggestion preserves a manually selected category until explicit replacement", () => {
  const manuallySelected = {
    category: "valve",
    equipmentType: "gate",
    categoryManuallySelected: true,
    typeManuallySelected: true,
    hasExistingRequirements: false,
    hasTypeDependentRequirements: false,
  };
  const hybridSuggestion = {
    category: "pump",
    equipmentType: null,
    applyCategory: true,
    applyType: false,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  };

  const kept = applyEquipmentSelection(manuallySelected, hybridSuggestion, allowedTypes, true);
  assert.equal(kept.category, "valve");
  assert.equal(kept.equipmentType, "gate");
  assert.deepEqual(kept.skippedFields, ["category"]);

  const replaced = applyEquipmentSelection(
    manuallySelected,
    { ...hybridSuggestion, replaceCategory: true, replaceType: true },
    allowedTypes,
    true,
  );
  assert.equal(replaced.category, "pump");
  assert.deepEqual(replaced.appliedFields, ["category"]);
});

test("manually entered values are preserved unless that field is explicitly replaced", () => {
  const current = {
    values: { flow: "8", head: "25" },
    operators: { flow: "gte", head: "gte" },
    upperValues: {},
  };
  const kept = applyRequirementDraft(current, [baseDraft], true);
  assert.equal(kept.values.flow, "8");
  assert.deepEqual(kept.skippedFields, ["flow"]);

  const replaced = applyRequirementDraft(
    current,
    [{ ...baseDraft, replaceExisting: true }],
    true,
  );
  assert.equal(replaced.values.flow, "12.5");
  assert.equal(replaced.values.head, "25");
  assert.deepEqual(replaced.appliedFields, ["flow"]);
});

test("incompatible units and unset numeric operators cannot be applied", () => {
  const result = applyRequirementDraft(
    { values: {}, operators: {}, upperValues: {} },
    [
      { ...baseDraft, field: "head", unitCompatible: false },
      { ...baseDraft, field: "voltage", operator: "" },
    ],
    true,
  );
  assert.deepEqual(result.values, {});
  assert.deepEqual(result.skippedFields, ["head", "voltage"]);
});

test("recognition calls only the extraction API and never starts matching", async () => {
  const originalFetch = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    return new Response(JSON.stringify({ query: "насос", requirements: [] }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  try {
    await requestRequirementExtraction("  насос  ");
    assert.equal(calls.length, 1);
    assert.equal(calls[0].url, "/api/backend/api/requirements/extract");
    assert.deepEqual(JSON.parse(calls[0].init.body), { text: "насос" });
    assert.equal(calls.some((call) => call.url.includes("/api/match")), false);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("explicitly confirmed category and equipment type are transferred as API enum values", () => {
  const selectionDraft = {
    category: "pump",
    equipmentType: "centrifugal",
    applyCategory: true,
    applyType: true,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  };
  const pending = applyEquipmentSelection(emptySelection, selectionDraft, allowedTypes, false);
  assert.equal(pending.equipmentType, "");
  assert.deepEqual(pending.appliedFields, []);

  const result = applyEquipmentSelection(emptySelection, selectionDraft, allowedTypes, true);

  assert.equal(result.category, "pump");
  assert.equal(result.equipmentType, "centrifugal");
  assert.deepEqual(result.appliedFields, ["category", "equipment_type"]);
  assert.equal(equipmentCategoryLabels[result.category], "Насосы");
  assert.equal(equipmentTypeLabel("centrifugal", [{ value: "centrifugal", label: "Центробежный" }]), "Центробежный");
});

test("manually selected category and type require separate replacement confirmation", () => {
  const current = {
    category: "pump",
    equipmentType: "submersible",
    categoryManuallySelected: true,
    typeManuallySelected: true,
    hasExistingRequirements: true,
    hasTypeDependentRequirements: false,
  };
  const draft = {
    category: "pump",
    equipmentType: "centrifugal",
    applyCategory: true,
    applyType: true,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  };

  const kept = applyEquipmentSelection(current, draft, allowedTypes, true);
  assert.equal(kept.equipmentType, "submersible");
  assert.deepEqual(kept.skippedFields, ["equipment_type"]);

  const replaced = applyEquipmentSelection(
    current,
    { ...draft, replaceType: true },
    allowedTypes,
    true,
  );
  assert.equal(replaced.equipmentType, "centrifugal");
  assert.deepEqual(replaced.appliedFields, ["category", "equipment_type"]);
});

test("manually chosen category and existing requirements are preserved without confirmation", () => {
  const current = {
    ...emptySelection,
    category: "valve",
    categoryManuallySelected: true,
    hasExistingRequirements: true,
  };
  const draft = {
    category: "pump",
    equipmentType: "centrifugal",
    applyCategory: true,
    applyType: true,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  };

  const kept = applyEquipmentSelection(current, draft, allowedTypes, true);
  assert.equal(kept.category, "valve");
  assert.deepEqual(kept.skippedFields, ["category", "equipment_type"]);

  const replaced = applyEquipmentSelection(
    current,
    { ...draft, replaceCategory: true, replaceType: true, replaceRequirements: true },
    allowedTypes,
    true,
  );
  assert.equal(replaced.category, "pump");
  assert.equal(replaced.equipmentType, "centrifugal");
});

test("old search results are invalid for a changed request fingerprint", () => {
  const previousRequest = {
    query: "насос",
    category: "pump",
    requirements: {},
    top_k: 5,
    exact: false,
  };
  const previousFingerprint = matchRequestFingerprint(previousRequest);
  const changedRequest = { ...previousRequest, query: "клапан" };
  const changedFingerprint = matchRequestFingerprint(changedRequest);

  assert.equal(isSearchResultCurrent(previousFingerprint, previousFingerprint), true);
  assert.equal(isSearchResultCurrent(previousFingerprint, changedFingerprint), false);
});
