import assert from 'node:assert/strict'
import { test } from 'node:test'

import { page } from './page.mjs'

const { body } = page()

const { strip } = await import('../../../../src/hmz/web/static/views/epicnav.js')
const { paneButtons } = await import('../../../../src/hmz/web/static/views/chatbar.js')
const { EPIC_PANES } = await import('../../../../src/hmz/web/static/desk.js')

const AGENTS = [
  { name: 'Ann', role: 'planner', person: false, sessions: [{ key: 'Ann/1' }, { key: 'Ann/2', working: true, about: 'second' }] },
  { name: 'Bo', role: 'Bo', person: false, sessions: [] },
  { name: 'reviewer', role: 'reviewer', person: true, sessions: [] },
]

/** The strip of an epic named `e`, in the page, with what it was told picked. */
function made() {
  const picked = []
  const views = strip({ epic: 'e', agents: () => AGENTS, picked: (key) => picked.push(key) })
  body.append(views.node)
  return { views, picked }
}

test('the strip holds the three views and Sessions, in that order, and says which view is picked', () => {
  const { views, picked } = made()
  const buttons = views.node.querySelectorAll('button')
  assert.deepEqual(
    buttons.map((one) => one.getAttribute('data-hmz')),
    ['view-graph', 'view-list', 'view-timeline', 'view-sessions'],
  )
  buttons[1].click()
  buttons[2].click()
  assert.deepEqual(picked, ['list', 'timeline'])
  views.node.remove()
})

test('the view shown is marked, and Sessions names the session or log read in place of its label', () => {
  const { views } = made()
  const [graph, list, , sessions] = views.node.querySelectorAll('button')
  views.said({ view: 'list' })
  assert.equal(list.getAttribute('aria-current'), 'page')
  assert.equal(graph.getAttribute('aria-current'), null)
  assert.equal(sessions.getAttribute('aria-current'), null)
  assert.equal(sessions.textContent, 'Sessions')
  views.said({ read: 'session:Ann/2', label: 'Ann/2' })
  assert.equal(list.getAttribute('aria-current'), null)
  assert.equal(sessions.getAttribute('aria-current'), 'page')
  assert.equal(sessions.textContent, 'Ann/2')
  assert.equal(sessions.getAttribute('aria-label'), 'Sessions: Ann/2')
  views.node.remove()
})

test('Sessions lists each agent with its sessions newest first and its log, then each person’s log', () => {
  const { views } = made()
  views.said({ read: 'session:Ann/1', label: 'Ann/1' })
  const sessions = views.node.querySelector('[data-hmz=view-sessions]')
  sessions.click()
  const menu = views.node.querySelector('[role=menu]')
  assert.ok(menu, 'the menu opens by the button')
  const said = menu.querySelectorAll('.popover-head, .choice').map((one) => (one.classList.contains('popover-head') ? `# ${one.textContent}` : one.querySelector('.choice-label').textContent))
  assert.deepEqual(said, ['# Ann · planner', '● Ann/2', '○ Ann/1', 'Ann log', '# Bo', 'Bo log', '# People', 'reviewer log'])
  const chosen = menu.querySelectorAll('.choice.chosen')
  assert.deepEqual(
    chosen.map((one) => one.getAttribute('data-session')),
    ['Ann/1'],
  )
  assert.equal(menu.querySelector('[data-session=Ann/2]').getAttribute('href'), '#/epics/e/sessions/Ann%2F2')
  sessions.click()
  views.node.remove()
})

test('an epic’s pane buttons stand in the bar’s order, and a pane the epic has none of has no button', () => {
  const pressed = []
  const panes = paneButtons((key) => pressed.push(key), { panes: EPIC_PANES, hide: true })
  assert.deepEqual(
    panes.nodes.map((one) => one.getAttribute('aria-label')),
    ['Details', 'Side questions', 'Board', 'People'],
  )
  panes.said('aside', (key) => key === 'details' || key === 'aside')
  assert.deepEqual(
    panes.nodes.map((one) => [one.hidden, one.getAttribute('aria-pressed')]),
    [
      [false, 'false'],
      [false, 'true'],
      [true, 'false'],
      [true, 'false'],
    ],
  )
  // Hidden rather than disabled: a pane the epic will never have is no button to explain.
  assert.equal(panes.nodes[2].disabled, false)
  panes.nodes[1].click()
  assert.deepEqual(pressed, ['aside'])
})
