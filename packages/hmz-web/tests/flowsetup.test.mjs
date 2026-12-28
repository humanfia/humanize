import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { page } from './page.mjs'

page()
const { flowSetup } = await import('../src/hmz/web/static/views/flowsetup.js')

const role = (name, auto) => ({ name, auto, required: true, driver: '', cpu: 0, memory: 0, gpu: 0, image: '', capabilities: [], pool: false })
const FLOW = { agents: [], envs: [role('box', false), role('repo', true), role('docs', true)], params: { type: 'object', properties: {} } }
const how = { backends: { clis: {}, installable: {}, envs: ['local', 'ssh'] }, runtimes: [], backup: { targets: [], defaults: [] }, folder: '/w', changed: () => {} }

const rows = (made) => made.envs.map((one) => one.getAttribute('data-role'))

test('an epic picked up works where its own environment was put, which its form shows', () => {
  const ran = { agents: [], envs: ['repo=ssh@[lab]/srv/a=b'], params: {}, budget: { cost: 1 }, backup: [] }
  const made = flowSetup(FLOW, { ...how, ran, kept: null })
  assert.deepEqual(rows(made), ['box', 'repo'])
  assert.deepEqual(made.read().envs, { repo: 'ssh@[lab]/srv/a=b' })
  made.leave()
})

test('a role that is where the flow runs is asked of nobody, unless it was put elsewhere', () => {
  const made = flowSetup(FLOW, { ...how, ran: null, kept: null })
  assert.deepEqual(rows(made), ['box'])
  assert.deepEqual(made.gather().envs, {})
  made.leave()
  const kept = flowSetup(FLOW, { ...how, ran: null, kept: { envs: { repo: 'local/srv/a' }, budget: { cost: 1 } } })
  assert.deepEqual(kept.read().envs, { repo: 'local/srv/a' })
  kept.leave()
})
