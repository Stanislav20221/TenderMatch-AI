import assert from "node:assert/strict";
import test from "node:test";
import { compatibilityPresentation } from "../lib/compatibility-presentation.ts";

test("unknown item from a MatchResponse is presented without the confirmed label", () => {
  const apiResponse = {
    items: [],
    unknown_items: [{
      equipment: { sku: "TM-TEST-UNKNOWN", model_name: "Test equipment", specifications: {} },
      similarity: 0.94,
      compatibility_status: "unknown",
      compatible: null,
      matched_requirements: ["pressure_class"],
      unknown_requirements: ["nominal_diameter"],
      pump_working_point_verified: null,
      technical_note: null,
    }],
  };
  const item = apiResponse.unknown_items[0];
  const display = compatibilityPresentation(item.compatibility_status);

  assert.equal(item.equipment.sku, "TM-TEST-UNKNOWN");
  assert.equal(display.label, "Недостаточно данных");
  assert.equal(display.badgeClass, "badge-unknown");
  assert.equal(display.cardClass, "result-card-unknown");
  assert.notEqual(display.label, "Требования подтверждены");
});

test("confirmed API item keeps the confirmed label", () => {
  const display = compatibilityPresentation("confirmed");
  assert.equal(display.label, "Требования подтверждены");
  assert.equal(display.badgeClass, "badge-confirmed");
  assert.equal(display.cardClass, "");
});

test("items without mandatory requirements are not labeled confirmed", () => {
  const apiItem = { compatibility_status: "not_specified", compatible: null };
  const display = compatibilityPresentation(apiItem.compatibility_status);

  assert.equal(display.label, "Ограничения не заданы");
  assert.notEqual(display.label, "Требования подтверждены");
  assert.equal(apiItem.compatible, null);
});
