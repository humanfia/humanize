// What a view reads once, as it opens, read again where the daemon was not there to be asked: a
// daemon that nobody used goes by itself, and is back a moment after the page asks for it. What
// is read every so often (`api.poll`) comes back by itself, and needs none of this.

import { daemon, onState } from './api.js'
import { problem } from './dom.js'
import { ERRORS } from './hmz-sdk/index.js'

/**
 * Reads once more, as soon as the daemon shown is up, what could not be read for want of it.
 * What the daemon itself refused is not asked again.
 *
 * @param {Error & {status?: number}} error Why it was not read.
 * @param {() => unknown} read Reads it again, failing as it did the first time: said, never thrown.
 * @param {() => boolean} wanted Whether it still is to be read: not left, nor read meanwhile.
 */
export function onceUp(error, read, wanted) {
  if (error?.status !== ERRORS.UNAVAILABLE) return
  const on = daemon()
  const stop = onState((name, now) => {
    if (daemon() !== on || !wanted()) stop()
    else if (name === on && now.state === 'up') {
      stop()
      read()
    }
  })
}

/**
 * Why a view could not be read, as `problem` says it, and the view read again as `onceUp` does:
 * for as long as that is what it says.
 *
 * @param {Error & {status?: number}} error
 * @param {() => unknown} read
 */
export function unread(error, read) {
  const said = problem(error)
  onceUp(error, read, () => said.isConnected)
  return said
}
