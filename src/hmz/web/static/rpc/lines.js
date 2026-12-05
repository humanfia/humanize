// Lines: NDJSON, each one JSON object in UTF-8 and then a line feed. A reader is fed bytes as
// they come, however they are cut, and hands out each whole line, its line feed dropped, once, in
// order.

import { t } from '../i18n.js'

/** The longest line, line feed aside, in bytes. */
export const LONGEST = 33554432

const LF = 0x0a

const encoder = new TextEncoder()

/** Thrown where a value is too large for a line. */
export class LineError extends Error {}

/**
 * One value as one line. `JSON.stringify` writes compactly, leaves non-ASCII characters as they
 * are, escapes every control character in a string and writes a `Date` as its text.
 *
 * @param {object} value
 * @returns {Uint8Array}
 */
export function encode(value) {
  const line = encoder.encode(`${JSON.stringify(value)}\n`)
  if (line.length - 1 > LONGEST) throw new LineError(t('A line of {count} bytes cannot be sent.', { count: line.length - 1 }))
  return line
}

/** Reads lines out of bytes cut anywhere. */
export class Lines {
  /** @type {Uint8Array[]} What has arrived after the last line feed. */
  #chunks = []
  #held = 0
  /** @type {string | null} Why the bytes are not lines, once one came longer than `LONGEST`. */
  broken = null

  /**
   * Takes more bytes and hands out every line they complete, up to one longer than `LONGEST`,
   * after which `broken` says why and nothing more is read.
   *
   * @param {Uint8Array} bytes
   * @returns {Uint8Array[]}
   */
  push(bytes) {
    if (this.broken !== null) return []
    const out = []
    let at = 0
    for (let end = bytes.indexOf(LF); end >= 0; end = bytes.indexOf(LF, at)) {
      if (this.#held + end - at > LONGEST) break
      out.push(this.#take(bytes.subarray(at, end)))
      at = end + 1
    }
    const rest = bytes.subarray(at)
    // Where the loop stopped short, the line it stopped at is longer still.
    if (this.#held + rest.length > LONGEST) {
      this.broken = t('A line of more than {count} bytes is not read.', { count: LONGEST })
      this.#chunks = []
      this.#held = 0
      return out
    }
    if (rest.length) {
      this.#chunks.push(rest)
      this.#held += rest.length
    }
    return out
  }

  /** What is held and then `last`, as one line, after which nothing is held. */
  #take(last) {
    if (!this.#held) return last
    const line = new Uint8Array(this.#held + last.length)
    let at = 0
    for (const chunk of this.#chunks) {
      line.set(chunk, at)
      at += chunk.length
    }
    line.set(last, at)
    this.#chunks = []
    this.#held = 0
    return line
  }
}
