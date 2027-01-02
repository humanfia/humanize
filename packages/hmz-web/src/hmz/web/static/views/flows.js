// The flows, as `/flow` shows them in the terminal interface: a field to name one by its path or
// its id, and a card for each flow the catalogue lists (`catalog.list`) -- the public one, or the
// one the address names by its id --, with its id, what it is and its versions, and what the
// catalogue could not read, and why. Nothing is installed: the catalogue is for looking alone, and
// nothing it lists is fetched or run by reading it. One opened is shown from its hmz.toml alone
// (`flows.get` without `load`): its name, what it is, its ref and its entries, with `New epic`;
// and `Load`, beside which stands where it is, the machine, and that its code runs there as you,
// outside the sandbox. Pressed, what its code declares is read and shown, with what was fetched.
// The page is the daemon's and no folder's: it names, picks and depends on no workspace.

import { unread } from '../again.js'
import { call, given, hash, poll } from '../api.js'
import { covered, stays } from '../app.js'
import { empty, fill, h, icon, permitted, problem } from '../dom.js'
import { fetchedSaid, loadSaid } from '../flow-load.js'
import { atVersion, shortFlow } from '../flowrefs.js'
import { t } from '../i18n.js'
import { harnessName, naming } from '../names.js'
import { afterPress } from '../press.js'
import { bar } from '../shell.js'
import { copy, menuOn } from '../ui.js'

/** How often what the catalogue lists is read again while the page is open, in milliseconds. */
const CATALOG_EVERY = 600000

export function mount(root, { query }) {
  let chosen = query.get('flow') || ''
  const catalog = query.get('catalog') || ''
  const field = h('input', { type: 'text', class: 'input mono', 'aria-label': t('A path or an id'), placeholder: t('A path or an id'), spellcheck: 'false', autocomplete: 'off', value: chosen })
  const named = h('form', { class: 'row flow-named', 'data-hmz': 'flow-named' }, field, h('button', { class: 'btn', type: 'submit' }, t('Show')))
  named.addEventListener('submit', (event) => {
    event.preventDefault()
    const text = field.value.trim()
    if (text) show(text)
  })
  const said = h('div', { class: 'flows-said', 'aria-live': 'polite' })
  const list = h('div', { class: 'gallery', 'data-hmz': 'flows' }, h('p', { class: 'loading', role: 'status' }, t('Reading the catalogue…')))
  const shown = h('section', { class: 'flow-detail', 'aria-live': 'polite', hidden: true })
  const page = h('div', { class: 'view-pad wide' }, named, said, shown, list)
  fill(root, h('div', { class: 'view' }, bar({ title: t('Flows') }), h('div', { class: 'view-scroll' }, page)))

  /** Whether the page was left: what is still being read draws nothing. */
  let left = false
  // What was read is drawn once no press is on a card.
  const listed = afterPress(list, (data, error) => drawCatalog(data, error))

  /**
   * What the catalogue lists, read now and seldom after: its repository is fetched as an id is,
   * which asks its host, and nothing it lists is fetched.
   */
  const stop = poll('catalog.list', given({ catalog }), CATALOG_EVERY, (data, error) => listed(data, error))

  /** Puts what a card or the field opened over the cards, or, of nothing, nothing. */
  function put(...made) {
    shown.hidden = !made.length
    fill(shown, ...made)
  }

  /** Where an epic of the flow is started. */
  const newEpic = (flow) => hash(`/new?flow=${encodeURIComponent(flow)}`)

  function drawCatalog(data, error) {
    if (!data) {
      fill(list, error ? problem(error) : h('p', { class: 'loading', role: 'status' }, t('Reading the catalogue…')))
      return
    }
    const skipped = skippedOf(data.skipped || [])
    const head = h('h2', { class: 'kicker', 'data-hmz': 'catalog' }, t('Catalogue'), ' ', h('span', { class: 'mono dim' }, data.catalog))
    if (!data.flows.length) {
      fill(list, head, empty(t('This catalogue lists no flow.'), t(' Name a flow by its path or its id above.')), skipped)
      return
    }
    fill(
      list,
      head,
      h(
        'div',
        { class: 'cards' },
        data.flows.map((one) => {
          const card = h(
            'button',
            { class: ['card', one.id === chosen && 'chosen'], type: 'button', 'data-flow': one.id, 'aria-pressed': String(one.id === chosen) },
            h('span', { class: 'card-mark', 'aria-hidden': 'true' }, shortFlow(one.id).slice(0, 1).toUpperCase()),
            h('span', { class: 'card-name' }, shortFlow(one.id), one.versions.length ? h('span', { class: 'node-tag version' }, one.versions[0]) : null),
            h('span', { class: 'card-about mono dim' }, one.id),
            one.description ? h('span', { class: 'card-about' }, one.description) : null,
          )
          card.addEventListener('click', () => show(one.id, one))
          return menuOn(card, () => [
            { head: one.id },
            { label: t('New epic'), glyph: 'new', href: newEpic(one.id) },
            { label: t('Show'), glyph: 'open', act: () => show(one.id, one) },
            '-',
            { label: t('Copy id'), glyph: 'copy', act: () => copy(one.id, t('Id copied')) },
          ])
        }),
      ),
      skipped,
    )
  }

  /** What the catalogue could not read, and why, folded under how many. Nothing, for nothing skipped. */
  function skippedOf(skipped) {
    if (!skipped.length) return null
    return h(
      'details',
      { class: 'skipped', 'data-hmz': 'flows-skipped' },
      h('summary', {}, t('{n} skipped', { n: skipped.length })),
      h('ul', { class: 'tree' }, skipped.map((one) => h('li', { 'data-hmz': 'skipped' }, h('span', { class: 'mono' }, one.at), h('div', { class: 'dim' }, one.why)))),
    )
  }

  /**
   * Shows a flow, named by a path or an id, from its hmz.toml alone: nothing of it is fetched or
   * run. `listing` is what the catalogue says of it, whose versions are offered.
   */
  async function show(name, listing = null) {
    chosen = name
    field.value = name
    // Read again under a dialog opened over it, the address is the dialog's own.
    if (!covered()) stays({ flow: name, catalog })
    for (const card of list.querySelectorAll('.card')) {
      card.classList.toggle('chosen', card.dataset.flow === name)
      card.setAttribute('aria-pressed', String(card.dataset.flow === name))
    }
    put(h('p', { class: 'loading', role: 'status' }, t('Reading {name}…', { name })))
    let flow
    try {
      flow = await call('flows.get', { flow: name })
    } catch (error) {
      if (chosen === name) put(unread(error, () => show(name, listing)))
      return
    }
    // Another flow was chosen while this one was read: what it says is no longer asked for.
    if (chosen !== name || left) return
    const declared = h('div', { 'data-hmz': 'flow-declared' })
    const loading = h('div', { class: 'row', 'data-hmz': 'flow-load-row' })
    const load = h('button', { class: 'btn', type: 'button', 'data-hmz': 'flow-load' }, t('Load'))
    load.addEventListener('click', () => loads(name, declared, loading, load))
    fill(loading, load, loadSaid(name))
    // A flow the catalogue lists is started at the version picked, its newest first.
    const version = listing && listing.versions.length ? h('select', { 'aria-label': t('Version of {name}', { name: shortFlow(name) }), 'data-hmz': 'flow-version' }, h('option', { value: '' }, t('Its default branch')), listing.versions.map((one) => h('option', { value: one }, one))) : null
    const start = h('a', { class: 'btn primary', href: newEpic(name), 'data-hmz': 'flow-new' }, icon('new'), t('New epic'))
    version?.addEventListener('change', () => {
      start.href = newEpic(atVersion(name, version.value))
    })
    put(
      h('header', {}, h('div', {}, h('div', { class: 'kicker' }, t('flow')), h('h2', {}, flow.name || shortFlow(name))), h('div', { class: 'row' }, version, start)),
      flow.description ? h('p', { class: 'prose' }, flow.description) : null,
      h(
        'dl',
        { class: 'facts' },
        h('dt', {}, t('ref')),
        h('dd', { class: 'mono', 'data-hmz': 'flow-ref' }, flow.ref),
        (flow.entries || []).length
          ? [
              h('dt', {}, t('entries')),
              h(
                'dd',
                { 'data-hmz': 'entries' },
                flow.entries.map((one) => h('div', {}, h('b', { class: 'mono' }, `:${one.key}`), one.name && one.name !== one.key ? ` ${one.name}` : null, one.description ? h('span', { class: 'dim' }, ` — ${one.description}`) : null)),
              ),
            ]
          : null,
      ),
      loading,
      declared,
    )
  }

  /** Loads a flow, by the press: fetched where it is named by an id, and its code run to read what it declares. */
  async function loads(name, declared, loading, load) {
    load.disabled = true
    fill(declared, h('p', { class: 'loading', role: 'status' }, t('Loading {name}…', { name: shortFlow(name) })))
    let flow
    try {
      flow = await call('flows.get', { flow: name, load: true })
    } catch (error) {
      load.disabled = false
      if (chosen === name && !left) fill(declared, problem(error))
      return
    }
    if (chosen !== name || left) return
    loading.remove()
    if (flow.unknown) {
      fill(declared, h('p', { class: 'note', 'data-hmz': 'flow-unknown' }, t('What this flow declares is told once an epic of it has started.')))
      return
    }
    const params = Object.entries((flow.params && flow.params.properties) || {})
    fill(
      declared,
      fetchedSaid(flow.fetched),
      h(
        'dl',
        { class: 'facts' },
        h('dt', {}, t('resumable')),
        h('dd', {}, flow.resumable ? t('yes') : t('no')),
        h('dt', {}, t('agents')),
        h('dd', {}, flow.agents.length ? flow.agents.map((role) => h('div', {}, h('b', {}, role.name), role.auto ? h('span', { class: 'dim' }, t(' (a person, answering here)')) : null, role.harness ? [' ', naming(h('span', { class: 'chip', title: role.harness }), (el) => fill(el, harnessName(role.harness)))] : null, role.auto ? null : h('div', { class: 'dim' }, permitted(role.permission)))) : '—'),
        h('dt', {}, t('environments')),
        h('dd', {}, flow.envs.length ? flow.envs.map((role) => h('div', {}, h('b', {}, role.name), role.auto ? h('span', { class: 'dim' }, t(' (the folder the epic runs in)')) : null, !role.auto && role.driver ? [' ', h('span', { class: 'chip', title: role.driver }, role.driver)] : null)) : '—'),
        h('dt', {}, t('params')),
        h('dd', {}, params.length ? params.map(([key, one]) => h('div', {}, one.title ? h('b', { title: key }, one.title) : h('b', { class: 'mono' }, key), one.description ? h('span', { class: 'dim' }, ` — ${one.description}`) : null)) : t('none')),
      ),
    )
  }

  if (chosen) show(chosen)
  return () => {
    left = true
    stop()
  }
}
