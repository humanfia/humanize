// What is pressed on stands until the press is done: put in place of another between a press and
// its release, a button gets no click of the two.

/** What ends a press. */
const ENDS = ['pointerup', 'pointercancel', 'dragend']

/**
 * Knows whether a press is down in an element, for whoever would draw what it holds anew.
 *
 * @param {HTMLElement} el What may be pressed in: it stands itself, whatever it holds.
 * @param {() => void} done Told once a press is over and the click it made has been heard: what
 *   was not drawn meanwhile is drawn then.
 * @returns {() => boolean} Whether a press is down in it, or its click still to come.
 */
export function pressing(el, done) {
  let down = false
  let ending = 0
  const end = () => {
    for (const one of ENDS) removeEventListener(one, end, true)
    // The click comes with the release, after it.
    ending = setTimeout(() => {
      down = false
      done()
    })
  }
  el.addEventListener(
    'pointerdown',
    () => {
      clearTimeout(ending)
      down = true
      for (const one of ENDS) addEventListener(one, end, true)
    },
    true,
  )
  return () => down
}
