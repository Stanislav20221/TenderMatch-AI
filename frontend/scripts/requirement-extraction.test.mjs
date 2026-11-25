import assert from "node:assert/strict";
import test from "node:test";
import {
  applyEquipmentSelection,
  applyRequirementDraft,
  equipmentTypeLabel,
  requestRequirementExtraction,
} from "../lib/requirement-extraction.ts";
import { isSearchResultCurrent, matchRequestFingerprint } from "../lib/search-parameters.ts";
import { equipmentCategoryLabels } from "../lib/equipment-labels.ts";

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

test("draft values are not applied before explicit confirmation", () => {
  const current = { values: {}, operators: {}, upperValues: {} };
  const result = applyRequirementDraft(current, [baseDraft], false);

  assert.deepEqual(result.values, {});
  assert.deepEqual(result.appliedFields, []);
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
