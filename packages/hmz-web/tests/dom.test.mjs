import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

const { progressOf } = await import('../src/hmz/web/static/dom.js')

test('a running call shows how far along it says it is: done of a total, done alone, or nothing', () => {
  assert.equal(progressOf({ done: 7, total: 10 }), '7/10')
  assert.equal(progressOf({ done: 0, total: 5 }), '0/5')
  assert.equal(progressOf({ done: 7.5, total: 10 }), '7.5/10')
  assert.equal(progressOf({ done: 7, total: null }), '7')
  assert.equal(progressOf({ done: null, total: null }), '')
  // From a host of an older protocol, which sends neither.
  assert.equal(progressOf({ name: 'fetch' }), '')
})
