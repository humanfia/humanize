// Flow references as hmz-run(1) GRAMMAR writes them: `:entry`, a path, or an id with its address.
// Read here as the daemon and the flow library read them, all three held to one table of
// examples (packages/hmz-daemon/tests/tables): the page splits a reference to say where a flow is
// before anything of it is fetched or run, and never decides for the daemon whether it is one.

/** The one host whose first two segments are the repository. */
export const GITHUB = 'github.com'

const LOWER = 'abcdefghijklmnopqrstuvwxyz'
const DIGIT = '0123456789'
const ALPHA = LOWER + LOWER.toUpperCase()
const ENTRY_FIRST = new Set(ALPHA + DIGIT + '_')
const ENTRY = new Set([...ENTRY_FIRST, '.', '-'])
const SEGMENT = new Set(ALPHA + DIGIT + '._-~')
const HOST_LABEL = new Set(LOWER + DIGIT + '-')
/** What git-check-ref-format(1) refuses anywhere in a name. */
const NOT_IN_VERSION = new Set([...' ~^:?*[\\\x7f', ...Array.from({ length: 0x20 }, (_, at) => String.fromCharCode(at))])
const PATH_STARTS = ['./', '../', '/', '~/']

const chars = (text) => [...text]
const only = (text, allowed) => chars(text).every((one) => allowed.has(one))

/**
 * A reference read, or null where the text is none: `kind` is `own`, `path` or `id`; `path` the
 * path as written; `host`, `repository`, `directory` and `version` of an id; and `entry`. Nothing
 * is stripped or changed.
 *
 * @param {string} text
 * @returns {{kind: 'own'|'path'|'id', path: string|null, host: string|null, repository: string|null, directory: string|null, version: string|null, entry: string|null} | null}
 */
export function parseFlowRef(text) {
  if (typeof text !== 'string' || !wellFormed(text)) return null
  if (text.startsWith(':')) return isEntry(text.slice(1)) ? made('own', { entry: text.slice(1) }) : null
  if ('./~'.includes(text[0] || '\0') && text) return path(text)
  return id(text)
}

/** Whether a text is a path or an id, as a flow is named by a person: `:ENTRY` alone is a flow's own. */
export const isFlowRef = (text) => {
  const read = parseFlowRef(text)
  return Boolean(read && read.kind !== 'own')
}

function made(kind, parts) {
  return { kind, path: null, host: null, repository: null, directory: null, version: null, entry: null, ...parts }
}

/** Whether a text is UTF-8 as it stands: no half of a surrogate pair by itself. */
function wellFormed(text) {
  return !/[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(text)
}

function isEntry(entry) {
  return entry.length > 0 && ENTRY_FIRST.has(entry[0]) && only(entry, ENTRY)
}

function path(text) {
  if (/\p{Cc}/u.test(text)) return null
  const colon = text.lastIndexOf(':')
  let place = text
  let entry = null
  if (colon >= 0 && !text.slice(colon + 1).includes('/')) {
    place = text.slice(0, colon)
    entry = text.slice(colon + 1)
  }
  if (!(place === '.' || place === '..' || PATH_STARTS.some((one) => place.startsWith(one)))) return null
  if (entry !== null && !isEntry(entry)) return null
  return made('path', { path: place, entry })
}

function id(text) {
  const slash = text.indexOf('/')
  if (slash < 0) return null
  const host = text.slice(0, slash)
  const rest = text.slice(slash + 1)
  const github = host === GITHUB
  if (!github && !isHost(host)) return null
  let where
  let version = null
  let entry = null
  let colon = false
  const at = rest.indexOf('@')
  if (at >= 0) {
    where = rest.slice(0, at)
    const after = rest.slice(at + 1)
    const cut = after.indexOf(':')
    version = cut >= 0 ? after.slice(0, cut) : after
    if (cut >= 0) {
      colon = true
      entry = after.slice(cut + 1)
    }
    if (!isVersion(version)) return null
  } else {
    const cut = rest.indexOf(':')
    where = cut >= 0 ? rest.slice(0, cut) : rest
    if (cut >= 0) {
      colon = true
      entry = rest.slice(cut + 1)
    }
  }
  if (colon && !isEntry(entry)) return null
  let repository
  let directory = null
  if (github) {
    const segments = where.split('/')
    if (!segments.every((one) => isSegment(one, true))) return null
    if (segments.length < 2 || segments[1].endsWith('.git')) return null
    repository = segments.slice(0, 2).join('/')
    directory = segments.slice(2).join('/') || null
  } else {
    const twice = where.indexOf('//')
    repository = twice >= 0 ? where.slice(0, twice) : where
    const within = twice >= 0 ? where.slice(twice + 2) : null
    const segments = [...repository.split('/'), ...(within === null ? [] : within.split('/'))]
    if (!segments.every((one) => isSegment(one, false))) return null
    directory = within
  }
  return made('id', { host, repository, directory, version, entry: colon ? entry : null })
}

function isHost(host) {
  const colon = host.indexOf(':')
  const name = colon >= 0 ? host.slice(0, colon) : host
  const port = colon >= 0 ? host.slice(colon + 1) : ''
  const labels = name.split('.')
  const fine = labels.every((one) => one && only(one, HOST_LABEL) && one[0] !== '-' && one[one.length - 1] !== '-')
  if (!fine || name === GITHUB) return false
  if (colon >= 0) return port.length >= 1 && port.length <= 5 && /^[0-9]+$/.test(port)
  return labels.length > 1 && LOWER.includes(labels[labels.length - 1][0])
}

function isSegment(segment, github) {
  return Boolean(segment) && only(segment, SEGMENT) && !['.', '..', '.git'].includes(segment) && !segment.startsWith('-') && !(github && segment.startsWith('~'))
}

function isVersion(version) {
  if (!version || version === '@' || version.startsWith('-') || version.endsWith('.') || version.includes('..') || version.includes('@{')) return false
  if (!version.split('/').every((one) => one && !one.startsWith('.') && !one.endsWith('.lock'))) return false
  return !chars(version).some((one) => NOT_IN_VERSION.has(one) || /\p{Cf}/u.test(one))
}

/**
 * Where a flow named by a reference is, as the page says it before it is loaded: the path, or
 * the host, repository, directory and version of an id. Null for what is no path and no id.
 *
 * @param {string} text
 * @returns {{path: string} | {host: string, repository: string, directory: string, version: string} | null}
 */
export function whereOf(text) {
  const read = parseFlowRef(text)
  if (!read || read.kind === 'own') return null
  if (read.kind === 'path') return { path: read.path }
  return { host: read.host, repository: read.repository, directory: read.directory || '', version: read.version || '' }
}

/**
 * A flow as a list names it: the last part of its path, or of the directory or repository of
 * its id, without its version; the text as it is for what is no reference.
 */
export function shortFlow(text) {
  const read = parseFlowRef(String(text || ''))
  if (!read || read.kind === 'own') return String(text || '')
  const place = read.kind === 'path' ? read.path : read.directory || read.repository
  const last = place.replace(/\/+$/, '').split('/').pop() || place
  return read.entry && read.entry !== 'main' ? `${last}:${read.entry}` : last
}

/**
 * An id at another version, its entry kept: '' for none, its default branch. The text as it is
 * for what is no id.
 */
export function atVersion(text, version) {
  const read = parseFlowRef(text)
  if (!read || read.kind !== 'id') return text
  const directory = read.directory === null ? '' : `${read.host === GITHUB ? '/' : '//'}${read.directory}`
  return `${read.host}/${read.repository}${directory}${version ? `@${version}` : ''}${read.entry === null ? '' : `:${read.entry}`}`
}
