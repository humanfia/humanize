// What the page says of a flow before the press that loads or starts it, and what it was fetched
// as once it is. A flow named by a path or an id is shown from its hmz.toml alone: nothing of it is
// fetched or run until that press, and beside the button that presses it stands where it is --
// the path, or the host, repository, directory and version of the id --, the machine, and that its
// code runs there as you, outside the sandbox.

import { daemon } from './api.js'
import { h } from './dom.js'
import { t } from './i18n.js'
import { whereOf } from './flowrefs.js'

/** The machine a flow of the page is read and run on: the daemon's own, as the page names it. */
export function machineOf(name = daemon()) {
  return name === 'local' ? t('This machine') : t('{name}’s own machine', { name })
}

/**
 * Where a flow named by `flow` is, the machine, and that its code runs there as you, outside the
 * sandbox: said beside the button that loads or starts it. Nothing, for what is no path and no id.
 *
 * @param {string} flow The flow reference.
 * @param {string} [machine] The machine, as the page says it.
 */
export function loadSaid(flow, machine = machineOf()) {
  const where = whereOf(flow)
  if (!where) return null
  const fact = (term, value, hmz) => [h('dt', {}, term), h('dd', { class: 'mono', 'data-hmz': hmz }, value)]
  const place =
    'path' in where
      ? fact(t('path'), where.path, 'load-path')
      : [
          fact(t('host'), where.host, 'load-host'),
          fact(t('repository'), where.repository, 'load-repository'),
          fact(t('directory'), where.directory || t('its root'), 'load-directory'),
          fact(t('version'), where.version || t('its default branch'), 'load-version'),
        ]
  return h(
    'div',
    { class: 'note flow-load-said', 'data-hmz': 'flow-load-said' },
    h('dl', { class: 'facts' }, place, h('dt', {}, t('machine')), h('dd', { 'data-hmz': 'load-machine' }, machine)),
    h('p', { 'data-hmz': 'load-runs' }, t('Its code runs there as you, outside the sandbox, once you load or start it.')),
  )
}

/**
 * What an answer's `fetched` says: each repository the flow was used from, at which commit on
 * which machine, the commit of the time before where that was another, and where the machine had
 * nothing of it before. Nothing, for nothing fetched.
 *
 * @param {{machine: string, repository: string, version: string|null, commit: string, before: string|null, first: boolean}[]} [fetched]
 */
export function fetchedSaid(fetched) {
  if (!fetched || !fetched.length) return null
  return h(
    'ul',
    { class: 'note fetched', 'data-hmz': 'fetched' },
    fetched.map((one) =>
      h(
        'li',
        {},
        t('{repository} at {version} is commit {commit} on {machine}.', { repository: one.repository, version: one.version || t('its default branch'), commit: one.commit, machine: one.machine }),
        one.before ? [' ', t('It was {commit} there the time before.', { commit: one.before })] : null,
        one.first ? [' ', h('b', {}, t('The first of that repository there: its author’s code runs there as you, outside the sandbox.'))] : null,
      ),
    ),
  )
}
