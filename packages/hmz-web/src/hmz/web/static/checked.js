// What the daemon says of a new epic before it starts (`flows.check`), asked a moment after the
// form last changed: only the answer to
// the last asking is told, and what the daemon cannot be asked says nothing. Nothing here draws:
// the form says what it is told.

/** How long the form is left unchanged before the daemon is asked, in milliseconds. */
export const SETTLES = 400

/**
 * What an answer of `flows.check`, or what it threw, says beside Start: the refusal's one
 * sentence, the limits of the budget nothing can enforce, and what the flow was fetched as
 * (`fetched`, where it is named by an id), or nothing.
 *
 * @param {{answer?: object, error?: {status?: number, message?: string}}} told
 * @returns {{refused: boolean, text: string, fetched?: object[]} | null}
 */
export function saidOf({ answer, error } = {}) {
  if (error) return error.status === 400 && error.message ? { refused: true, text: error.message } : null
  const unreadable = answer && typeof answer.unreadable === 'string' ? answer.unreadable.trim() : ''
  const fetched = answer && Array.isArray(answer.fetched) && answer.fetched.length ? answer.fetched : null
  if (fetched) return { refused: false, text: unreadable, fetched }
  return unreadable ? { refused: false, text: unreadable } : null
}

/**
 * A check asked again a moment after each change: `asks(params)` is the call, `told(said)` is
 * given what the answer to the latest asking says (`saidOf`), never that of one asked before it.
 *
 * @param {(params: object) => Promise<object>} asks
 * @param {(said: {refused: boolean, text: string} | null) => void} told
 * @param {{wait?: number, timer?: {set: Function, clear: Function}}} [options]
 */
export function checker(asks, told, { wait = SETTLES, timer = { set: (fn, ms) => setTimeout(fn, ms), clear: (id) => clearTimeout(id) } } = {}) {
  let pending = null
  let latest = 0
  return {
    /** Asks with these params once nothing has changed for a moment; what was asked before is dropped. */
    changed(params) {
      if (pending !== null) timer.clear(pending)
      const mine = ++latest
      pending = timer.set(async () => {
        pending = null
        let said
        try {
          said = saidOf({ answer: await asks(params) })
        } catch (error) {
          said = saidOf({ error })
        }
        if (mine === latest) told(said)
      }, wait)
    },
    /** Asks nothing more, and tells nothing of what is still being asked. */
    stop() {
      if (pending !== null) timer.clear(pending)
      pending = null
      latest += 1
    },
  }
}
