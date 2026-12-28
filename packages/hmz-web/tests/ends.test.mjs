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
  scroller = Object.assign(new EventTarget(), { scrollHeight: 1000, clientHeight: 400, offsetWidth: 390, scrollTop: 600 })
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

/** Lays it out as a phone turned on its side does: wider and lower, and what is said shorter. */
const turned = () => Object.assign(scroller, { offsetWidth: 844, scrollHeight: 700, clientHeight: 200 })

test('laid out at another width, a reader above its end is left where they are', () => {
  scrolls(300)
  turned()
  // Told of a scroll of the browser's own before it is laid out, as one held to its new end is.
  scrolls(290)
  assert.ok(!atEnd(scroller), 'its end by the height it had is past')
  resized()
  assert.equal(scroller.scrollTop, 290)
  // From then on it is measured by how it stands there.
  scrolls(500)
  scroller.clientHeight = 120
  resized()
  assert.equal(scroller.scrollTop, 580)
})

test('laid out at another width, one read at its end is put at its end again', () => {
  turned()
  scrolls(398)
  assert.ok(atEnd(scroller), 'nobody scrolled it')
  resized()
  assert.equal(scroller.scrollTop, scroller.scrollHeight)
})

test('put out of sight and shown again, a reader above its end is left where they are', () => {
  scrolls(300)
  Object.assign(scroller, { offsetWidth: 0, scrollHeight: 0, clientHeight: 0 })
  resized()
  assert.ok(!atEnd(scroller))
  Object.assign(scroller, { offsetWidth: 390, scrollHeight: 1000, clientHeight: 400 })
  resized()
  assert.equal(scroller.scrollTop, 300)
  assert.ok(!atEnd(scroller))
})
