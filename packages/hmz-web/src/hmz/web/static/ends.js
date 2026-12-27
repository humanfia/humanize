// Whether what is said is read at its end, where it is kept as more is said.

/** How far from its end something is still read there, in pixels. */
const NEAR = 60

/** How tall each scroller was when it was last laid out. */
const heights = new WeakMap()

/**
 * Whether a scroller is read at its end, or nearly: where its reader left it, whatever the box
 * under it has taken of its height since. That box is drawn after what is said, and is taller
 * for a line being written in it, or on its way: nobody has scrolled by that.
 *
 * Asked of once, it is kept there from then on: what it loses of its height, it is moved by.
 *
 * @param {HTMLElement} scroller
 * @returns {boolean}
 */
export function atEnd(scroller) {
  if (!heights.has(scroller)) {
    heights.set(scroller, scroller.clientHeight)
    new ResizeObserver(() => {
      const lost = heights.get(scroller) - scroller.clientHeight
      if (lost > 0 && atEnd(scroller)) scroller.scrollTop += lost
      heights.set(scroller, scroller.clientHeight)
    }).observe(scroller)
  }
  return scroller.scrollHeight - scroller.scrollTop - Math.max(scroller.clientHeight, heights.get(scroller)) < NEAR
}
