import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

const { progressOf } = await import('../static/dom.js')

test('a running call that has said nothing shows no progress beside its name', () => {
  assert.equal(progressOf({ name: 'fetch' }), '')
  assert.equal(progressOf({ name: 'fetch', done: null, total: null }), '')
})

test('a running call shows how far along it is: done of a total where it gave one, done alone where it did not', () => {
  assert.equal(progressOf({ done: 7, total: 10 }), '7/10')
  assert.equal(progressOf({ done: 7 }), '7')
  assert.equal(progressOf({ done: 7.5, total: 10 }), '7.5/10')
})

test('a total given with no done says its denominator alone', () => {
  assert.equal(progressOf({ done: null, total: 10 }), '/10')
})
