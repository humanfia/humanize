// The env backends: what a runtime, and an `-e`, may be of. Each found on the daemon's machine --
// shipped with hmz, installed for its user, out of a flowverse, or of a workspace's own
// `.hmz/backends` -- with where it was found, its id, what an environment of it may ask for
// (its mixins) and which pool it draws from, and why it cannot be used where it cannot: its
// host would not start, or its dependencies are not installed yet. One is installed from a
// directory or an archive on the daemon's machine, a git URL, an https archive or a flowverse
// (`@<verse>/<id>`), and one installed is removed; one shipped with hmz, or a workspace's, is
// neither.

import { kindSaid, learnKinds } from '../../chips/environment.js'
import { confirming } from '../../confirm.js'
import { acting, empty, fill, h, icon, problem } from '../../dom.js'
import { t } from '../../i18n.js'
import { toast } from '../../ui.js'

/** Where a backend was found, as the page's language says it. */
const ORIGINS = { builtin: t('Built in'), user: t('Installed'), flowverse: t('Flowverse'), local: t('Workspace') }

/** What an environment of a backend may ask it for, as the page's language says it. */
const MIXINS = { cpu: t('CPU'), memory: t('Memory'), gpu: t('GPU'), image: t('Image@@container') }

export function draw(holder, query, parts, scope) {
  const listing = h('section', { class: 'panel', 'data-hmz': 'backends' }, h('p', { class: 'loading', role: 'status' }, t('Reading the env backends…')))
  const installing = h('section', { class: 'panel', 'data-hmz': 'install-backend' })
  fill(holder, listing, installing)
  const within = scope.workspace ? { workspace: scope.workspace } : {}
  /** Why each backend's host could not be asked, by id, as `runtimes.backends` said. */
  let errors = {}

  /** Reads why each backend could not be asked, which only starting it says; drawn once read. */
  const ask = (data) =>
    scope.call('runtimes.backends', within).then(
      (described) => {
        errors = Object.fromEntries(described.backends.filter((one) => one.error).map((one) => [one.id, one.error]))
        drawListing(data)
      },
      () => {},
    )

  function drawListing(data) {
    learnKinds(data.backends)
    const rows = data.backends.map((one) => {
      const removable = one.origin === 'user' || one.origin === 'flowverse'
      const handle = one.origin === 'flowverse' ? `@${one.verse}/${one.id}` : one.id
      const why = errors[one.id] || (one.ready ? '' : t('Its dependencies are not installed.'))
      return h(
        'tr',
        { 'data-hmz': 'backend', 'data-id': one.id, 'data-origin': one.origin },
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
        h('td', { 'data-label': t('State') }, why ? h('span', { class: 'bad', 'data-hmz': 'backend-error' }, why) : h('span', { class: 'ok' }, t('Ready'))),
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
                  const answer = await scope.call('backends.remove', { id: handle, ...within })
                  toast(answer.said)
                  drawListing(answer)
                  ask(answer)
                },
              })
            : null,
        ),
      )
    })
    fill(
      listing,
      h('header', {}, h('h2', {}, t('Env backends'))),
      rows.length
        ? h('div', { class: 'table-wrap' }, h('table', {}, h('thead', {}, h('tr', {}, h('th', {}, t('Backend')), h('th', {}, t('Source')), h('th', {}, t('Mixins')), h('th', {}, t('Pool')), h('th', {}, t('State')), h('th', {}, ''))), h('tbody', {}, rows)))
        : empty(t('No env backend.'), ''),
      (data.skipped || []).length
        ? h(
            'div',
            { 'data-hmz': 'backends-skipped' },
            h('h3', {}, t('Skipped')),
            h('ul', {}, data.skipped.map((one) => h('li', {}, h('span', { class: 'mono' }, one.at), ' ', h('span', { class: 'bad' }, one.why)))),
          )
        : null,
    )
  }

  function drawInstalling() {
    const source = h('input', { type: 'text', id: 'backend-source', placeholder: 'git+https://example.com/toy-backend.git', autocomplete: 'off', spellcheck: 'false' })
    const version = h('input', { type: 'text', id: 'backend-version', placeholder: t('The default'), autocomplete: 'off', spellcheck: 'false' })
    fill(
      installing,
      h('h2', {}, t('Install an env backend')),
      h('p', { class: 'dim' }, t('A directory or an archive on the daemon’s machine, git+<url>[@<ref>][#<dir>], an https:// archive, or @<verse>/<id> out of a flowverse.')),
      h(
        'form',
        { class: 'form', onsubmit: (event) => event.preventDefault() },
        h('div', { class: 'grid' }, h('div', { class: 'field wide' }, h('label', { for: 'backend-source' }, t('Source')), source), h('div', { class: 'field' }, h('label', { for: 'backend-version' }, t('Version')), version, h('span', { class: 'hint' }, t('Only of a flowverse’s.')))),
        h(
          'div',
          { class: 'row' },
          acting(
            t('Install'),
            async () => {
              const from = source.value.trim()
              if (!from) throw new Error(t('Say where it is installed from.'))
              const answer = await scope.call('backends.install', { source: from, ...(version.value.trim() ? { version: version.value.trim() } : {}), ...within })
              toast(answer.said)
              source.value = ''
              version.value = ''
              drawListing(answer)
              ask(answer)
            },
            { kind: 'btn primary', busy: t('Installing…') },
          ),
        ),
      ),
    )
  }

  scope
    .call('backends.list', within)
    .then((data) => {
      drawListing(data)
      drawInstalling()
      ask(data)
    })
    .catch((error) => fill(listing, problem(error)))
}
