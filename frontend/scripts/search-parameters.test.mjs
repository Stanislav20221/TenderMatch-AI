import assert from "node:assert/strict";
import test from "node:test";
import {
  categoryFilterStatus,
  INITIAL_SEARCH_CATEGORY,
  makeMatchRequest,
  makeRequirements,
  NO_CATEGORY_OPTION_LABEL,
} from "../lib/search-parameters.ts";

const categoryLabels = {
  pump: "Насосы",
  valve: "Арматура",
  flow_meter: "Расходомеры",
  sensor: "Датчики",
  control_cabinet: "Шкафы управления",
};

test("new search has no category and makes an unrestricted request", () => {
  assert.equal(INITIAL_SEARCH_CATEGORY, null);
  assert.equal(NO_CATEGORY_OPTION_LABEL, "Не определена — поиск по всем категориям");
  assert.equal(categoryFilterStatus(null, "unselected", categoryLabels), NO_CATEGORY_OPTION_LABEL);

  const request = makeMatchRequest(
    "  move water to the pipeline  ",
    null,
    "centrifugal",
    { flow: { type: "number", unit: "m3/h", operator: "gte", value: 10 } },
    false,
  );
  assert.deepEqual(request, {
    query: "move water to the pipeline",
    category: null,
    requirements: {},
    top_k: 5,
    exact: false,
  });
});

test("manual category selection is described and adds the categorical filter", () => {
  assert.equal(
    categoryFilterStatus("pump", "manual", categoryLabels),
    "Категория «Насосы» выбрана вручную и применяется как фильтр.",
  );
  assert.deepEqual(
    makeMatchRequest("need a pump", "pump", "centrifugal", {}, true),
    {
      query: "need a pump",
      category: "pump",
      equipment_type: "centrifugal",
      requirements: {},
      top_k: 5,
      exact: true,
    },
  );
});

test("a classifier category is labeled as a user-confirmed filter only after application", () => {
  assert.equal(
    categoryFilterStatus("pump", "classification", categoryLabels),
    "Категория «Насосы» предложена анализатором и подтверждена пользователем.",
  );
});

test("numeric and text requirements use the backend's canonical pump units", () => {
  const fields = [
    { key: "flow", type: "number", unit: "м³/ч", operator: "gte" },
    { key: "voltage", type: "number", unit: "В", operator: "eq" },
    { key: "medium", type: "text", unit: null, operator: "eq" },
  ];
  const requirements = makeRequirements({ flow: "12.5", voltage: "380", medium: " чистая вода " }, fields, "pump", "");

  assert.deepEqual(requirements.flow, { type: "number", unit: "m3/h", operator: "gte", value: 12.5 });
  assert.deepEqual(requirements.voltage, { type: "number", unit: "V", operator: "eq", value: 380 });
  assert.deepEqual(requirements.medium, { type: "text", unit: null, operator: "eq", value: "чистая вода" });
});

test("category units match Pydantic's valve, flow-meter and cabinet contracts", () => {
  const valve = makeRequirements({ nominal_diameter: "50", pressure_class: "16" }, [
    { key: "nominal_diameter", type: "integer", unit: "мм", operator: "eq" },
    { key: "pressure_class", type: "number", unit: "бар", operator: "gte" },
  ], "valve", "");
  const meter = makeRequirements({ measuring_range: "30", accuracy: "0.5" }, [
    { key: "measuring_range", type: "number", unit: "м³/ч", operator: "gte" },
    { key: "accuracy", type: "number", unit: "%", operator: "lte" },
  ], "flow_meter", "");
  const cabinet = makeRequirements({ motor_count: "2" }, [
    { key: "motor_count", type: "integer", unit: "шт.", operator: "gte" },
  ], "control_cabinet", "");

  assert.equal(valve.nominal_diameter.unit, "mm");
  assert.equal(valve.pressure_class.unit, "bar");
  assert.equal(meter.measuring_range.unit, "m3/h");
  assert.equal(meter.accuracy.unit, "%");
  assert.deepEqual(cabinet.motor_count, { type: "integer", unit: "units", operator: "gte", value: 2 });
});

test("sensor range units follow its selected subtype", () => {
  const requirements = makeRequirements({ range_min: "-10", range_max: "80" }, [
    { key: "range_min", type: "number", unit: null, operator: "lte" },
    { key: "range_max", type: "number", unit: null, operator: "gte" },
  ], "sensor", "temperature");

  assert.equal(requirements.range_min.unit, "°C");
  assert.equal(requirements.range_max.unit, "°C");
});

test("category-specific fields are never converted into global search requirements", () => {
  const requirements = makeRequirements(
    { flow: "10" },
    [{ key: "flow", type: "number", unit: "m3/h", operator: "gte" }],
    null,
    "",
  );
  assert.deepEqual(requirements, {});
});

test("manual and extracted requirements preserve an explicit numeric range", () => {
  const requirements = makeRequirements(
    { measuring_range: "2" },
    [{ key: "measuring_range", type: "number", unit: "м³/ч", operator: "gte" }],
    "flow_meter",
    "",
    { measuring_range: "between" },
    { measuring_range: "12" },
  );

  assert.deepEqual(requirements.measuring_range, {
    type: "number",
    unit: "m3/h",
    operator: "between",
    value: 2,
    upper_value: 12,
  });
});
