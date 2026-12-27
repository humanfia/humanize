// A thread is read at its end until its reader leaves it: the box under it growing taller, as a
// line is written in it, takes of the thread's height and scrolls nothing.

import assert from 'node:assert/strict'
import { beforeEach, test } from 'node:test'

/** Tells whoever watches a scroller that its height changed, as a browser does after laying out. */
let resized = () => {}
globalThis.ResizeObserver = class {
  constructor(told) {
    resized = told
  }
  observe() {}
}
const { atEnd } = await import('../src/hmz/web/static/ends.js')

let scroller
beforeEach(() => {
  scroller = Object.assign(new EventTarget(), { scrollHeight: 1000, clientHeight: 400, scrollTop: 600 })
  assert.ok(atEnd(scroller))
})
const scrolls = (to) => {
  scroller.scrollTop = to
  scroller.dispatchEvent(new Event('scroll'))
}

test('it is at its end still where it lost of its height, before and after it was laid out', () => {
  scroller.clientHeight = 250
  assert.ok(atEnd(scroller), 'nobody scrolled it')
  resized()
  assert.equal(scroller.scrollTop, 750, 'its last line stays over the box')
  assert.ok(atEnd(scroller))
})

test('put at its end before the box under it is drawn, it is at its end once it is', () => {
  // The scroll that put it there is told of after the box was drawn, and before it is laid out.
  scroller.clientHeight = 286
  scrolls(600)
  resized()
  assert.equal(scroller.scrollTop, 714)
  assert.ok(atEnd(scroller))
})

test('a reader who left its end is left where they are, however tall it is', () => {
  scrolls(300)
  assert.ok(!atEnd(scroller))
  scroller.clientHeight = 250
  resized()
  assert.equal(scroller.scrollTop, 300)
  assert.ok(!atEnd(scroller))
})

test('scrolled while it is shorter, it is measured by how tall it is then', () => {
  scroller.clientHeight = 250
  resized()
  scrolls(650)
  assert.ok(!atEnd(scroller))
  scrolls(700)
  assert.ok(atEnd(scroller))
})

test('taller again, it is not moved', () => {
  scroller.clientHeight = 250
  resized()
  scroller.clientHeight = 400
  scroller.scrollTop = 600
  resized()
  assert.equal(scroller.scrollTop, 600)
  assert.ok(atEnd(scroller))
})
