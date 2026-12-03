// node --test site/tests/*.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  eurK, eurSigned, formatP, indexOnOrBefore, listJoin, longDate, niceTicks, spreadLabels, zero,
} from "../util.js";

// ECB AAA Svensson parameters for 2026-12-02 and the ECB's published spot rates for that day
const P = [1.6000547724, 0.8835553307, 2.4240904419, 6.6081540419, 0.9487324405, 14.9350621029];

test("zero() reproduces the ECB-published AAA spot rates (same formula as the Python curve)", () => {
  assert.ok(Math.abs(zero(P, 10) - 3.3477785347) < 1e-6);
  assert.ok(Math.abs(zero(P, 2) - 3.0889124594) < 1e-6);
  assert.ok(Math.abs(zero(P, 30) - 3.6664895744) < 1e-6);
});

test("zero() at t = 0 is beta0 + beta1", () => {
  assert.ok(Math.abs(zero(P, 0) - (P[0] + P[1])) < 1e-12);
});

test("indexOnOrBefore finds the last date on or before", () => {
  const d = ["2024-01-02", "2024-01-03", "2024-01-05"];
  assert.equal(indexOnOrBefore(d, "2024-01-01"), -1);
  assert.equal(indexOnOrBefore(d, "2024-01-02"), 0);
  assert.equal(indexOnOrBefore(d, "2024-01-04"), 1);
  assert.equal(indexOnOrBefore(d, "2030-01-01"), 2);
  assert.equal(indexOnOrBefore([], "2024-01-01"), -1);
});

test("formatP shows three significant digits and a floor", () => {
  assert.equal(formatP(0.07744), "0.0774");
  assert.equal(formatP(0.5196), "0.52");
  assert.equal(formatP(0.0001437), "< 0.001");
});

test("money formats use a real minus sign", () => {
  assert.equal(eurSigned(-2001), "−€2,001");
  assert.equal(eurSigned(2908), "+€2,908");
  assert.equal(eurK(0), "€0");
  assert.equal(eurK(-200000), "−€200k");
});

test("niceTicks cover the range with round steps", () => {
  const t = niceTicks(-0.93, 4.62, 5);
  assert.ok(t[0] >= -0.93 && t.at(-1) <= 4.62);
  assert.deepEqual(t, [0, 2, 4]); // span 5.55 / 5 = 1.11 rounds up to a step of 2
});

test("spreadLabels keeps neighbours apart and inside the box", () => {
  const out = spreadLabels([40, 42, 100], 16, 10, 200);
  assert.ok(out[1] - out[0] >= 16);
  assert.equal(out[2], 100);
  const squeezed = spreadLabels([195, 196, 197], 16, 10, 200);
  assert.ok(Math.max(...squeezed) <= 200);
});

test("listJoin and longDate", () => {
  assert.equal(listJoin(["2", "5", "10"]), "2, 5 and 10");
  assert.equal(listJoin(["10"]), "10");
  assert.equal(longDate("2026-12-02"), "Wednesday 2 December 2026");
});
