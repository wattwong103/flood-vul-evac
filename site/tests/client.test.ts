import assert from "node:assert/strict";
import test from "node:test";

import { asRunList, floodPath, routesPath, loadViewportLayer } from "../src/lib/client.ts";
import {
  availableModelTimes,
  layerFooterText,
  shouldLoadStaticFallback,
} from "../src/lib/map-copy.ts";
import { stringPropertyExpression } from "../src/lib/map-expressions.ts";
import { geoJsonBounds } from "../src/lib/map-bounds.ts";
import { updateMapSources } from "../src/lib/map-sources.ts";
import { isRefugeRecord } from "../src/lib/map-refuges.ts";
import { validationChecks } from "../src/lib/validation.ts";
import { formatObservedShare, NOT_COMPUTED } from "../src/lib/format.ts";
import {
  caseRunLabel,
  defaultRunId,
  resolveActiveRunId,
  runOptionLabel,
} from "../src/lib/runs.ts";

// Case runs get uuid run ids like any other run; only the label names the case.
const caseRun = {
  run_id: "4fa6ff39-1c2d-4e5f-8a9b-0c1d2e3f4a5b",
  created_at: "2026-06-01T00:00:00+00:00",
  active_scenario: { state: "moderate", case_id: "delay-mean-1800" },
};
const ordinaryRun = {
  run_id: "d3dd91f1-6a7b-4c8d-9e0f-1a2b3c4d5e6f",
  created_at: "2026-01-01T00:00:00+00:00",
  active_scenario: { state: "dry", case_id: null },
};
const legacyRun = { run_id: "legacy", created_at: "2025-01-01T00:00:00+00:00" };

test("the default run skips sensitivity cases while an ordinary run exists", () => {
  assert.equal(defaultRunId([caseRun, ordinaryRun, legacyRun]), ordinaryRun.run_id);
  assert.equal(defaultRunId([caseRun, legacyRun]), "legacy");
  assert.equal(defaultRunId([ordinaryRun, caseRun]), ordinaryRun.run_id);
  assert.equal(defaultRunId([caseRun]), caseRun.run_id);
  assert.equal(defaultRunId([]), null);
});

test("an explicit run choice survives; a stale or empty one falls back to the default", () => {
  const list = [caseRun, ordinaryRun];
  assert.equal(resolveActiveRunId(list, caseRun.run_id), caseRun.run_id);
  assert.equal(resolveActiveRunId(list, "no-longer-listed"), ordinaryRun.run_id);
  assert.equal(resolveActiveRunId(list, null), ordinaryRun.run_id);
  assert.equal(resolveActiveRunId([], "no-longer-listed"), null);
});

test("run lists label sensitivity cases and leave ordinary runs as they were", () => {
  assert.equal(caseRunLabel(caseRun), "sensitivity case delay-mean-1800");
  assert.equal(caseRunLabel(ordinaryRun), null);
  assert.equal(caseRunLabel(legacyRun), null);
  assert.equal(caseRunLabel({ run_id: "odd", active_scenario: { case_id: "" } }), null);
  assert.equal(
    runOptionLabel(caseRun),
    "4fa6ff39 · 2026-06-01 00:00:00Z · sensitivity case delay-mean-1800",
  );
  assert.equal(runOptionLabel(ordinaryRun), "d3dd91f1 · 2026-01-01 00:00:00Z");
  assert.equal(
    runOptionLabel({ ...legacyRun, status: "completed" }),
    "legacy · 2025-01-01 00:00:00Z · completed",
  );
});

test("validation reads the API envelope and preserves zero-valued observations", () => {
  const checks = [{ check_id: "persons.unique_ids", description: "Synthetic IDs", passed: true, observed: 0, threshold: "0 duplicates", detail: null }];
  for (const report of [{ checks }, { available: true, validation: { checks } }]) {
    const result = validationChecks(report);
    assert.equal(result[0].name, "persons.unique_ids");
    assert.equal(result[0].result, 0);
    assert.equal(result[0].notes, "Synthetic IDs");
    assert.equal(result[0].passed, true);
  }
  assert.deepEqual(validationChecks({ available: false, validation: null }), []);
});

test("an index disappearing halfway through pagination cannot leave an apparently complete layer", async () => {
  const original = globalThis.fetch;
  let page = 0;
  globalThis.fetch = async () => new Response(JSON.stringify(++page === 1
    ? { available: true, run_id: "run", layer: "network", features: [{ properties: { edge_id: "one" } }], matched_rows: 2, next_cursor: 1 }
    : { available: false, run_id: "run", layer: "network", features: [], next_cursor: null }));
  try {
    const result = await loadViewportLayer("run", "network", [100, 13, 101, 14]);
    assert.equal(result.features.length, 0);
    assert.match(result.note, /unavailable/);
  } finally { globalThis.fetch = original; }
});

test("map statistics gate exposes failure and keeps geometry hidden until ready", async () => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
  try {
    const { MapStatsGate } = await server.ssrLoadModule("/src/components/MapStatsGate.tsx");
    for (const phase of ["loading", "error", "missing", "ready"]) {
      const html = renderToStaticMarkup(createElement(MapStatsGate, {
        runId: "chosen", stats: { phase, data: phase === "ready" ? { scale: "city", run_id: "chosen" } : null,
          error: phase === "error" ? { message: "Statistics failed" } : null, reload: () => {} },
      }, "geometry-visible"));
      assert.equal(html.includes("geometry-visible"), phase === "ready");
      if (phase === "error") assert.match(html, /Statistics failed/);
      if (phase === "loading") assert.match(html, /statistics/i);
    }
    const stale = renderToStaticMarkup(createElement(MapStatsGate, {
      runId: "new", stats: { phase: "ready", data: { run_id: "old", scale: "city" }, reload: () => {} },
    }, "stale-geometry"));
    assert.doesNotMatch(stale, /stale-geometry/);
  } finally { await server.close(); }
});

test("run detail uses recorded city stages but keeps the canonical pilot rail", async () => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
  try {
    const { StageRail } = await server.ssrLoadModule("/src/screens/RunDetail.tsx");
    const stages = [
      { stage: "sources", status: "completed", rows: 3, seconds: 1 },
      { stage: "network", status: "completed", rows: 60, seconds: 2 },
      { stage: "water", status: "completed", rows: 7, seconds: 4 },
      { stage: "observed_water", status: "partial", rows: 11, seconds: 9 },
      { stage: "map_index", status: "partial", rows: 50, seconds: 3 },
    ];
    const city = renderToStaticMarkup(createElement(StageRail, { scale: "city", stages }));
    assert.match(city, /<b>sources<\/b>/);
    assert.match(city, /<b>network<\/b>/);
    assert.match(city, /<b>map_index<\/b>/);
    assert.doesNotMatch(city, /<b>(?:people|activities|trips|trajectories)<\/b>/);
    const stageItem = (name: string) => {
      const marker = `<b>${name}</b>`;
      const markerAt = city.indexOf(marker);
      assert.notEqual(markerAt, -1);
      return city.slice(city.lastIndexOf("<li", markerAt), city.indexOf("</li>", markerAt));
    };
    assert.match(stageItem("water"), /completed[\s\S]*7 rows[\s\S]*4\.0 s/);
    assert.match(stageItem("observed_water"), /partial[\s\S]*11 rows[\s\S]*9\.0 s/);

    const pilot = renderToStaticMarkup(createElement(StageRail, {
      scale: "pilot", stages: [{ stage: "people", status: "completed", rows: 10 }],
    }));
    for (const name of ["people", "activities", "trips", "trajectories", "flood", "evacuation"])
      assert.match(pilot, new RegExp(`<b>${name}</b>`));
    assert.match(pilot, /not reported/);
  } finally { await server.close(); }
});

test("run detail error phase always renders an alert", async () => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
  try {
    const { RunDetailFailure } = await server.ssrLoadModule("/src/screens/RunDetail.tsx");
    const failed = renderToStaticMarkup(createElement(RunDetailFailure, {
      phase: "error", error: null, onRetry: () => {},
    }));
    assert.match(failed, /role="alert"/);
    assert.match(failed, /unavailable/i);
    const loading = renderToStaticMarkup(createElement(RunDetailFailure, {
      phase: "loading", error: null, onRetry: () => {},
    }));
    assert.equal(loading, "");
  } finally { await server.close(); }
});

test("ordinary buildings are not refuge candidates merely because verification is false", () => {
  assert.equal(isRefugeRecord({ refuge_verified: false, refuge_status: "not_a_refuge" }), false);
  assert.equal(isRefugeRecord({ refuge_verified: false, height_m: 30 }), false);
  assert.equal(isRefugeRecord({ refuge_verified: false, refuge_status: "osm_tagged_candidate_unverified" }), true);
  assert.equal(isRefugeRecord({ refuge_verified: true }), true);
  assert.equal(isRefugeRecord({ refuge_id: "candidate-1", refuge_verified: false }), true);
});

test("table mode retains the map container for a working return to map mode", async () => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
  try {
    const { MapPanel } = await server.ssrLoadModule("/src/components/MapPanel.tsx");
    for (const visible of [true, false, true]) {
      const html = renderToStaticMarkup(createElement(MapPanel, { visible }, createElement("canvas")));
      assert.match(html, /<canvas/);
      assert.equal(html.includes("display:none"), !visible);
    }
  } finally { await server.close(); }
});

test("asRunList unwraps the API run-list envelope", () => {
  const runs = asRunList({
    count: 1,
    runs: [{ run_id: "city-run", validation_status: "demonstration" }],
    skipped: [],
    warnings: [],
  });

  assert.deepEqual(runs.map((run) => run.run_id), ["city-run"]);
});

test("viewport loader follows pages and preserves bounds and run identity", async () => {
  const original = globalThis.fetch;
  const urls: string[] = [];
  globalThis.fetch = async (url) => {
    urls.push(String(url));
    const second = String(url).includes("after=9");
    return new Response(JSON.stringify({ available: true, run_id: "city run", layer: "network",
      type: "FeatureCollection", features: [{ type: "Feature", geometry: null, properties: { edge_id: second ? "east2" : "east1" } }],
      matched_rows: 2, next_cursor: second ? null : 9 }));
  };
  try {
    const result = await loadViewportLayer("city run", "network", [100.7, 13.4, 100.9, 13.6]);
    assert.equal(result.features.length, 2);
    assert.equal(result.truncated, false);
    assert.equal(urls.length, 2);
    assert.ok(urls.every(url => url.includes("city%20run/map/network") && new URL(url).searchParams.get("bbox") === "100.7,13.4,100.9,13.6"));
  } finally { globalThis.fetch = original; }
});

test("viewport budget reports incomplete coverage and rejects mixed runs", async () => {
  const original = globalThis.fetch;
  let run = "chosen";
  globalThis.fetch = async () => new Response(JSON.stringify({ available: true, run_id: run, layer: "buildings",
    type: "FeatureCollection", features: [{ type: "Feature", geometry: null, properties: {} }], matched_rows: 50, next_cursor: 1 }));
  try {
    const result = await loadViewportLayer("chosen", "buildings", [100, 13, 101, 14], undefined, 1);
    assert.equal(result.truncated, true);
    assert.match(result.note, /Zoom in/);
    run = "different";
    await assert.rejects(loadViewportLayer("chosen", "buildings", [100, 13, 101, 14]), /run or layer/);
  } finally { globalThis.fetch = original; }
});

test("validation stamp renders valid paragraph content", async () => {
  const { createServer } = await import("vite");
  const { createElement } = await import("react");
  const { renderToStaticMarkup } = await import("react-dom/server");
  const server = await createServer({ server: { middlewareMode: true, hmr: false }, appType: "custom" });
  try {
    const { ValidationStamp } = await server.ssrLoadModule("/src/components/primitives.tsx");
    const html = renderToStaticMarkup(createElement(ValidationStamp, { status: "demonstration", modelTime: null }));
    assert.match(html, /demonstration/);
    assert.match(html, /model time/);
    // HTML parsing closes a paragraph before a div, separating the stamp's content.
    assert.doesNotMatch(html, /^<p\b[^>]*>[\s\S]*<(?:div|section|p)\b/);
  } finally { await server.close(); }
});

test("unrelated renders never re-upload unchanged map geometry", () => {
  const calls: string[] = [];
  const map = { getSource: (id: string) => ({ setData: () => { calls.push(id); } }) };
  const roads = { type: "FeatureCollection", features: [{ properties: { edge_id: "a" } }] };
  const buildings = { type: "FeatureCollection", features: [] };
  const previous = new Map<string, unknown>();
  updateMapSources(map, { roads, buildings }, previous);
  assert.deepEqual(calls, ["roads", "buildings"]);
  updateMapSources(map, { roads: { ...roads }, buildings: { ...buildings } }, previous);
  assert.equal(calls.length, 2);
  updateMapSources(map, { roads: { ...roads, features: [] }, buildings }, previous);
  assert.deepEqual(calls, ["roads", "buildings", "roads"]);
});

test("stringPropertyExpression has no duplicate match branches", () => {
  assert.deepEqual(stringPropertyExpression("source_role"), [
    "to-string",
    ["coalesce", ["get", "source_role"], ""],
  ]);
});

test("floodPath carries the selected model time and display cap", () => {
  assert.equal(
    floodPath("run / one", 300, 5000),
    "/v1/runs/run%20%2F%20one/flood?time=300&limit=5000",
  );
});

test("routesPath identifies the aggregate evacuation map", () => {
  assert.equal(routesPath("pilot one"), "/v1/runs/pilot%20one/routes");
});

test("layer footer uses the selected model time", () => {
  assert.match(
    layerFooterText("19:00"),
    /Selected model time for time-varying layers: 19:00/,
  );
  assert.doesNotMatch(layerFooterText("19:00"), /not available/);
});

test("model timeline includes flood-only times", () => {
  assert.deepEqual(availableModelTimes([0, 300], [300, 600]), [0, 300]);
  assert.deepEqual(availableModelTimes(undefined, [900]), [900]);
});

test("city fallback waits for an empty primary layer", () => {
  assert.equal(shouldLoadStaticFallback("loading", 0), false);
  assert.equal(shouldLoadStaticFallback("ready", 4), false);
  assert.equal(shouldLoadStaticFallback("ready", 0), true);
});

test("geoJsonBounds covers the full Bangkok study-area geometry", () => {
  const bounds = geoJsonBounds({
    type: "FeatureCollection",
    features: [
      {
        type: "Feature",
        properties: { scope: "study_area" },
        geometry: {
          type: "MultiPolygon",
          coordinates: [
            [
              [
                [100.3279, 13.2191],
                [100.9386, 13.2191],
                [100.9386, 13.9552],
                [100.3279, 13.9552],
                [100.3279, 13.2191],
              ],
            ],
          ],
        },
      },
    ],
  });

  assert.deepEqual(bounds, [100.3279, 13.2191, 100.9386, 13.9552]);
});

test("observed-water shares show only the max-extent denominator (BKK-054)", () => {
  assert.equal(formatObservedShare(0.106, "ok"), "10.6%");
  // A share with no status is an older run's water / classified: never shown as a share.
  assert.equal(formatObservedShare(0.603, undefined), "superseded (BKK-054)");
  assert.equal(formatObservedShare(null, "superseded"), "superseded (BKK-054)");
  assert.equal(formatObservedShare(null, "max_extent_unavailable"), NOT_COMPUTED);
  assert.equal(formatObservedShare(null, null), NOT_COMPUTED);
});

test("a permitted source is a recognised registry state with its own wording", async () => {
  const { isSourceStatus, SOURCE_STATUSES, SOURCE_STATUS_COPY } = await import("../src/lib/api.ts");
  assert.equal(isSourceStatus("permitted"), true);
  assert.deepEqual([...SOURCE_STATUSES], ["approved", "permitted", "verify", "rejected"]);
  assert.match(SOURCE_STATUS_COPY.permitted.sentence, /Not publicly downloadable/);
  // Permitted is never worded as approved.
  assert.notEqual(SOURCE_STATUS_COPY.permitted.label, SOURCE_STATUS_COPY.approved.label);
});
