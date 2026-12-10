/** BUG-60: the folder "⋯" menu is drawn in its own layer (portal on <body>), solid, above the cards, so a card's hover
 *  lift or a hidden folder's opacity can't fade it or paint over it. */
import "./support/setup-jsdom.mjs";
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import React from "react";
import { render, screen, cleanup, act, fireEvent } from "@testing-library/react";

afterEach(() => cleanup());
const h = React.createElement;
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 20)); });

async function show(onCard = () => {}) {
  const { default: ActionMenu } = await import("../src/modules/zoiko-hr/documents/components/ActionMenu.jsx");
  const picked = [];
  render(h("div", { "data-testid": "card", className: "opacity-75 hover:-translate-y-0.5", onClick: onCard },
    h(ActionMenu, { label: "More actions for Handbook", items: [
      { label: "Open", onSelect: () => picked.push("open") },
      { label: "Who can see", onSelect: () => picked.push("share") },
      { label: "Delete", danger: true, onSelect: () => picked.push("delete") },
    ] })));
  fireEvent.click(screen.getByRole("button", { name: "More actions for Handbook" }));
  await settle();
  return picked;
}

test("the menu is outside the card (not faded or covered by it), fixed, solid and on top", async () => {
  await show();
  const menu = screen.getByRole("menu");
  assert.equal(screen.getByTestId("card").contains(menu), false, "rendered in a portal, not inside the card");
  assert.equal(menu.parentElement, document.body);
  assert.equal(menu.style.position, "fixed");
  assert.match(menu.className, /bg-white/);
  assert.match(menu.className, /z-\[130\]/);
  assert.equal(document.activeElement, screen.getByRole("menuitem", { name: "Open" }));
});

test("choosing an item runs it and closes the menu without also opening the card", async () => {
  let cardClicks = 0;
  const picked = await show((e) => { if (!e.target.closest("[role='menuitem'], button")) cardClicks += 1; });
  fireEvent.mouseDown(screen.getByRole("menuitem", { name: "Who can see" }));
  fireEvent.click(screen.getByRole("menuitem", { name: "Who can see" }));
  await settle();
  assert.deepEqual(picked, ["share"]);
  assert.equal(screen.queryByRole("menu"), null);
  assert.equal(cardClicks, 0);
});

test("a click outside or Escape closes it", async () => {
  await show();
  fireEvent.mouseDown(document.body);
  await settle();
  assert.equal(screen.queryByRole("menu"), null);
  fireEvent.click(screen.getByRole("button", { name: "More actions for Handbook" }));
  await settle();
  fireEvent.keyDown(document, { key: "Escape" });
  await settle();
  assert.equal(screen.queryByRole("menu"), null);
});
