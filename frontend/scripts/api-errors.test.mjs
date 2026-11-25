import assert from "node:assert/strict";
import test from "node:test";
import { ApiError, apiRequest, describeApiError } from "../lib/api.ts";

test("503 from an empty embedding catalog is shown as an unavailable search", async (context) => {
  const originalFetch = globalThis.fetch;
  context.after(() => { globalThis.fetch = originalFetch; });
  globalThis.fetch = async () => new Response(
    JSON.stringify({ detail: "catalog embeddings are unavailable; run scripts.embed_catalog first" }),
    { status: 503, headers: { "Content-Type": "application/json" } },
  );

  await assert.rejects(apiRequest("/api/match", { method: "POST", body: "{}" }), (error) => {
    assert.equal(error.status, 503);
    assert.equal(describeApiError(error).title, "В каталоге нет embeddings");
    return true;
  });
});

test("unconfigured embedding provider is reported without exposing server details", () => {
  const display = describeApiError(new ApiError(503, "embedding provider is not configured"));
  assert.equal(display.title, "Провайдер embeddings не настроен");
  assert.match(display.description, /Обратитесь к администратору/);
  assert.doesNotMatch(display.description, /sk-[A-Za-z0-9]/);
});

test("network errors produce a backend-unavailable state", async (context) => {
  const originalFetch = globalThis.fetch;
  context.after(() => { globalThis.fetch = originalFetch; });
  globalThis.fetch = async () => { throw new TypeError("offline"); };

  await assert.rejects(apiRequest("/api/catalog/stats"), (error) => {
    assert.equal(error.status, 0);
    assert.equal(describeApiError(error).title, "Backend недоступен");
    return true;
  });
});
