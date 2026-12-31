// The words of the package's own messages: English, with each `{name}` replaced by its value,
// until a program that has catalogs of its own gives `translated` what says them instead.

/** @type {((key: string, vars?: Record<string, unknown>) => string) | null} */
let said = null

/**
 * Has every message made from now on said by `fn`, in place of English.
 *
 * @param {(key: string, vars?: Record<string, unknown>) => string} fn
 */
export function translated(fn) {
  said = fn
}

/**
 * A message of the package, as `translated` was given it or in English.
 *
 * @param {string} key The English text, `{name}` where a value goes; `@@note` after it where the
 *   same English is two different texts.
 * @param {Record<string, unknown>} [vars]
 * @returns {string}
 */
export function t(key, vars) {
  if (said) return said(key, vars)
  return key
    .replace(/@@.*$/s, '')
    .split(/\{(\w+)\}/)
    .map((bit, at) => (at % 2 && Object.hasOwn(vars ?? {}, bit) ? vars[bit] : at % 2 ? `{${bit}}` : bit))
    .join('')
}
