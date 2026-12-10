/**
 * Where a row's "⋯" menu goes (Recruitment QA BUG-8/16): below the button when it fits, else above it, else pinned
 * inside the window and scrollable. `anchor` is the button's rect ({ top, bottom }), `height` the menu's own height.
 */
export function placeMenu({ anchorTop, anchorBottom }, height, viewport, gap = 4, edge = 8) {
  if (anchorBottom + gap + height <= viewport - edge) return { top: anchorBottom + gap, up: false, maxHeight: undefined };
  if (anchorTop - gap - height >= edge) return { top: anchorTop - gap - height, up: true, maxHeight: undefined };
  return { top: edge, up: true, maxHeight: viewport - edge * 2 };
}
