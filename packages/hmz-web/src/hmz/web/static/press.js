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

/**
 * Draws what an element holds as it is told to, or, told to under a press in it, once that is over.
 *
 * @template {unknown[]} A
 * @param {HTMLElement} el What may be pressed in, and stands itself.
 * @param {(...from: A) => void} draw Puts what it holds in place of what it held.
 * @returns {(...from: A) => void} Told to more than once under one press, it draws the last alone.
 */
export function afterPress(el, draw) {
  /** @type {A | null} */
  let owed = null
  const down = pressing(el, () => {
    const from = owed
    owed = null
    if (from) draw(...from)
  })
  return (...from) => {
    if (down()) owed = from
    else draw(...from)
  }
}
