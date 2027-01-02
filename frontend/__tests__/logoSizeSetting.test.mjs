/** Company logo size: the preview matches the letterhead's own sizes (backend letterhead_design / logo_size). */
import test from "node:test";
import assert from "node:assert/strict";
import { LOGO_SIZES, letterheadLogoSize } from "../src/modules/zoiko-hr/onboarding/LogoSizeSetting.jsx";

test("small, medium and large scale the logo, aspect kept", () => {
  const [s, m, l] = LOGO_SIZES.map((o) => letterheadLogoSize(200, 200, o.value));
  assert.equal(m.height, 62);
  assert.ok(Math.abs(s.height - 43.4) < 0.01 && Math.abs(l.height - 83.7) < 0.01);
  assert.equal(l.width, l.height);
});

test("a wide logo leaves room for the company name; nothing is drawn before the image loads", () => {
  const wide = letterheadLogoSize(1200, 100, "large");
  assert.ok(wide.width > letterheadLogoSize(1200, 100, "medium").width);
  assert.ok(wide.width <= 410 * 0.58 + 0.01);
  assert.deepEqual(letterheadLogoSize(0, 0, "large"), { width: 0, height: 0 });
});
