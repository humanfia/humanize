// The env drivers: what a runtime, and an `-e`, may be of. Each found on the daemon's machine --
// shipped with hmz, installed for its user or from a flowverse. Each row shows where
// it was found, its id, what an environment of it may ask for
// (its mixins) and which pool it draws from, and why it cannot be used where it cannot: its
// host would not start, or its dependencies are not installed yet. One is installed from a
// directory or an archive on the daemon's machine, a git URL, an https archive or a flowverse
// (`@<verse>/<id>`). Project sources appear under skipped. Only the installed copies are active.

import { unread } from '../../again.js'
import { kindSaid, learnKinds } from '../../chips/environment.js'
import { confirming } from '../../confirm.js'
import { acting, empty, fill, h, icon, runsAsYou } from '../../dom.js'
import { t } from '../../i18n.js'
import { toast } from '../../ui.js'

/** Where a driver was found, as the page's language says it. */
const ORIGINS = { builtin: t('Built in'), user: t('Installed'), flowverse: t('Flowverse') }

/** What an environment of a driver may ask it for, as the page's language says it. */
const MIXINS = { cpu: t('CPU'), memory: t('Memory'), gpu: t('GPU'), image: t('Image@@container') }

export function draw(holder, query, parts, scope) {
  const listing = h('section', { class: 'panel', 'data-hmz': 'env-drivers' }, h('p', { class: 'loading', role: 'status' }, t('Reading the env drivers…')))
  const installing = h('section', { class: 'panel', 'data-hmz': 'install-env-driver' })
  fill(holder, listing, installing)
  const within = scope.workspace ? { workspace: scope.workspace } : {}
  /** Why each driver's host could not be asked, by id, as `machines.drivers` said. */
  let errors = {}
  /** Each driver listed now, with the cell that says how it stands. */
  let states = []
  /** How often it was asked why: an answer to an earlier time is dropped. */
  let asked = 0

  /** How a driver stands: ready, or why it is not. */
  const stateOf = (one) => {
    const why = errors[one.id] || (one.ready ? '' : t('Its dependencies are not installed.'))
    return why ? h('span', { class: 'bad', 'data-hmz': 'env-driver-error' }, why) : h('span', { class: 'ok' }, t('Ready'))
  }

  /**
   * Reads why each driver could not be asked, which only starting it says and which takes a
   * while: said, once read, in the rows there are by then, a question asked in one left open.
   */
  const ask = () => {
    const mine = ++asked
    return scope.call('machines.drivers', within).then(
      (described) => {
        if (mine !== asked) return
        errors = Object.fromEntries(described.env_drivers.filter((one) => one.error).map((one) => [one.id, one.error]))
        for (const { one, cell } of states) fill(cell, stateOf(one))
      },
      () => {},
    )
  }

  function drawListing(data) {
    learnKinds(data.env_drivers)
    states = data.env_drivers.map((one) => ({ one, cell: h('td', { 'data-label': t('State') }, stateOf(one)) }))
    const rows = states.map(({ one, cell }) => {
      const removable = one.origin === 'user' || one.origin === 'flowverse'
      const handle = one.origin === 'flowverse' ? `@${one.verse}/${one.id}` : one.id
      return h(
        'tr',
        { 'data-hmz': 'env-driver', 'data-id': one.id, 'data-origin': one.origin },
        // What it is said in a line its name keeps for whoever points at it; where one shipped with hmz is, nobody asks.
        h('td', { title: one.description || null }, h('span', { class: 'row' }, icon(kindSaid(one.id)[1]), h('b', {}, one.name || one.id)), h('div', { class: 'dim mono' }, one.id)),
        h(
          'td',
          { 'data-label': t('Source'), title: one.at },
          ORIGINS[one.origin] || one.origin,
          one.verse ? h('div', { class: 'dim' }, `@${one.verse}`) : null,
          one.installed && one.installed.version ? h('div', { class: 'dim' }, one.installed.version) : null,
          one.origin === 'builtin' ? null : h('div', { class: 'dim mono', style: { overflowWrap: 'anywhere' } }, one.at),
        ),
        h('td', { 'data-label': t('Mixins') }, (one.env_mixins || []).map((each) => MIXINS[each] || each).join(', ') || h('span', { class: 'dim' }, t('none@@mixins'))),
        h('td', { 'data-label': t('Pool') }, one.pool),
        cell,
        h(
          'td',
          {},
          removable
            ? confirming({
                label: t('Remove'),
                ask: t('Remove {name}?', { name: handle }),
                yes: t('Remove'),
                small: true,
                act: async () => {
                  const answer = await scope.call('envdrivers.remove', { id: handle, ...within })
                  toast(answer.said)
                  drawListing(answer)
                  ask()
                },
              })
            : null,
        ),
      )
    })
    fill(
      listing,
      h('header', {}, h('h2', {}, t('Env drivers'))),
      rows.length
        ? h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, t('Driver')), h('th', {}, t('Source')), h('th', {}, t('Mixins')), h('th', {}, t('Pool')), h('th', {}, t('State')), h('th', {}, ''))), h('tbody', {}, rows)))
        : empty(t('No env driver.'), ''),
      (data.skipped || []).length
        ? h(
            'div',
            { 'data-hmz': 'env-drivers-skipped' },
            h('h3', {}, t('Skipped')),
            h('ul', {}, data.skipped.map((one) => h('li', {}, h('span', { class: 'mono' }, one.at), ' ', h('span', { class: 'bad' }, one.why)))),
          )
        : null,
    )
  }

  function drawInstalling() {
    const source = h('input', { type: 'text', id: 'env-driver-source', placeholder: 'git+https://example.com/toy-driver.git', autocomplete: 'off', spellcheck: 'false' })
    const version = h('input', { type: 'text', id: 'env-driver-version', placeholder: t('The default'), autocomplete: 'off', spellcheck: 'false' })
    fill(
      installing,
      h('h2', {}, t('Install an env driver')),
      h('p', { class: 'dim' }, t('A directory or an archive on the daemon’s machine, git+<url>[@<ref>][#<dir>], an https:// archive, or @<verse>/<id> out of a flowverse.')),
      runsAsYou(),
      h(
        'form',
        { class: 'form', onsubmit: (event) => event.preventDefault() },
        h('div', { class: 'grid' }, h('div', { class: 'field wide' }, h('label', { for: 'env-driver-source' }, t('Source')), source), h('div', { class: 'field' }, h('label', { for: 'env-driver-version' }, t('Version')), version, h('span', { class: 'hint' }, t('Only of a flowverse’s.')))),
        h(
          'div',
          { class: 'row' },
          acting(
            t('Install'),
            async () => {
              const from = source.value.trim()
              if (!from) throw new Error(t('Say where it is installed from.'))
              const answer = await scope.call('envdrivers.install', { source: from, ...(version.value.trim() ? { version: version.value.trim() } : {}), ...within })
              toast(answer.said)
              source.value = ''
              version.value = ''
              drawListing(answer)
              ask()
            },
            { kind: 'btn primary', busy: t('Installing…') },
          ),
        ),
      ),
    )
  }

  const reads = () => scope
    .call('envdrivers.list', within)
    .then((data) => {
      drawListing(data)
      drawInstalling()
      ask()
    })
    .catch((error) => fill(listing, unread(error, reads)))
  reads()
}
