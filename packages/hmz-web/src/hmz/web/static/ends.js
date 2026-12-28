// Whether what is said is read at its end, where it is kept as more is said.

/** How far from its end something is still read there, in pixels. */
const NEAR = 60

/**
 * How each scroller stood when it was last laid out, how tall and how wide, and whether its
 * reader was near its end at that width.
 */
const laid = new WeakMap()

/**
 * Whether a scroller is read at its end, or nearly: where its reader left it, whatever the box
 * under it has taken of its height since. That box is drawn after what is said, and is taller
 * for a line being written in it, or on its way: nobody has scrolled by that. Nor by its being
 * laid out at another width, what is said in it being of another height then.
 *
 * Asked of once, it is kept there from then on: what it loses of its height, it is moved by, and
 * at another width it is put at its end again.
 *
 * @param {HTMLElement} scroller
 * @returns {boolean}
 */
export function atEnd(scroller) {
  let was = laid.get(scroller)
  if (!was) {
    was = { height: scroller.clientHeight, width: scroller.offsetWidth, near: false }
    laid.set(scroller, was)
    scroller.addEventListener('scroll', () => atEnd(scroller), { passive: true })
    new ResizeObserver(() => {
      // Out of sight it is of no size: how it was read stands until it is seen again.
      if (!scroller.offsetWidth) return
      if (atEnd(scroller)) {
        if (was.width !== scroller.offsetWidth) scroller.scrollTop = scroller.scrollHeight
        else if (was.height > scroller.clientHeight) scroller.scrollTop += was.height - scroller.clientHeight
      }
      Object.assign(was, { height: scroller.clientHeight, width: scroller.offsetWidth })
    }).observe(scroller)
  }
  if (was.width === scroller.offsetWidth) was.near = scroller.scrollHeight - scroller.scrollTop - Math.max(scroller.clientHeight, was.height) < NEAR
  return was.near
}
