import './files.mjs'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { test } from 'node:test'

import { FieldError, GIB, bytesRead, bytesSaid, configOf, fallbacks, fieldErrors, fieldsOf, summary, valueOf } from '../src/hmz/web/static/views/settings/runtimes-model.js'

const STATIC = new URL('../src/hmz/web/static/', import.meta.url)
const read = (path) => readFileSync(new URL(path, STATIC), 'utf8')

/** Every script of the page that is its own, by its path under `static`. */
const scripts = () =>
  readdirSync(STATIC, { recursive: true })
    .map(String)
    .filter((path) => path.endsWith('.js') && !/^(vendor|i18n)\//.test(path))

test('General is said to hold what it holds: the display and reporting, and neither Ai-chan nor side questions', () => {
  const about = /^\s*general: \{.*?about: (?:t\()?'([^']*)'/m.exec(read('views/settings.js'))?.[1]
  assert.equal(about, 'Display and reporting')
})

test('Settings has two groups, App and Daemon, and no page of a workspace', () => {
  const view = read('views/settings.js')
  const groups = [...view.matchAll(/^\s*\['(\w+)', t\('(\w+)'\)\],$/gm)].map((found) => found.slice(1))
  assert.deepEqual(groups, [
    ['app', 'App'],
    ['daemon', 'Daemon'],
  ])
  const pages = [...view.matchAll(/^\s*'?([\w-]+)'?: \{ group: '(\w+)'/gm)].map((found) => found.slice(1))
  assert.deepEqual(pages, [
    ['themes', 'app'],
    ['daemons', 'app'],
    ['notifications', 'app'],
    ['language', 'app'],
    ['general', 'daemon'],
    ['accounts', 'daemon'],
    ['nous', 'daemon'],
    ['runtimes', 'daemon'],
    ['env-drivers', 'daemon'],
    ['backup', 'daemon'],
    ['usage', 'daemon'],
  ])
  // Neither a daemon nor a workspace is picked in it: no control of it is a choice of one.
  assert.doesNotMatch(view, /h\('select'/)
  assert.doesNotMatch(view, /query\.get\(/)
})

test('Usage is two pages, one drawing: the daemon’s in Settings and a folder’s in its own settings', () => {
  const usage = (view) => [...read(view).matchAll(/^\s*usage: \{.*?label: t\('Usage'\).*?import\('([^']+)'\)/gm)].map((found) => found[1])
  assert.deepEqual(usage('views/settings.js'), ['./settings/usage.js'])
  assert.deepEqual(usage('views/workspace.js'), ['./settings/usage.js'])
})

test('a workspace’s settings hold Setup, Usage and Archived chats, and pick neither a folder nor a daemon', () => {
  const view = read('views/workspace.js')
  const pages = [...view.matchAll(/^\s*(\w+): \{ (folder: true, )?label: t\('([^']+)'\)/gm)].map((found) => [found[1], Boolean(found[2]), found[3]])
  assert.deepEqual(pages, [
    ['setup', true, 'Setup'],
    ['usage', true, 'Usage'],
    // The one page `No folder` has too.
    ['archived', false, 'Archived chats'],
  ])
  assert.doesNotMatch(view, /h\('select'|known\(|toDaemon|onto\(/)
})

test('the daemon shown is chosen at the foot of the sidebar and under Daemons, and nowhere else', () => {
  const calling = (pattern) => scripts().filter((path) => pattern.test(read(path))).sort()
  // What switches the page to another daemon: the sidebar's menu, and Daemons by `onto`.
  assert.deepEqual(calling(/\btoDaemon\(/), ['api.js', 'sidebar.js'])
  assert.deepEqual(calling(/\bonto\(/), ['app.js', 'views/settings/daemons.js'])
  // Who lists the daemons kept: those two, and Batch apply, which copies to them and shows none.
  assert.deepEqual(calling(/\bknown\(\)/), ['api.js', 'sidebar.js', 'views/settings.js', 'views/settings/daemons.js'])
  // No view reads a daemon out of its own query: one named there is the whole page's (api.js).
  assert.deepEqual(calling(/query\.get\('daemon'\)/), [])
  assert.deepEqual(calling(/\?daemon=/), [])
})

test('the daemon bar draws the daemon by its name alone, its host said only in its tooltip', () => {
  const bar = /function daemonBar\(\) \{[\s\S]*?\n\}\n/.exec(read('sidebar.js'))?.[0]
  assert.ok(bar)
  assert.match(bar, /h\('span', \{ class: 'side-daemon' \}, title\)/)
  assert.doesNotMatch(bar, /daemon-host|side-host/)
  assert.match(bar, /el\.title = \[named\(name\), hosts\.get\(name\)/)
  assert.doesNotMatch(read('style.css'), /\.side-host\b/)
})

test('a new epic and a new chat name no daemon and offer none', () => {
  for (const view of ['views/new.js', 'views/newchat.js', 'chips/environment.js', 'composer.js', 'views/search.js', 'views/flows.js', 'views/envs.js']) {
    const text = read(view)
    assert.doesNotMatch(text, /toDaemon|known\(\)|daemonChip|t\('Daemon'\)|t\('Connected to'\)/, view)
  }
})

test('a runtime falls back to any other, each offered as the `<driver>:<name>` the daemon takes', () => {
  const runtimes = [
    { driver: 'ssh', name: 'gpu' },
    { driver: 'ssh', name: 'spare' },
    { driver: 'docker', name: 'gpu' },
  ]
  // Another driver's is offered, one of the same name there too; itself never.
  assert.deepEqual(fallbacks(runtimes, 'ssh', 'gpu'), ['ssh:spare', 'docker:gpu'])
  // One not yet named is none of those saved.
  assert.deepEqual(fallbacks(runtimes, 'ssh', ''), ['ssh:gpu', 'ssh:spare', 'docker:gpu'])
  assert.deepEqual(fallbacks([], 'ssh', 'gpu'), [])
})


/**
 * A driver's config as pydantic's `model_json_schema()` writes it, with the hints of
 * `hmz.envdrivers.hints` beside its fields: every kind of field the form draws.
 */
const TOY = {
  title: 'ToyConfig',
  type: 'object',
  additionalProperties: false,
  $defs: { Speed: { enum: ['slow', 'fast'], title: 'Speed', type: 'string' } },
  properties: {
    name: { default: '', readOnly: true, title: 'Name', type: 'string' },
    later: { default: 0, title: 'Later', type: 'integer' },
    host: { default: '', label: 'Host', order: 0, title: 'Host', type: 'string', description: 'Where it is.\nMore of it.' },
    token: { default: '', label: 'Token', order: 1, secret: true, title: 'Token', type: 'string' },
    slots: { default: 2, label: 'Slots', order: 2, minimum: 0, title: 'Slots', type: 'integer' },
    on: { default: true, label: 'On', order: 3, title: 'On', type: 'boolean' },
    speed: { $ref: '#/$defs/Speed', default: 'slow', label: 'Speed', order: 4 },
    mode: { anyOf: [{ enum: ['a', 'b'], type: 'string' }, { type: 'null' }], default: null, order: 5, title: 'Mode' },
    memory: { default: 0, label: 'Memory', order: 6, title: 'Memory', type: 'integer' },
    tags: { default: [], items: { type: 'string' }, label: 'Tags', order: 7, title: 'Tags', type: 'array' },
    env: { additionalProperties: { type: 'string' }, label: 'Env', order: 8, title: 'Env', type: 'object' },
    key: { default: '', file: true, label: 'Key', order: 9, title: 'Key', type: 'string' },
    tls_dir: { default: '', file: true, order: 10, title: 'Tls Dir', type: 'string' },
    script: { default: '', textarea: true, label: 'Script', order: 11, title: 'Script', type: 'string' },
    ratio: { anyOf: [{ type: 'number' }, { type: 'null' }], default: null, order: 12, title: 'Ratio' },
    extra: { default: {}, order: 13, title: 'Extra', type: 'object', properties: { a: { type: 'integer' } } },
    workdir: { default: '', label: 'Workdir', title: 'Workdir', type: 'string' },
    fallback: { default: [], items: { type: 'string' }, title: 'Fallback', type: 'array' },
    made: { const: 'typed', default: 'typed', readOnly: true, title: 'Made', type: 'string' },
  },
}

test('a driver’s form is drawn from its config’s schema: each field by its type and hints, in their order', () => {
  const fields = fieldsOf(TOY)
  const drawn = (key) => fields.find((one) => one.key === key)
  // Ordered by `order`, one without after those with, as declared; neither its name, nor what
  // the daemon writes, nor Humanize's own fields, which the form draws apart.
  assert.deepEqual(
    fields.map((one) => one.key),
    ['host', 'token', 'slots', 'on', 'speed', 'mode', 'memory', 'tags', 'env', 'key', 'tls_dir', 'script', 'ratio', 'extra', 'later'],
  )
  assert.deepEqual(
    fields.map((one) => one.kind),
    ['text', 'secret', 'integer', 'boolean', 'enum', 'enum', 'bytes', 'list', 'pairs', 'file', 'file', 'textarea', 'number', 'json', 'integer'],
  )
  // A label hint over its name; a field with none called by its name, as words.
  assert.equal(drawn('host').label, 'Host')
  assert.equal(drawn('tls_dir').label, 'Tls dir')
  assert.equal(drawn('host').about, 'Where it is.\nMore of it.')
  // An enum by `$ref` and an optional one, by `anyOf` with null: its values, and nothing picked.
  assert.deepEqual(drawn('speed').options, ['slow', 'fast'])
  assert.equal(drawn('speed').value, 'slow')
  assert.deepEqual([drawn('mode').options, drawn('mode').optional, drawn('mode').value], [['a', 'b'], true, ''])
  assert.deepEqual([drawn('slots').value, drawn('slots').minimum], [2, 0])
  assert.equal(drawn('on').value, true)
  assert.equal(drawn('key').directory, false)
  assert.equal(drawn('tls_dir').directory, true)
  assert.equal(drawn('ratio').optional, true)
  // None for a driver whose host could not say.
  assert.deepEqual(fieldsOf(null), [])
})

test('a config is what the form holds, each as its field takes it; what is left empty is its default', () => {
  const fields = fieldsOf(TOY)
  const config = configOf(fields, {
    host: ' box ',
    token: 's3cret',
    slots: '4',
    on: false,
    speed: 'fast',
    mode: '',
    memory: '16',
    tags: ['a', 'b'],
    env: { A: '1' },
    key: '~/.ssh/k',
    tls_dir: '',
    script: 'line 1\nline 2',
    ratio: '',
    extra: '{"a": 1}',
    later: '',
  })
  assert.deepEqual(config, {
    host: 'box',
    token: 's3cret',
    slots: 4,
    on: false,
    speed: 'fast',
    mode: null,
    memory: 16 * GIB,
    tags: ['a', 'b'],
    env: { A: '1' },
    key: '~/.ssh/k',
    tls_dir: '',
    script: 'line 1\nline 2',
    ratio: null,
    extra: { a: 1 },
  })
  // A secret is never shown back: one left empty is the one the runtime edited has.
  assert.equal(configOf(fields, { token: '' }, { token: 'kept' }).token, 'kept')
  assert.equal(configOf(fields, { token: 'new' }, { token: 'kept' }).token, 'new')
  // What a field does not take is said of that field.
  const field = (key) => fields.find((one) => one.key === key)
  assert.throws(() => valueOf(field('slots'), '2.5'), (error) => error instanceof FieldError && error.key === 'slots' && error.wanted === 'a whole number')
  assert.throws(() => valueOf(field('memory'), 'lots'), (error) => error instanceof FieldError && error.wanted === 'a size')
  assert.throws(() => valueOf(field('extra'), '{'), (error) => error instanceof FieldError && error.wanted === 'JSON')
})

test('a size is written in GiB, or with a unit of its own, and kept in bytes', () => {
  assert.equal(bytesRead('16'), 16 * GIB)
  assert.equal(bytesRead('1.5'), 1.5 * GIB)
  assert.equal(bytesRead('512 MiB'), 512 * 2 ** 20)
  assert.equal(bytesRead('512M'), 512 * 2 ** 20)
  assert.equal(bytesRead('2T'), 2 * 2 ** 40)
  assert.equal(bytesRead('1024 B'), 1024)
  assert.ok(Number.isNaN(bytesRead('much')))
  assert.equal(bytesSaid(0), '')
  assert.equal(bytesSaid(16 * GIB), '16')
  assert.equal(bytesSaid(512 * 2 ** 20), '0.5')
  assert.equal(bytesSaid(100 * 2 ** 20), '100 MiB')
  assert.equal(bytesSaid(1000), '1000 B')
  // Said as it is read again.
  for (const bytes of [16 * GIB, 100 * 2 ** 20, 1000]) assert.equal(bytesRead(bytesSaid(bytes)), bytes)
})

test('what a driver’s Config refused is said under each field it is of, and the rest by the button', () => {
  const message = [
    'the runtime box cannot be read: 2 validation errors for ToyConfig',
    'slots',
    '  Input should be greater than or equal to 0 [type=greater_than_equal, input_value=-1, input_type=int]',
    '    For further information visit https://errors.pydantic.dev/2.12/v/greater_than_equal',
    'host',
    "  Value error, say the host [type=value_error, input_value='', input_type=str]",
  ].join('\n')
  assert.deepEqual(fieldErrors(message, ['host', 'slots']), {
    fields: { slots: 'Input should be greater than or equal to 0', host: 'say the host' },
    rest: 'the runtime box cannot be read',
  })
  // One of no field the form has, or no field at all, is said whole.
  assert.deepEqual(fieldErrors('There is no toy runtime called x.', ['host']), { fields: {}, rest: 'There is no toy runtime called x.' })
  const elsewhere = 'the runtime box cannot be read: 1 validation error for ToyConfig\nnope\n  Extra inputs are not permitted [type=extra_forbidden]'
  assert.deepEqual(fieldErrors(elsewhere, ['host']), { fields: {}, rest: elsewhere })
})

test('a runtime’s row says the fields it sets apart from its driver’s defaults, a secret never', () => {
  const fields = fieldsOf(TOY)
  assert.deepEqual(summary({ host: 'box', token: 'x', slots: 2, on: true, memory: 8 * GIB, made: 'typed' }, fields), ['Host box', 'Memory 8 GiB'])
  assert.deepEqual(summary({ tags: ['a', 'b'], env: { A: '1' }, speed: 'fast' }, fields), ['Speed fast', 'Tags a b', 'Env A=1'])
  assert.deepEqual(summary({}, fields), [])
})

test('what is left empty is left out where the config defaults it, null where it may be none, and an enum keeps its type', () => {
  const fields = fieldsOf({
    properties: {
      api_key: { anyOf: [{ type: 'string' }, { type: 'null' }], default: null, secret: true },
      region: { type: 'string' },
      zone: { type: 'string', default: 'a' },
      memory: { anyOf: [{ type: 'integer' }, { type: 'null' }], default: null },
      per_node: { enum: [1, 2, 4], type: 'integer', default: 1 },
      note: { type: 'string', default: '', textarea: true },
    },
  })
  assert.deepEqual(configOf(fields, { api_key: '', region: '', zone: '', memory: '', per_node: '2', note: '  two\nlines ' }), {
    api_key: null,
    zone: '',
    memory: null,
    per_node: 2,
    note: '  two\nlines ',
  })
  // A secret is taken as it is typed, spaces and all.
  assert.equal(configOf(fields, { api_key: ' k ' }).api_key, ' k ')
})
