// What the Runtimes page offers, apart from how it is drawn. Nothing here touches the page, so
// it is read the same by the page and by its tests.
//
// A runtime's form is drawn from its backend alone: `runtimes.backends` answers the JSON Schema
// of the backend's `Config`, with the hints a backend gives each field beside its type -- what
// it is called (`label`), where it comes (`order`), whether it is a secret, a path on the
// daemon's machine or text of many lines -- and every field is read off that, whichever backend
// it is, one shipped with hmz or one installed since. What is Humanize's own and never the
// backend's -- the workdir and the runtimes a runtime falls back to -- is drawn after them, the
// same for every backend.

/** The fields every runtime has beside its backend's config, which Humanize keeps and never a backend. */
export const OWN = ['workdir', 'fallback']

/** Bytes in a GiB: what a size is said in where no unit is written. */
export const GIB = 2 ** 30

/**
 * The runtimes one may fall back to, as its list holds them: `<backend>:<name>`, which is the
 * only shape the daemon takes, of any backend, and never itself.
 *
 * @param {{backend: string, name: string}[]} runtimes Every runtime saved.
 * @param {string} backend The backend of the runtime written.
 * @param {string} name Its name, '' while it has none yet.
 * @returns {string[]}
 */
export function fallbacks(runtimes, backend, name) {
  return runtimes.filter((one) => one.name !== name || one.backend !== backend).map((one) => `${one.backend}:${one.name}`)
}

/**
 * A field's schema as it is read, whatever wraps it: a `$ref` to the schema's `$defs` followed,
 * and an `anyOf` of one type and `null` -- an optional field -- taken as that type, said to be
 * optional.
 */
function resolved(field, root) {
  let said = field || {}
  for (let hops = 0; said.$ref && hops < 8; hops++) {
    const name = String(said.$ref).replace(/^#\/(\$defs|definitions)\//, '')
    const found = ((root && (root.$defs || root.definitions)) || {})[name]
    if (!found) break
    const { $ref, ...rest } = said
    said = { ...found, ...rest }
  }
  const options = said.anyOf || said.oneOf
  if (Array.isArray(options)) {
    const real = options.map((one) => resolved(one, root)).filter((one) => one.type !== 'null')
    const nullable = real.length < options.length
    if (real.length === 1) {
      const { anyOf, oneOf, ...rest } = said
      return { ...real[0], ...rest, nullable }
    }
  }
  return said
}

/** The word a field's name is, as somebody would write it: `max_jobs` as `Max jobs`. */
const worded = (key) => {
  const words = key.replace(/[_-]+/g, ' ').trim()
  return `${words.slice(0, 1).toUpperCase()}${words.slice(1)}`
}

/**
 * Whether a field holds a size in bytes: an integer called for memory, as every backend of
 * Humanize's says one, which the form takes in GiB -- or with a unit of its own -- and writes in
 * bytes.
 */
const sized = (key, type) => type === 'integer' && /(^|_)memory$/.test(key)

/**
 * The fields of a backend's config, as its form draws them, in order.
 *
 * Each is `{key, kind, label, value, ...}`: `kind` one of `text`, `secret`, `textarea`, `file`,
 * `integer`, `number`, `bytes`, `boolean`, `enum`, `list`, `pairs` or `json` (an object the form
 * has no better way of drawing, written as JSON), `value` the default it is drawn with, `options`
 * an enum's values, `items` what a list holds (`text`, `integer`, `number` or `enum`), and
 * `directory` for a path that is a directory. Left out: what only the daemon writes (`readOnly`)
 * and the runtime's name, which the form asks of every backend, and Humanize's own fields
 * (`OWN`), which it draws after them.
 *
 * Ordered by each field's `order` hint, lower first; one without one after those with one, in
 * the order the schema declares them.
 *
 * @param {object|null} schema The JSON Schema of the backend's `Config`.
 * @returns {object[]}
 */
export function fieldsOf(schema) {
  if (!schema || typeof schema !== 'object') return []
  const declared = Object.entries(resolved(schema, schema).properties || {})
  const fields = []
  declared.forEach(([key, raw], at) => {
    const field = resolved(raw, schema)
    if (field.readOnly || key === 'name' || OWN.includes(key)) return
    const type = Array.isArray(field.type) ? field.type.find((one) => one !== 'null') : field.type
    const enumerated = field.enum || ('const' in field ? [field.const] : null)
    const label = typeof field.label === 'string' && field.label ? field.label : worded(key)
    const has = 'default' in field
    const made = { key, label, about: typeof field.description === 'string' ? field.description : '', order: Number.isFinite(field.order) ? field.order : Infinity, at, optional: Boolean(field.nullable), required: !has && !field.nullable }
    // An enum's values as JSON holds them -- `1`, `true` -- beside how each is drawn.
    if (enumerated) Object.assign(made, { kind: 'enum', options: enumerated.map(String), values: enumerated, value: has && field.default !== null ? String(field.default) : '' })
    else if (type === 'boolean') Object.assign(made, { kind: 'boolean', value: has ? Boolean(field.default) : false })
    else if (sized(key, type)) Object.assign(made, { kind: 'bytes', value: has && field.default !== null ? field.default : null })
    else if (type === 'integer' || type === 'number') Object.assign(made, { kind: type, value: has && field.default !== null ? field.default : '', minimum: field.minimum, maximum: field.maximum })
    else if (type === 'array') {
      const items = resolved(field.items || {}, schema)
      const of = items.enum ? 'enum' : items.type === 'integer' || items.type === 'number' ? items.type : 'text'
      Object.assign(made, { kind: 'list', items: of, options: items.enum ? items.enum.map(String) : null, value: has && Array.isArray(field.default) ? field.default : [] })
    } else if (type === 'object') {
      const values = field.additionalProperties
      const pairs = values && typeof values === 'object' && ['string', 'integer', 'number', undefined].includes(resolved(values, schema).type) && !field.properties
      Object.assign(made, { kind: pairs ? 'pairs' : 'json', value: has && field.default && typeof field.default === 'object' ? field.default : {} })
    } else if (field.secret || field.format === 'password' || field.writeOnly) Object.assign(made, { kind: 'secret', value: '' })
    else if (field.textarea) Object.assign(made, { kind: 'textarea', value: has && field.default !== null ? String(field.default) : '' })
    else if (field.file) Object.assign(made, { kind: 'file', directory: /(^|_)(dir|directory|folder)$/.test(key), value: has && field.default !== null ? String(field.default) : '' })
    else Object.assign(made, { kind: 'text', value: has && field.default !== null ? String(field.default) : '' })
    // A text, a number or a list that is a secret is drawn masked all the same.
    if (field.secret && made.kind !== 'secret' && ['text', 'textarea', 'file'].includes(made.kind)) made.kind = 'secret'
    fields.push(made)
  })
  return fields.sort((one, other) => one.order - other.order || one.at - other.at)
}

/** Units a size may be written in, by their first letter: none, or `b`, is the GiB it is said in. */
const UNITS = { '': GIB, b: 1, k: 2 ** 10, m: 2 ** 20, g: GIB, t: 2 ** 40 }

/**
 * A size as it is written in the form, in bytes: a number of GiB, or a number with a unit of
 * its own -- `512 MiB`, `1.5T`, `1073741824 B`. NaN for one that is none.
 *
 * @param {string} text
 * @returns {number}
 */
export function bytesRead(text) {
  const said = /^\s*(\d+(?:\.\d+)?|\.\d+)\s*(?:([bkmgt])(?:i?b?)?)?\s*$/i.exec(String(text))
  if (!said) return NaN
  return Math.round(Number(said[1]) * UNITS[(said[2] || '').toLowerCase()])
}

/**
 * A size in bytes as the form writes it back: in GiB where that is a whole or a short number,
 * else in the largest unit it is a whole number of; '' for none.
 *
 * @param {number} bytes
 * @returns {string}
 */
export function bytesSaid(bytes) {
  if (!bytes) return ''
  const gib = bytes / GIB
  if (Number.isInteger(gib * 100)) return String(gib)
  for (const [unit, size] of [
    ['MiB', 2 ** 20],
    ['KiB', 2 ** 10],
  ])
    if (bytes % size === 0) return `${bytes / size} ${unit}`
  return `${bytes} B`
}

/**
 * What a field's input reads as the value its config holds: a number for a number, a list or
 * an object for one, and `undefined` for one left empty that the config is to default -- which
 * is left out of it. Throws for one that is not what its field takes, saying why.
 *
 * @param {object} field As `fieldsOf` says it.
 * @param {unknown} raw What its input holds: text, a checkbox's state, a list, an object.
 * @returns {unknown}
 */
export function valueOf(field, raw) {
  switch (field.kind) {
    case 'boolean':
      return Boolean(raw)
    case 'integer':
    case 'number': {
      const text = String(raw ?? '').trim()
      if (!text) return field.optional ? null : undefined
      const number = Number(text)
      if (!Number.isFinite(number) || (field.kind === 'integer' && !Number.isInteger(number))) throw new FieldError(field.key, field.kind === 'integer' ? 'a whole number' : 'a number')
      return number
    }
    case 'bytes': {
      const text = String(raw ?? '').trim()
      if (!text) return field.optional ? null : field.required ? undefined : 0
      const bytes = bytesRead(text)
      if (Number.isNaN(bytes)) throw new FieldError(field.key, 'a size')
      return bytes
    }
    case 'enum': {
      if (raw === '') return field.optional ? null : undefined
      const at = field.options.indexOf(String(raw))
      return at < 0 ? String(raw) : field.values ? field.values[at] : field.options[at]
    }
    case 'list':
      return (Array.isArray(raw) ? raw : []).map((one) => {
        if (field.items !== 'integer' && field.items !== 'number') return String(one)
        const number = Number(one)
        if (!Number.isFinite(number)) throw new FieldError(field.key, 'numbers')
        return number
      })
    case 'pairs':
      return raw && typeof raw === 'object' ? raw : {}
    case 'json': {
      const text = String(raw ?? '').trim()
      if (!text) return field.optional ? null : undefined
      try {
        return JSON.parse(text)
      } catch {
        throw new FieldError(field.key, 'JSON')
      }
    }
    default: {
      // A secret and a text of many lines are taken as typed; a line of text, without the spaces round it.
      const text = field.kind === 'secret' || field.kind === 'textarea' ? String(raw ?? '') : String(raw ?? '').trim()
      if (text) return text
      return field.optional ? null : field.required ? undefined : ''
    }
  }
}

/** A field's input that does not hold what its field takes: `wanted` is what it takes, in English. */
export class FieldError extends Error {
  constructor(key, wanted) {
    super(`${key}: ${wanted}`)
    this.key = key
    this.wanted = wanted
  }
}

/**
 * A config as the form writes it: each field's value read, those left empty that the config
 * defaults left out, and a secret left empty kept as the runtime edited had it -- a secret is
 * never shown back, so one not typed again is one not changed.
 *
 * @param {object[]} fields As `fieldsOf` says them.
 * @param {Object<string, unknown>} raw What each field's input holds, by key.
 * @param {object} [was] The config of the runtime edited, if it is one.
 * @returns {object}
 */
export function configOf(fields, raw, was = {}) {
  const config = {}
  for (const field of fields) {
    if (!(field.key in raw)) continue
    if (field.kind === 'secret' && !raw[field.key] && was && field.key in was) {
      config[field.key] = was[field.key]
      continue
    }
    const value = valueOf(field, raw[field.key])
    if (value !== undefined) config[field.key] = value
  }
  return config
}

/**
 * What a config refused by its backend says, each field's part by that field: the lines
 * pydantic writes under `N validation error(s) for <Config>` -- a field's name, then why, its
 * `[type=...]` trailer left off -- read off the message the daemon answered, and the rest of it
 * as it was. Only the fields the form has are taken out; a message of no such lines is the rest.
 *
 * @param {string} message
 * @param {string[]} keys The fields the form has.
 * @returns {{fields: Object<string, string>, rest: string}}
 */
export function fieldErrors(message, keys) {
  const lines = String(message || '').split('\n')
  const fields = {}
  const rest = []
  for (let at = 0; at < lines.length; at++) {
    const line = lines[at]
    const next = lines[at + 1]
    const key = line.trim().split('.')[0]
    if (!/^\s/.test(line) && next !== undefined && /^\s{2,}\S/.test(next) && keys.includes(key)) {
      // pydantic's `Value error, ` before what a validator itself said is no part of it.
      const why = next
        .trim()
        .replace(/\s*\[type=[^\]]*\].*$/, '')
        .replace(/^Value error, /, '')
      fields[key] = fields[key] ? `${fields[key]}; ${why}` : why
      at++
      // pydantic's link to its docs for that error, under it.
      while (lines[at + 1] !== undefined && /^\s{4,}For further information/.test(lines[at + 1])) at++
      continue
    }
    rest.push(line)
  }
  // What led up to the lines taken out -- `1 validation error for DockerConfig` -- says nothing left.
  const said = rest.join('\n').trim()
  return { fields, rest: Object.keys(fields).length ? said.replace(/:?\s*\d+ validation errors? for \S+\s*$/, '').trim() : said }
}

/**
 * What a runtime's row says of it: the fields it sets that its backend does not default, in
 * the order its form draws them, each as `label value` -- a secret never -- at most `most`.
 *
 * @param {object} config Its config.
 * @param {object[]} fields Its backend's fields, as `fieldsOf` says them.
 * @param {number} [most]
 * @returns {string[]}
 */
export function summary(config, fields, most = 3) {
  const out = []
  for (const field of fields) {
    if (out.length >= most) break
    if (field.kind === 'secret' || !(field.key in (config || {}))) continue
    const value = config[field.key]
    if (value === null || value === '' || value === false || (Array.isArray(value) && !value.length) || (value && typeof value === 'object' && !Array.isArray(value) && !Object.keys(value).length)) continue
    if (JSON.stringify(value) === JSON.stringify(field.value)) continue
    const said =
      field.kind === 'bytes' ? `${bytesSaid(value)}${/^[\d.]+$/.test(bytesSaid(value)) ? ' GiB' : ''}` : value === true ? '✓' : Array.isArray(value) ? value.join(' ') : typeof value === 'object' ? Object.entries(value).map(([k, v]) => `${k}=${v}`).join(' ') : String(value)
    out.push(`${field.label} ${said}`)
  }
  return out
}
