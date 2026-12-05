// The strip of an epic's views, under its bar (Section 3.6.2.6 of protocol/web/web.md): `Graph`,
// `List` and `Timeline`, then `Sessions`, a menu of every session and every log of the epic. It is
// the same strip on each of them, so that whichever view of the epic is shown, the way to every
// other is where it was; the view shown is marked on it, and `Sessions` names the session or log
// read.

import { hash } from '../api.js'
import { h, icon } from '../dom.js'
import { t } from '../i18n.js'
import { choice, menu, section } from '../shell.js'

/** The views the strip switches among besides a session or a log, in its order. */
const VIEWS = [
  { key: 'graph', label: t('Graph') },
  { key: 'list', label: t('List') },
  { key: 'timeline', label: t('Timeline') },
]

/**
 * The strip of one epic's views.
 *
 * @param {{epic: string, agents: () => {name: string, role: string, person: boolean, sessions: {key: string, working?: boolean, about?: string}[]}[], picked: (key: 'graph'|'list'|'timeline') => void}} how
 *   The epic, by its name; its agents and people as the page last drew them, read as `Sessions`
 *   opens; and what to do as a view of the three is picked.
 * @returns {{node: HTMLElement, said: (shown: {view?: string, read?: string, label?: string}) => void}}
 *   The strip, and a way to say which view is shown: one of the three, or the session or log by
 *   its address's key and the name it is read by.
 */
export function strip({ epic, agents, picked }) {
  const base = `/epics/${encodeURIComponent(epic)}`
  const buttons = new Map(
    VIEWS.map((one) => [one.key, h('button', { type: 'button', class: 'epic-view', 'data-hmz': `view-${one.key}`, onclick: () => picked(one.key) }, one.label)]),
  )
  const label = h('span', { class: 'epic-view-label' }, t('Sessions'))
  const sessions = h('button', { type: 'button', class: 'epic-view epic-sessions', 'data-hmz': 'view-sessions' }, label, icon('down'))
  /** The session or log read, by its key in `sessionsMenu`, which its menu marks. */
  let read = ''

  /** Every session of the epic under the agent that opened it, then each one's log, then each person's. */
  function sessionsMenu(close) {
    const all = agents()
    const made = []
    for (const agent of all.filter((one) => !one.person)) {
      made.push(section(agent.role && agent.role !== agent.name ? `${agent.name} · ${agent.role}` : agent.name))
      for (const one of [...agent.sessions].reverse()) {
        const item = choice({ label: `${one.working ? '● ' : '○ '}${one.key}`, about: one.about || '', chosen: read === `session:${one.key}`, href: hash(`${base}/sessions/${encodeURIComponent(one.key)}`), close })
        item.setAttribute('data-session', one.key)
        made.push(item)
      }
      made.push(choice({ label: t('{name} log', { name: agent.name }), chosen: read === `log:${agent.name}`, href: hash(`${base}/logs/${encodeURIComponent(agent.name)}`), close }))
    }
    const people = all.filter((one) => one.person)
    if (people.length) made.push(section(t('People')))
    for (const one of people) made.push(choice({ label: t('{name} log', { name: one.name }), chosen: read === `log:${one.name}`, href: hash(`${base}/logs/${encodeURIComponent(one.name)}`), close }))
    if (!made.length) made.push(h('p', { class: 'popover-note' }, t('No sessions yet')))
    return made
  }
  menu(sessions, sessionsMenu, { label: t('Sessions') })

  const node = h('nav', { class: 'epic-views', 'aria-label': t('Views of the epic'), 'data-hmz': 'epic-views' }, [...buttons.values()], h('span', { class: 'epic-views-gap', 'aria-hidden': 'true' }), h('div', { class: 'menu-holder' }, sessions))
  return {
    node,
    said({ view = '', read: now = '', label: name = '' } = {}) {
      for (const [key, button] of buttons) {
        if (key === view) button.setAttribute('aria-current', 'page')
        else button.removeAttribute('aria-current')
      }
      read = now
      label.textContent = name || t('Sessions')
      if (now) sessions.setAttribute('aria-current', 'page')
      else sessions.removeAttribute('aria-current')
      sessions.setAttribute('aria-label', name ? t('Sessions: {name}', { name }) : t('Sessions'))
    },
  }
}
