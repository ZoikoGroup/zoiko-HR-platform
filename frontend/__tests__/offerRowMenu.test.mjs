/** Recruitment QA BUG-8/16: a row's "⋯" menu is placed below its button when it fits, above when it does not, and
 *  pinned + scrollable when neither fits; it is drawn on <body> so a table's scroll area cannot cut it off. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { placeMenu } from "../src/utils/menuPlacement.js";

test("placement", () => {
  assert.deepEqual(placeMenu({ anchorTop: 100, anchorBottom: 130 }, 80, 800), { top: 134, up: false, maxHeight: undefined });
  assert.deepEqual(placeMenu({ anchorTop: 700, anchorBottom: 730 }, 80, 760), { top: 616, up: true, maxHeight: undefined });
  assert.deepEqual(placeMenu({ anchorTop: 150, anchorBottom: 180 }, 400, 300), { top: 8, up: true, maxHeight: 284 });
});

test("the offers and requisitions row menus are portals with fixed placement", () => {
  for (const file of ["offers.jsx", "job-requisitions.jsx"]) {
    const src = readFileSync(new URL(`../src/modules/zoiko-hr/recruitment/${file}`, import.meta.url), "utf8");
    assert.match(src, /createPortal\(/, file);
    assert.match(src, /placeMenu\(p, menu\.current\.offsetHeight/, file);
    assert.match(src, /position: "fixed"/, file);
  }
});

test("Offer letter setup opens Recruitment Settings › Your offer letter; the old setup panel is gone", async () => {
  const { existsSync } = await import("node:fs");
  const src = readFileSync(new URL("../src/modules/zoiko-hr/recruitment/offers.jsx", import.meta.url), "utf8");
  assert.match(src, /OFFER_LETTER_SETTINGS = "\/zoiko-hr\/recruitment\/settings#own-offer-letter"/);
  assert.doesNotMatch(src, /OfferLetterSetupPanel/);
  assert.equal(existsSync(new URL("../src/modules/zoiko-hr/recruitment/OfferLetterSetupPanel.jsx", import.meta.url)), false);
  const settings = readFileSync(new URL("../src/modules/zoiko-hr/recruitment/OfferLetterTemplateSettings.jsx", import.meta.url), "utf8");
  assert.match(settings, /id="own-offer-letter"/, "the section the link scrolls to");
});
