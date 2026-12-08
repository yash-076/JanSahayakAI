import test from "node:test";
import assert from "node:assert/strict";
import { submitIntake } from "./submitIntake.js";

test("accepts the full complaint before looking up its location", async () => {
  const calls = [];
  const context = "govind nagar, kanpur me electricity pole short circuit kar gaya hai";
  const response = { session_id: "draft", done: false, location_required: true };
  const candidates = { status: "candidates", candidates: [{ lat: 26.45, lng: 80.3 }] };
  const result = await submitIntake({
    submit: async () => { calls.push("intake"); return response; },
    resolveLocation: async (text, district) => {
      assert.deepEqual(calls, ["intake"]);
      assert.equal(text, context);
      assert.equal(district, "Kanpur Nagar");
      calls.push("lookup");
      return candidates;
    },
    context,
    district: "Kanpur Nagar",
  });
  assert.deepEqual(calls, ["intake", "lookup"]);
  assert.equal(result.response.session_id, response.session_id);
  assert.match(result.response.question, /Confirm the suggested location/);
  assert.equal(result.locationResult, candidates);
});

test("map network failures retain the accepted intake session for pin confirmation", async () => {
  const response = { session_id: "saved-draft", done: false, location_required: true };
  const result = await submitIntake({
    submit: async () => response,
    resolveLocation: async () => { throw new Error("network unavailable"); },
  });
  assert.equal(result.response.session_id, "saved-draft");
  assert.equal(result.locationResult.status, "unavailable");
  assert.deepEqual(result.locationResult.candidates, []);
});

test("a provider outage response also retains the draft", async () => {
  const response = { session_id: "saved-draft", done: false, location_required: true };
  const outage = { status: "unavailable", candidates: [] };
  const result = await submitIntake({
    submit: async () => response,
    resolveLocation: async () => outage,
  });
  assert.equal(result.response.session_id, response.session_id);
  assert.equal(result.locationResult, outage);
});

test("a detected written address produces one confirmation instead of another location request", async () => {
  const result = await submitIntake({
    submit: async () => ({ done: false, location_required: true, language: "en", question: "Tag a pin" }),
    resolveLocation: async () => ({
      status: "unavailable", candidates: [],
      written_location: { label: "B Block Govind Nagar, Kanpur", source: "confirmed_text", precision: "unknown" },
    }),
  });
  assert.match(result.response.question, /B Block Govind Nagar, Kanpur/);
  assert.match(result.response.question, /Use this written address/);
  assert.doesNotMatch(result.response.question, /Tag a pin/);
});

test("confirmed location and completed tickets do not trigger another lookup", async () => {
  for (const response of [
    { done: false, location_required: false },
    { done: true, public_id: "JS-1000" },
  ]) {
    const result = await submitIntake({
      submit: async () => response,
      resolveLocation: () => assert.fail("Unexpected map lookup"),
    });
    assert.equal(result.locationResult, null);
  }
});

test("intake failures are surfaced without running location lookup", async () => {
  await assert.rejects(submitIntake({
    submit: async () => { throw new Error("intake failed"); },
    resolveLocation: () => assert.fail("Unexpected map lookup"),
  }), /intake failed/);
});
