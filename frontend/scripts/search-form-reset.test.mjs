import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { RequestGeneration, resetSearchForm } from "../lib/search-form-reset.ts";

const expectedResetState = {
  setQuery: "",
  setCategory: null,
  setCategoryOrigin: "unselected",
  setCategoryManuallySelected: false,
  setEquipmentType: "",
  setEquipmentTypeManuallySelected: false,
  setEquipmentTypeOrigin: "unselected",
  setValues: {},
  setOperators: {},
  setUpperValues: {},
  setExact: false,
  setClassificationMode: "rules",
  setPaidConfirmationQuery: null,
  setLoading: false,
  setSearchSnapshot: null,
  setSearchError: null,
  setExtracting: false,
  setExtraction: null,
  setExtractionDraft: [],
  setSelectionDraft: {
    category: null,
    equipmentType: null,
    applyCategory: false,
    applyType: false,
    replaceCategory: false,
    replaceType: false,
    replaceRequirements: false,
  },
  setExtractionError: null,
  setExtractionMessage: null,
};

function makeActions(state, calls = []) {
  return new Proxy({}, {
    get(_target, name) {
      return (value) => {
        calls.push(name);
        state[name] = value;
      };
    },
  });
}

test("reset clears all search and classification state and restores null/Rules/HNSW defaults", () => {
  const state = Object.fromEntries(Object.keys(expectedResetState).map((key) => [key, "stale"]));
  const calls = [];

  resetSearchForm(makeActions(state, calls), () => calls.push("invalidateRequests"));

  assert.deepEqual(state, expectedResetState);
  assert.equal(calls[0], "invalidateRequests");
  assert.equal(calls.length, Object.keys(expectedResetState).length + 1);
});

test("reset does not issue backend or OpenAI requests", () => {
  const originalFetch = globalThis.fetch;
  let fetchCalls = 0;
  globalThis.fetch = async () => {
    fetchCalls += 1;
    throw new Error("reset must not fetch");
  };
  try {
    resetSearchForm(makeActions({}), () => {});
    assert.equal(fetchCalls, 0);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("a response resolving after reset cannot restore stale results", async () => {
  const searchGeneration = new RequestGeneration();
  const classificationGeneration = new RequestGeneration();
  let displayedResult = { id: "previous-result" };
  let resolveSearch;
  let resolveClassification;
  const searchPending = new Promise((resolve) => { resolveSearch = resolve; });
  const classificationPending = new Promise((resolve) => { resolveClassification = resolve; });
  const searchToken = searchGeneration.begin();
  const classificationToken = classificationGeneration.begin();
  const applySearch = searchPending.then((result) => {
    if (searchGeneration.isCurrent(searchToken)) displayedResult = result;
  });
  const applyClassification = classificationPending.then((result) => {
    if (classificationGeneration.isCurrent(classificationToken)) displayedResult = result;
  });

  resetSearchForm(makeActions({}), () => {
    searchGeneration.invalidate();
    classificationGeneration.invalidate();
    displayedResult = null;
  });
  resolveSearch({ id: "stale-search-response" });
  resolveClassification({ id: "stale-classification-response" });
  await Promise.all([applySearch, applyClassification]);

  assert.equal(displayedResult, null);
});

test("search actions stack on narrow screens", async () => {
  const css = await readFile(new URL("../app/globals.css", import.meta.url), "utf8");
  assert.match(css, /\.search-actions\s*\{[^}]*grid-template-columns:\s*minmax\(0,1fr\)\s+auto/);
  assert.match(css, /@media\s*\(max-width:\s*390px\)[\s\S]*?\.search-actions\s*\{\s*grid-template-columns:\s*1fr/);
});
