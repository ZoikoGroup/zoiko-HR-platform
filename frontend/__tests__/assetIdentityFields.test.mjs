/** Add Asset dropdowns: name and category are searchable lists (org's own + common ones); choosing a known type fills
 * an empty category and the next free tag; anything else can be typed. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React, { useState } from "react";
import { render, cleanup, act } from "@testing-library/react";
import { chooseOption, optionTexts } from "./support/searchableSelect.mjs";

afterEach(() => cleanup());
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 30)); });

async function mount(t, { start = { name: "", category: "", assetTag: "" } } = {}) {
  const prefixes = [];
  t.mock.module("../src/service/hrService.js", { exports: {
    getNextAssetTag: async (p) => { prefixes.push(p); return { asset_tag: `${p}-0004` }; },
    getOrgAssetNames: async () => ({ items: [{ name: "Dell XPS 15", total: 1, available: 1 }] }),
  } });
  const { default: Fields } = await import(`../src/components/AssetIdentityFields.jsx?t=${Math.random()}`);
  const state = { value: start };
  function Host() {
    const [v, setV] = useState(start);
    state.value = v;
    return React.createElement(Fields, { idPrefix: "a", value: v, categories: ["Facilities"], onChange: (p) => setV((x) => ({ ...x, ...p })) });
  }
  render(React.createElement(Host));
  await settle();
  return { state, prefixes };
}

test("the name list holds the organisation's own assets and the common types", async (t) => {
  await mount(t);
  const names = await optionTexts("a-name");
  assert.ok(names.includes("Dell XPS 15") && names.includes("Laptop") && names.includes("Monitor"));
  const cats = await optionTexts("a-category");
  assert.ok(cats.includes("Facilities") && cats.includes("IT Equipment"));
});

test("choosing a known type fills the category and the next free tag", async (t) => {
  const { state, prefixes } = await mount(t);
  await chooseOption("a-name", "Laptop", { search: "lap" });
  await settle();
  assert.deepEqual(state.value, { name: "Laptop", category: "IT Equipment", assetTag: "LAP-0004" });
  assert.deepEqual(prefixes, ["LAP"]);
});

test("a typed name is used as it is, and an existing category or tag is never overwritten", async (t) => {
  const { state } = await mount(t, { start: { name: "", category: "Facilities", assetTag: "OWN-1" } });
  await chooseOption("a-name", /Use/, { search: "Standing Desk" });
  await settle();
  assert.deepEqual(state.value, { name: "Standing Desk", category: "Facilities", assetTag: "OWN-1" });
});
