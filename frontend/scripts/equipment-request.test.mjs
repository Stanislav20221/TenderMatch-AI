import assert from "node:assert/strict";
import test from "node:test";
import {
  buildEquipmentRequestData,
  getEquipmentRequestErrorMessage,
  validateEquipmentQuantity,
} from "../lib/equipment-request.ts";

const equipment = {
  id: 17,
  sku: "TM-PMP-017",
  category: "pump",
  equipment_type: "centrifugal",
  model_name: "Насос ЦН-17",
  vendor: "Synthetic Works",
  description: "Синтетическая позиция для проверки печатной заявки.",
  specifications: {
    flow: { type: "number", value: 12.5, unit: "m3/h" },
    head: { type: "number", value: 18, unit: "m" },
    voltage: { type: "integer", value: 380, unit: "V" },
    purpose: { type: "text", value: "Перекачивание воды", unit: null },
    malformed: { value: { nested: true }, unit: "m" },
  },
  embedding_model: null,
  created_at: "2026-01-01T00:00:00Z",
};

test("request preview carries catalog SKU, category, type and real specification values", () => {
  const request = buildEquipmentRequestData(equipment);
  assert.ok(request);
  assert.equal(request.sku, "TM-PMP-017");
  assert.equal(request.name, "Насос ЦН-17");
  assert.equal(request.category, "Насосы");
  assert.equal(request.equipmentType, "Центробежный");
  assert.deepEqual(request.specifications.map(({ key, value }) => [key, value]), [
    ["flow", "12.5 м³/ч"],
    ["head", "18 м"],
    ["voltage", "380 В"],
    ["purpose", "Перекачивание воды"],
  ]);
});

test("unknown specification keys and units are preserved without inventing values", () => {
  const request = buildEquipmentRequestData({
    ...equipment,
    specifications: { custom_measure: { type: "text", value: "по паспорту", unit: "unit-x" } },
  });
  assert.ok(request);
  assert.deepEqual(request.specifications, [{ key: "custom_measure", label: "custom_measure", value: "по паспорту unit-x" }]);
});

test("a missing catalog item produces no request document and 404 has a dedicated message", () => {
  assert.equal(buildEquipmentRequestData(null), null);
  assert.equal(buildEquipmentRequestData(undefined), null);
  assert.match(getEquipmentRequestErrorMessage(404), /не найдена в каталоге/i);
  assert.match(getEquipmentRequestErrorMessage(503), /не удалось загрузить/i);
});

test("quantity accepts positive safe integers only", () => {
  assert.deepEqual(validateEquipmentQuantity("3"), { valid: true, quantity: 3, error: null });
  assert.deepEqual(validateEquipmentQuantity(1), { valid: true, quantity: 1, error: null });
  for (const value of ["", "0", "-1", "1.5", "NaN", "9007199254740992"]) {
    assert.equal(validateEquipmentQuantity(value).valid, false, `expected ${JSON.stringify(value)} to be rejected`);
  }
});
