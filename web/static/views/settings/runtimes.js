// The runtimes: a machine of any env backend -- an ssh host, a docker daemon, a Slurm cluster,
// or one of a backend installed since -- written down under a name an `-e` names. Each can be
// asked what it has, the way a run reaching it asks; a new one is written on a form drawn from
// its backend's config, as `runtimes.backends` gives its JSON Schema, whichever backend it is;
// and a backend that finds runtimes set up on the daemon's machine -- ssh, in the hosts an ssh
// config names -- is asked for them, each brought in as it found it. Over them all, always, the
// daemon's own machine: where work runs that names no runtime, which nothing here changes or
// removes.

import { kindSaid, learnKinds } from '../../chips/environment.js'
import { confirming } from '../../confirm.js'
import { acting, empty, fill, h, icon, iconButton, problem } from '../../dom.js'
import { t } from '../../i18n.js'
import { pathPicker } from '../../paths.js'
import { FieldError, bytesSaid, configOf, fallbacks, fieldErrors, fieldsOf, summary } from './runtimes-model.js'

const GIB = 2 ** 30

/** How a runtime came to be written down, as the page's language says it: one it does not know, as the daemon does. */
const MADE = { typed: t('typed@@runtime'), imported: t('imported@@runtime') }

/** What a field takes, as the page's language says it where what is typed in it is not that. */
const WANTED = { 'a whole number': t('Write a whole number.'), 'a number': t('Write a number.'), 'a size': t('Write a size, as 16 or 512 MiB.'), numbers: t('Write numbers.'), JSON: t('Write JSON.') }

export function draw(holder, query, parts, scope) {
  const listing = h('section', { class: 'panel', 'data-hmz': 'runtimes' }, h('p', { class: 'loading', role: 'status' }, t('Reading the runtimes…')))
  const writing = h('section', { class: 'panel', 'data-hmz': 'write-runtime' })
  const discovering = h('section', { class: 'panel', 'data-hmz': 'discover-runtimes' })
  fill(holder, listing, writing, discovering)
  /** What `runtimes.list` answered last. */
  let data = null
  /** Every backend a runtime may be written for, as `runtimes.backends` answered, by id. */
  let backends = new Map()
  /** The runtime the form edits, as `runtimes.list` holds it, or null for a new one. */
  let editing = null
  const checked = {}
  /** A workspace the page is of, whose `.hmz/backends` are searched too. */
  const within = scope.workspace ? { workspace: scope.workspace } : {}

  const shown = (answer) => {
    data = answer
    drawListing()
    drawWriting()
  }

  /** A backend's fields, as its form draws them: none for one that could not say. */
  const fieldsFor = (backend) => fieldsOf(backends.get(backend)?.schema || null)

  function drawListing() {
    const rows = data.runtimes.map((one) => {
      const key = `${one.backend}:${one.name}`
      const config = one.config || {}
      const said = summary(config, fieldsFor(one.backend))
      // How it was made, where its backend keeps that: as its config says, else as its schema defaults.
      const made = config.made || backends.get(one.backend)?.schema?.properties?.made?.default || ''
      return h(
        'tr',
        { 'data-hmz': 'runtime', 'data-backend': one.backend, 'data-name': one.name },
        h('td', { title: one.backend }, h('span', { class: 'row' }, icon(kindSaid(one.backend)[1]), kindSaid(one.backend)[0])),
        h('td', {}, h('b', {}, one.name), made ? h('div', { class: 'dim' }, MADE[made] || made) : null),
        h('td', { class: 'mono', 'data-label': t('Settings') }, said.length ? said.join(' · ') : h('span', { class: 'dim' }, t('as its backend defaults')), one.workdir ? h('div', { class: 'dim' }, one.workdir) : null),
        h('td', { 'data-label': t('Resources') }, checked[key] ? checkSaid(checked[key]) : h('span', { class: 'dim' }, t('not asked'))),
        h(
          'td',
          {},
          h(
            'div',
            { class: 'row' },
            acting(
              t('Check'),
              async () => {
                checked[key] = await scope.call('runtimes.check', { backend: one.backend, name: one.name, ...within })
                drawListing()
              },
              { kind: 'btn small quiet', busy: t('Asking…') },
            ),
            h('button', { class: 'btn small quiet', type: 'button', onclick: () => edit(one) }, t('Edit')),
            confirming({ label: t('Remove'), ask: t('Remove {name}?', { name: one.name }), yes: t('Remove'), small: true, act: async () => shown(await scope.call('runtimes.remove', { backend: one.backend, name: one.name })) }),
          ),
        ),
      )
    })
    fill(
      listing,
      // Each runtime written over the one of its name there, or added; none there taken away.
      h('header', {}, h('h2', {}, t('Runtimes')), scope.batch(() => data.runtimes.filter((one) => one.config).map(({ backend, name, config, workdir, fallback }) => ['runtimes.set', { backend, name, config, workdir, fallback, replace: true }]))),
      own(data.local, scope.name),
      rows.length
        ? h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, t('Backend')), h('th', {}, t('Name')), h('th', {}, t('Settings')), h('th', {}, t('Resources')), h('th', {}, ''))), h('tbody', {}, rows)))
        : empty(
            t('No other runtime yet.'),
            t(' Add a machine of any env backend -- an ssh host, a docker daemon, a cluster -- and an environment can be put on it.'),
            h('button', { class: 'btn primary', type: 'button', 'data-hmz': 'runtime-add', onclick: () => edit(null) }, t('Add runtime')),
          ),
    )
  }

  function edit(one) {
    editing = one
    drawWriting()
    writing.scrollIntoView({ behavior: 'smooth', block: 'start' })
    // A new one starts at its first field; one edited is read first.
    if (!one) writing.querySelector('#runtime-name')?.focus({ preventScroll: true })
  }

  /**
   * The form a runtime is written on: its backend and its name, then its backend's own fields
   * as its schema says them, then Humanize's own -- where it works and what it falls back to.
   * What its backend refuses is said under the field it is of.
   *
   * @param {object|null} [start] What a new one starts from instead of its backend's defaults:
   *   `{backend, name, config}`, as a backend found it.
   */
  function drawWriting(start = null) {
    const was = editing || start
    const usable = [...backends.values()].filter((one) => one.schema)
    const first = was ? was.backend : usable[0]?.id || ''
    const backend = h(
      'select',
      { id: 'runtime-backend', disabled: Boolean(editing) },
      [...backends.values()].map((one) => h('option', { value: one.id, selected: one.id === first, disabled: !one.schema && one.id !== first }, one.schema ? kindSaid(one.id)[0] : t('{name} (cannot be asked)', { name: kindSaid(one.id)[0] }))),
      // One saved of a backend that is gone since: edited all the same, its fields unknown.
      first && !backends.has(first) ? h('option', { value: first, selected: true }, t('{name} (not found)', { name: first })) : null,
    )
    const name = h('input', { type: 'text', id: 'runtime-name', value: was ? was.name : '', placeholder: 'gpu-box', required: true, disabled: Boolean(editing), autocomplete: 'off' })
    const about = h('p', { class: 'dim', 'data-hmz': 'runtime-backend-about' })
    const fields = h('div', { class: 'grid', 'data-hmz': 'runtime-fields' })
    /** Each field's input, by key: what reads it, and where what is wrong with it is said. */
    let inputs = {}
    let drawnFor = []
    const workdir = h('input', { type: 'text', id: 'runtime-workdir', value: was ? was.workdir || '' : '', placeholder: '~/work', autocomplete: 'off' })
    const workdirSaid = h('span', { class: 'hint bad', 'data-hmz': 'field-error', role: 'status' })
    const fallback = listEditor((was && was.fallback) || [], { id: 'runtime-fallback', options: () => fallbacks(data.runtimes, backend.value, name.value.trim()), none: t('No other runtime') })
    const drawFields = () => {
      const chosen = backends.get(backend.value)
      fill(about, chosen ? [chosen.description || '', chosen.error ? h('span', { class: 'bad' }, ` ${chosen.error}`) : null] : null)
      drawnFor = fieldsFor(backend.value)
      // Edited, or brought in as a backend found it: what it holds; else the backend's defaults.
      const config = was && was.backend === backend.value ? was.config || {} : null
      inputs = {}
      fill(
        fields,
        drawnFor.map((field) => {
          const made = control(field, config && field.key in config ? config[field.key] : field.value, { from: scope.name, kept: Boolean(editing) && field.key in (config || {}) })
          const wrong = h('span', { class: 'hint bad', 'data-hmz': 'field-error', role: 'status' })
          inputs[field.key] = { read: made.read, wrong }
          return h(
            'div',
            { class: ['field', made.wide && 'wide'], 'data-field': field.key },
            h('label', { for: `runtime-${field.key}` }, field.label),
            made.node,
            field.about ? h('span', { class: 'hint', title: field.about }, firstLine(field.about)) : null,
            wrong,
          )
        }),
      )
    }
    backend.addEventListener('change', drawFields)
    /** Says what is wrong with each field, by key, under it; what is of no field, by the button. */
    const wrongs = (said) => {
      for (const [key, input] of Object.entries(inputs)) input.wrong.textContent = said[key] || ''
      workdirSaid.textContent = said.workdir || ''
    }
    fill(
      writing,
      h('h2', {}, editing ? t('Edit {name}', { name: editing.name }) : t('New runtime')),
      h(
        'form',
        { class: 'form', onsubmit: (event) => event.preventDefault() },
        h('div', { class: 'row' }, h('div', { class: 'field' }, h('label', { for: 'runtime-backend' }, t('Backend')), backend), h('div', { class: 'field' }, h('label', { for: 'runtime-name' }, t('Name')), name)),
        about,
        fields,
        h('h3', { class: 'settings-group' }, t('Where it works')),
        h(
          'div',
          { class: 'grid' },
          h('div', { class: 'field' }, h('label', { for: 'runtime-workdir' }, t('Workdir')), workdir, h('span', { class: 'hint' }, t('Where an environment works that names no directory.')), workdirSaid),
          h('div', { class: ['field', 'wide'] }, h('label', { for: 'runtime-fallback' }, t('Falls back to')), fallback.node, h('span', { class: 'hint' }, t('Tried in this order where this one cannot hold an environment.'))),
        ),
        h(
          'div',
          { class: 'row' },
          acting(
            editing ? t('Save') : t('Add'),
            async () => {
              wrongs({})
              const raw = Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.read()]))
              // What the runtime edited holds, or what a backend found it holding: kept where the form shows none of it.
              const held = (was && was.backend === backend.value && was.config) || {}
              const schema = backends.get(backend.value)?.schema
              let config
              try {
                // A backend that cannot say what its fields are has its runtime written back as it was.
                config = schema ? { ...kept(schema, held), ...configOf(drawnFor, raw, held) } : { ...held }
              } catch (error) {
                if (!(error instanceof FieldError)) throw error
                wrongs({ [error.key]: WANTED[error.wanted] || error.message })
                throw new Error(t('A field is not what it takes.'))
              }
              try {
                const answer = await scope.call('runtimes.set', { backend: backend.value, name: name.value.trim(), config, workdir: workdir.value.trim(), fallback: fallback.read(), replace: Boolean(editing), ...within })
                editing = null
                shown(answer)
              } catch (error) {
                const { fields: said, rest } = fieldErrors(error.message, [...Object.keys(inputs), 'workdir'])
                if (!Object.keys(said).length) throw error
                wrongs(said)
                throw new Error(rest || t('A field is not what it takes.'))
              }
            },
            { kind: 'btn primary', busy: t('Saving…') },
          ),
          editing || start ? h('button', { class: 'btn quiet', type: 'button', onclick: () => ((editing = null), drawWriting()) }, t('Add a new one')) : null,
        ),
      ),
    )
    drawFields()
  }

  /**
   * Asking a backend that finds runtimes for those it finds, from where it looks by default or
   * where it is told: each it found ticked and brought in as it found it, or opened on the form
   * to be changed first. Offered for every backend that says it finds any.
   */
  function drawDiscovering() {
    const finders = [...backends.values()].filter((one) => one.discovers)
    if (!finders.length) return fill(discovering)
    const backend = h('select', { id: 'discover-backend', 'aria-label': t('Backend') }, finders.map((one) => h('option', { value: one.id }, kindSaid(one.id)[0])))
    const source = pathPicker({ value: '', files: true, label: t('Where it looks'), id: 'discover-source', from: scope.name, placeholder: t('Where it looks by default') })
    const found = h('div', { 'data-hmz': 'discovered', 'aria-live': 'polite' })
    const find = acting(
      t('Find'),
      async () => {
        const from = backend.value
        const answer = await scope.call('runtimes.discover', { backend: from, ...(source.value() ? { source: source.value() } : {}), ...within })
        drawFound(from, answer.found || [])
      },
      { kind: 'btn', busy: t('Looking…') },
    )
    function drawFound(from, list) {
      const fields = fieldsFor(from)
      const boxes = list.map((one) => ({ one, box: h('input', { type: 'checkbox', disabled: one.saved || !one.name, 'data-name': one.name }) }))
      fill(
        found,
        list.length
          ? [
              h(
                'div',
                { class: 'form' },
                boxes.map(({ one, box }) =>
                  h(
                    'div',
                    { class: 'row', 'data-hmz': 'discovered-one' },
                    h('label', { class: 'check' }, box, h('b', { class: 'mono' }, one.name || t('(no name)')), h('span', { class: 'dim' }, [summary(one.config, fields).join(' · '), one.saved ? t('saved') : ''].filter(Boolean).join(' · '))),
                    one.name && !one.saved ? h('button', { class: 'btn small quiet', type: 'button', onclick: () => openFound(from, one) }, t('Edit first')) : null,
                  ),
                ),
              ),
              h(
                'p',
                { class: 'row' },
                acting(
                  t('Add picked'),
                  async () => {
                    const picked = boxes.filter(({ box }) => box.checked).map(({ one }) => one)
                    if (!picked.length) return
                    // Each brought in on its own: one refused leaves those before it brought in, and is said.
                    const added = []
                    let refused = null
                    for (const one of picked) {
                      try {
                        shown(await scope.call('runtimes.set', { backend: from, name: one.name, config: one.config, ...within }))
                        added.push(one)
                      } catch (error) {
                        refused ||= new Error(`${one.name}: ${error.message}`)
                      }
                    }
                    drawFound(from, list.map((one) => (added.includes(one) ? { ...one, saved: true } : one)))
                    if (refused) throw refused
                  },
                  { kind: 'btn primary', busy: t('Adding…') },
                ),
              ),
            ]
          : h('p', { class: 'dim' }, t('It found none.')),
      )
    }
    const openFound = (from, one) => {
      editing = null
      drawWriting({ backend: from, name: one.name, config: one.config, workdir: '', fallback: [] })
      writing.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
    fill(
      discovering,
      h('h2', {}, t('Find runtimes')),
      h('p', { class: 'dim' }, t('Some backends find the runtimes already set up on the daemon’s machine, as SSH finds the hosts of an SSH config.')),
      h('div', { class: 'row' }, h('div', { class: 'field' }, h('label', { for: 'discover-backend' }, t('Backend')), backend), h('div', { class: 'field' }, h('label', { for: 'discover-source' }, t('Where it looks')), source.node), find),
      found,
    )
  }

  Promise.all([scope.call('runtimes.list'), scope.call('runtimes.backends', within)])
    .then(([answer, described]) => {
      backends = new Map(described.backends.map((one) => [one.id, one]))
      learnKinds(described.backends)
      shown(answer)
      drawDiscovering()
    })
    .catch((error) => fill(listing, problem(error)))
}

/**
 * What a runtime's config holds that only its backend writes -- `made`, say -- which no field of
 * the form shows and the form keeps as it was.
 */
const kept = (schema, config) => Object.fromEntries(Object.entries(config || {}).filter(([key]) => key !== 'name' && schema.properties?.[key]?.readOnly))

/** The first line of what a field is, which is what a form has the room to say under it. */
const firstLine = (text) => String(text).split('\n')[0]

/**
 * The daemon's own machine, first of the list and always there: what it is called, what it is
 * and has, and that work runs on it unless a runtime is picked. A daemon that does not say what
 * its machine is -- an older one -- is still said to have it.
 */
function own(local, daemon) {
  const has = local
    ? [local.host, [local.system === 'Darwin' ? 'macOS' : local.system, local.machine].filter(Boolean).join(' '), local.cpus ? t('{n} cpu', { n: local.cpus }) : '', local.memory ? `${Math.round(local.memory / GIB)} GiB` : ''].filter(Boolean)
    : []
  return h(
    'div',
    { class: 'runtime-local', 'data-hmz': 'runtime-local' },
    icon('home'),
    h(
      'div',
      {},
      h('p', { class: 'runtime-local-name' }, h('b', {}, daemon === 'local' ? t('This machine') : t('{name}’s own machine', { name: daemon })), h('span', { class: 'chip' }, t('Built in'))),
      has.length ? h('p', { class: 'mono', 'data-hmz': 'runtime-local-has' }, has.join(' · ')) : null,
      h('p', { class: 'dim' }, t('Chats and epics run here unless you pick another runtime. It is always here: there is nothing to edit or remove.')),
    ),
  )
}

/**
 * What a runtime said when it was asked what it has, the same for every backend: what its check
 * found -- its CPUs, memory, GPUs and how many of them are free, nodes, container runtimes,
 * version, home -- and what it is short of; or why it could not be reached.
 */
export function checkSaid(answer) {
  if (!answer.reached) return h('span', { class: 'bad', 'data-hmz': 'check-said' }, answer.said || t('it did not answer'))
  const gpus = answer.gpus || []
  const has = [
    answer.cpus ? t('{n} cpu', { n: answer.cpus }) : '',
    answer.memory ? `${Math.round(answer.memory / GIB)} GiB` : '',
    gpus.length ? (answer.usable ? t('{usable} of {n} gpu', { usable: answer.usable.length, n: gpus.length }) : t('{n} gpu', { n: gpus.length })) : '',
    answer.gpu_memory ? t('{size} each', { size: `${bytesSaid(answer.gpu_memory)}${/^[\d.]+$/.test(bytesSaid(answer.gpu_memory)) ? ' GiB' : ''}` }) : '',
    (answer.nodes || []).length ? t('{n} nodes', { n: answer.nodes.length }) : '',
    (answer.runtimes || []).length ? answer.runtimes.join(', ') : '',
    answer.version,
  ].filter(Boolean)
  return h(
    'div',
    { 'data-hmz': 'check-said' },
    h('span', { class: 'ok' }, '✔ '),
    has.join(' · ') || t('answered@@probe'),
    answer.home ? h('div', { class: 'dim mono' }, answer.home) : null,
    (answer.short || []).length ? h('div', { class: 'bad' }, t('short of: {what}', { what: answer.short.join(', ') })) : null,
  )
}

/**
 * One field of a runtime, drawn as its kind says: what it is picked or written in, and what
 * reads it back as its input holds it -- text, a checkbox's state, a list, names and values --
 * which `configOf` makes the value its config holds.
 *
 * @param {object} field As `fieldsOf` says it.
 * @param {unknown} value What it holds now.
 * @param {{from: string, kept: boolean}} how Whose machine a path is of; whether the runtime
 *   edited holds a value of it already, which a secret never shows.
 * @returns {{node: HTMLElement, read: () => unknown, wide?: boolean}}
 */
function control(field, value, { from, kept }) {
  const id = `runtime-${field.key}`
  const text = value === null || value === undefined ? '' : String(value)
  switch (field.kind) {
    case 'secret': {
      // Never shown back: left empty, the one kept stays.
      const input = h('input', { id, type: 'password', autocomplete: 'off', spellcheck: 'false', placeholder: kept ? t('Left empty, kept as it is') : '' })
      return { node: input, read: () => input.value }
    }
    case 'textarea': {
      const input = h('textarea', { id, rows: '4', spellcheck: 'false' }, text)
      input.value = text
      return { node: input, read: () => input.value, wide: true }
    }
    case 'json': {
      const said = value && typeof value === 'object' && Object.keys(value).length ? JSON.stringify(value, null, 2) : ''
      const input = h('textarea', { id, rows: '4', spellcheck: 'false', class: 'mono', placeholder: '{}' }, said)
      input.value = said
      return { node: input, read: () => input.value, wide: true }
    }
    case 'file': {
      const picked = pathPicker({ value: text, files: !field.directory, label: field.label, id, from })
      return { node: picked.node, read: () => picked.value() }
    }
    case 'boolean': {
      const input = h('input', { id, type: 'checkbox', checked: Boolean(value) })
      return { node: h('span', { class: 'check' }, input, h('span', {}, t('On'))), read: () => input.checked }
    }
    case 'enum': {
      const input = h(
        'select',
        { id },
        field.optional || !field.options.includes(text) ? h('option', { value: '', selected: !text }, t('Not set')) : null,
        field.options.map((one) => h('option', { value: one, selected: one === text }, one)),
      )
      return { node: input, read: () => input.value }
    }
    case 'bytes': {
      const input = h('input', { id, type: 'text', inputmode: 'decimal', value: bytesSaid(Number(value) || 0), placeholder: t('GiB, or 512 MiB'), autocomplete: 'off' })
      return { node: input, read: () => input.value }
    }
    case 'integer':
    case 'number': {
      const input = h('input', { id, type: 'number', step: field.kind === 'integer' ? '1' : 'any', min: field.minimum ?? null, max: field.maximum ?? null, value: text })
      return { node: input, read: () => input.value }
    }
    case 'list': {
      const listed = listEditor(Array.isArray(value) ? value : [], { id, options: field.options ? () => field.options : null })
      return { node: listed.node, read: listed.read, wide: true }
    }
    case 'pairs': {
      const pairs = pairing(value && typeof value === 'object' ? value : {}, id)
      return { node: pairs.node, read: pairs.read, wide: true }
    }
    default: {
      const input = h('input', { id, type: 'text', value: text, autocomplete: 'off', spellcheck: 'false' })
      return { node: input, read: () => input.value }
    }
  }
}

/**
 * A list a row at a time, in order: each picked from what there is to pick, or written; moved
 * up, down and taken away; and one more added.
 */
function listEditor(values, { id, options = null, placeholder = '', none = '' }) {
  const rows = h('div', { class: 'list-rows', id, 'data-hmz': 'list-editor' })
  const add = h('button', { class: 'btn small quiet', type: 'button' }, icon('plus'), t('Add'))
  const node = h('div', { class: 'list-editor' }, rows, add)
  const row = (value) => {
    const choices = options ? options() : null
    const input = choices
      ? h('select', { 'aria-label': t('Value') }, [...new Set([...choices, value].filter(Boolean))].map((one) => h('option', { value: one, selected: one === value }, one)))
      : h('input', { type: 'text', value, placeholder, 'aria-label': t('Value') })
    const line = h(
      'div',
      { class: 'list-row' },
      input,
      iconButton('down', t('Move down'), { class: 'small', onclick: () => line.nextElementSibling && line.nextElementSibling.after(line) }),
      iconButton('close', t('Remove'), { class: 'small', onclick: () => line.remove() }),
    )
    rows.append(line)
  }
  for (const one of values) row(String(one))
  add.addEventListener('click', () => {
    const choices = options ? options() : null
    if (choices && !choices.length) return
    row(choices ? choices.find((one) => !read().includes(one)) || choices[0] : '')
    rows.lastElementChild.querySelector('input, select').focus()
  })
  if (options && !options().length && none) add.after(h('span', { class: 'hint' }, none))
  const read = () => [...rows.querySelectorAll('input, select')].map((one) => one.value.trim()).filter(Boolean)
  return { node, read }
}

/** Names and their values, a pair a row: one more added, any taken away. */
function pairing(values, id) {
  const rows = h('div', { class: 'list-rows', id, 'data-hmz': 'pair-editor' })
  const add = h('button', { class: 'btn small quiet', type: 'button' }, icon('plus'), t('Add'))
  const row = (key, value) => {
    const line = h(
      'div',
      { class: 'list-row' },
      h('input', { type: 'text', value: key, placeholder: t('Name'), 'aria-label': t('Name'), class: 'pair-key' }),
      h('input', { type: 'text', value, placeholder: t('Value'), 'aria-label': t('Value'), class: 'pair-value' }),
      iconButton('close', t('Remove'), { class: 'small', onclick: () => line.remove() }),
    )
    rows.append(line)
  }
  for (const [key, value] of Object.entries(values)) row(key, String(value))
  add.addEventListener('click', () => {
    row('', '')
    rows.lastElementChild.querySelector('input').focus()
  })
  return {
    node: h('div', { class: 'list-editor' }, rows, add),
    read: () => Object.fromEntries([...rows.children].map((line) => [line.querySelector('.pair-key').value.trim(), line.querySelector('.pair-value').value.trim()]).filter(([key]) => key)),
  }
}
