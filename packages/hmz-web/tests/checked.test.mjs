import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { checker, saidOf, SETTLES } from '../src/hmz/web/static/checked.js'

/** A clock run by hand: what is set runs once `run` is called. */
function clock() {
  const due = new Map()
  let next = 0
  return {
    set(fn, ms) {
      due.set(++next, { fn, ms })
      return next
    },
    clear(id) {
      due.delete(id)
    },
    async run() {
      const now = [...due.values()]
      due.clear()
      for (const one of now) one.fn()
      await settled()
    },
    get count() {
      return due.size
    },
    get waits() {
      return [...due.values()].map((one) => one.ms)
    },
  }
}

const settled = () => new Promise((resolve) => setImmediate(resolve))

test('a refusal is said in its sentence, an unreadable budget as a warning, and anything else not at all', () => {
  assert.deepEqual(saidOf({ error: { status: 400, message: 'role coder has no agent' } }), { refused: true, text: 'role coder has no agent' })
  assert.deepEqual(saidOf({ answer: { flow: 'f', unreadable: 'cost: nothing reads it' } }), { refused: false, text: 'cost: nothing reads it' })
  assert.equal(saidOf({ answer: { flow: 'f', unreadable: '' } }), null)
  assert.equal(saidOf({ answer: { flow: 'f' } }), null)
  // The daemon not reached, or one with no such method, says nothing.
  assert.equal(saidOf({ error: { status: 503, message: 'unavailable' } }), null)
  assert.equal(saidOf({ error: { status: -32601, message: 'no such method' } }), null)
  assert.equal(saidOf({ error: new Error('dropped') }), null)
})

test('What the flow was fetched as is told beside Start, with what else the check says or alone', () => {
  const fetched = [{ machine: 'this machine', repository: 'github.com/humanfia/basic-flows', version: 'v1', commit: 'a'.repeat(40), before: null, first: true }]
  assert.deepEqual(saidOf({ answer: { flow: 'f', unreadable: '', fetched } }), { refused: false, text: '', fetched })
  assert.deepEqual(saidOf({ answer: { flow: 'f', unreadable: 'cost: nothing reads it', fetched } }), { refused: false, text: 'cost: nothing reads it', fetched })
  assert.equal(saidOf({ answer: { flow: 'f', unreadable: '', fetched: [] } }), null)
})

test('changes in quick succession are asked once, a moment after the last, with what it held', async () => {
  const timer = clock()
  const asked = []
  const told = []
  const checks = checker(async (params) => (asked.push(params), { unreadable: '' }), (said) => told.push(said), { timer })
  checks.changed({ n: 1 })
  checks.changed({ n: 2 })
  checks.changed({ n: 3 })
  assert.equal(timer.count, 1)
  assert.deepEqual(timer.waits, [SETTLES])
  assert.equal(SETTLES, 400)
  await timer.run()
  assert.deepEqual(asked, [{ n: 3 }])
  assert.deepEqual(told, [null])
})

test('an answer to what was asked before the latest is never told', async () => {
  const timer = clock()
  const answers = []
  const told = []
  const checks = checker(() => new Promise((resolve, reject) => answers.push({ resolve, reject })), (said) => told.push(said), { timer })
  checks.changed({ n: 1 })
  await timer.run()
  checks.changed({ n: 2 })
  await timer.run()
  // The latest answers first, then the one before it.
  answers[1].resolve({ unreadable: 'time: unread' })
  await settled()
  answers[0].reject(Object.assign(new Error('stale refusal'), { status: 400 }))
  await settled()
  assert.deepEqual(told, [{ refused: false, text: 'time: unread' }])
})

test('stopped, nothing more is asked and nothing still asked is told', async () => {
  const timer = clock()
  const answers = []
  const told = []
  const checks = checker(() => new Promise((resolve) => answers.push(resolve)), (said) => told.push(said), { timer })
  checks.changed({ n: 1 })
  await timer.run()
  checks.changed({ n: 2 })
  checks.stop()
  assert.equal(timer.count, 0)
  answers[0]({ unreadable: 'cost' })
  await settled()
  assert.deepEqual(told, [])
})
