// What the Runtimes page offers, apart from how it is drawn. Nothing here touches the page, so
// it is read the same by the page and by its tests.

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
 * A runtime as `runtimes.list` answers it -- `backend`, `name`, `config`, `workdir` and
 * `fallback` -- as this page's form reads one: its config's fields beside its own.
 *
 * @param {{backend: string, name: string, config?: object, workdir?: string, fallback?: string[]}} one
 * @returns {object}
 */
export function flattened(one) {
  return { ...(one.config || {}), backend: one.backend, name: one.name, workdir: one.workdir || '', fallback: one.fallback || [] }
}

/**
 * What the form gives, as `runtimes.set` takes it: its `workdir` and `fallback` beside the
 * rest, which is the runtime's config.
 *
 * @param {object} given Each field the form read, by name.
 * @returns {{config: object, workdir: string, fallback: string[]}}
 */
export function written(given) {
  // eslint-disable-next-line no-unused-vars
  const { workdir = '', fallback = [], backend, name, ...config } = given
  return { config, workdir, fallback }
}

/**
 * Each backend's fields, by name, as a runtime of it holds them with nothing said: read off
 * the JSON Schema of its config that `runtimes.backends` answers -- each field but those only
 * the daemon writes, at its default -- then the workdir and the fallback list every runtime has.
 *
 * @param {{id: string, schema: object|null}[]} backends
 * @returns {Object<string, object>}
 */
export function blanks(backends) {
  const empty = { array: [], object: {}, integer: 0, number: 0, boolean: false }
  const out = {}
  for (const one of backends) {
    const fields = {}
    for (const [key, field] of Object.entries((one.schema && one.schema.properties) || {})) {
      if (field.readOnly || key === 'name') continue
      const type = field.type || (field.anyOf || []).map((each) => each.type).find((each) => each && each !== 'null')
      fields[key] = 'default' in field ? field.default : type in empty ? empty[type] : ''
    }
    out[one.id] = { ...fields, workdir: '', fallback: [] }
  }
  return out
}
