// Minimal standalone message formatter for `@humanfia/hmz-sdk`: strips `@@note` homograph suffixes and
// substitutes `{name}` placeholders without depending on any UI i18n catalog.

/**
 * Formats an English template string, substituting `{name}` placeholders from `vars`.
 *
 * @param {string} key
 * @param {Record<string, unknown>} [vars]
 * @returns {string}
 */
export function t(key, vars = {}) {
  const base = key.replace(/@@.*$/s, '')
  return base
    .split(/\{(\w+)\}/)
    .map((bit, at) => (at % 2 && Object.hasOwn(vars, bit) ? vars[bit] : at % 2 ? `{${bit}}` : bit))
    .join('')
}
