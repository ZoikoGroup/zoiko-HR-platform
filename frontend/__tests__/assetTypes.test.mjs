/** Asset types beyond the dropdown: an organisation adds its own kinds of asset (name, usual category, tag prefix) from the
 * Add Asset form ("New type") or from Assets › Asset types; they are listed next time and fill the category and tag. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React, { useState } from "react";
import { render, screen, cleanup, act, fireEvent, within } from "@testing-library/react";
import { chooseOption, optionTexts } from "./support/searchableSelect.mjs";

afterEach(() => cleanup());
const settle = (ms = 30) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });

function mockServices(t, { types = [] } = {}) {
  const store = { types: [...types], created: [], deleted: [], prefixes: [] };
  t.mock.module("../src/service/hrService.js", { exports: {
    getNextAssetTag: async (p) => { store.prefixes.push(p); return { asset_tag: `${p}-0007` }; },
    getOrgAssetNames: async () => ({ items: [] }),
  } });
  t.mock.module("../src/service/assetTypesService.js", { exports: {
    getAssetTypes: async () => ({ items: store.types }),
    createAssetType: async (body) => {
      store.created.push(body);
      const saved = { name: body.name, category: body.category, prefix: body.prefix };
      store.types = [...store.types.filter((x) => x.name !== saved.name), saved];
      return saved;
    },
    deleteAssetType: async (name) => { store.deleted.push(name); store.types = store.types.filter((x) => x.name !== name); },
  } });
  return store;
}

async function mountFields(t, opts) {
  const store = mockServices(t, opts);
  const { default: Fields } = await import(`../src/components/AssetIdentityFields.jsx?t=${Math.random()}`);
  const state = {};
  function Host() {
    const [v, setV] = useState({ name: "", category: "", assetTag: "" });
    state.value = v;
    return React.createElement("form", { onSubmit: () => { state.submitted = true; } },
      React.createElement(Fields, { idPrefix: "a", value: v, categories: [], onChange: (p) => setV((x) => ({ ...x, ...p })) }));
  }
  render(React.createElement(Host));
  await settle();
  return { state, store };
}

test("the organisation's own types are in the name list and fill their category and tag prefix", async (t) => {
  const { state, store } = await mountFields(t, { types: [{ name: "Projector", category: "AV Equipment", prefix: "PRJ" }] });
  assert.ok((await optionTexts("a-name")).includes("Projector"));
  await chooseOption("a-name", "Projector", { search: "proj" });
  await settle();
  assert.deepEqual(state.value, { name: "Projector", category: "AV Equipment", assetTag: "PRJ-0007" });
  assert.deepEqual(store.prefixes, ["PRJ"]);
});

test("New type saves a type for the organisation and uses it for this asset, without submitting the form", async (t) => {
  const { state, store } = await mountFields(t);
  fireEvent.click(screen.getByText("New type"));
  const panel = screen.getByRole("group", { name: "New asset type" });
  fireEvent.change(within(panel).getByLabelText("Type name"), { target: { value: "Drone" } });
  assert.equal(within(panel).getByLabelText("Tag prefix").value, "DRO", "the prefix is suggested from the name");
  fireEvent.keyDown(within(panel).getByLabelText("Type name"), { key: "Enter" });
  await settle(60);
  assert.equal(state.submitted, undefined, "Enter in the panel never submits the asset form");
  assert.deepEqual(store.created, [{ name: "Drone", category: null, prefix: "DRO" }]);
  assert.equal(screen.queryByRole("group", { name: "New asset type" }), null);
  assert.deepEqual(state.value, { name: "Drone", category: "", assetTag: "DRO-0007" });
});

test("a type needs a name; the panel says so and saves nothing", async (t) => {
  const { store } = await mountFields(t);
  fireEvent.click(screen.getByText("New type"));
  fireEvent.click(screen.getByText("Save type"));
  await settle();
  assert.match(screen.getByRole("alert").textContent, /at least 2 characters/);
  assert.deepEqual(store.created, []);
});

test("Asset types dialog lists the organisation's types, removes one and adds one", async (t) => {
  const store = mockServices(t, { types: [{ name: "Projector", category: "AV Equipment", prefix: "PRJ" }] });
  const { default: Dialog } = await import(`../src/modules/organization-admin/AssetTypesDialog.jsx?t=${Math.random()}`);
  let changed = 0;
  render(React.createElement(Dialog, { categories: [], onClose: () => {}, onChanged: () => { changed += 1; } }));
  await settle();
  const dialog = screen.getByRole("dialog", { name: "Asset types" });
  assert.ok(within(dialog).getByText("Projector"));
  assert.ok(within(dialog).getByText("PRJ-0001"));
  fireEvent.click(within(dialog).getByLabelText("Remove Projector"));
  await settle();
  assert.deepEqual(store.deleted, ["Projector"]);
  assert.ok(within(dialog).getByText(/None yet/));
  fireEvent.click(within(dialog).getByText("Add an asset type"));
  fireEvent.change(within(dialog).getByLabelText("Type name"), { target: { value: "Forklift" } });
  fireEvent.click(within(dialog).getByText("Save type"));
  await settle();
  assert.ok(within(dialog).getByText("Forklift"));
  assert.equal(changed, 2);
});
