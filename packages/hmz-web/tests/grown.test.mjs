// A box of text is made as tall as what is written in it, and what stands around it is never
// moved by its being measured.

import assert from 'node:assert/strict'
import { test } from 'node:test'

import { grown } from '../src/hmz/web/static/grown.js'

/** A box of text whose text is `tall`, and what holds it, 90 pixels of which are other things. */
function boxed(tall, height) {
  /** How tall what holds it was as its text was measured. */
  const measured = []
  const area = { style: { height: `${height}px` } }
  const holder = {
    style: { minHeight: '' },
    get offsetHeight() {
      return Math.max(parseFloat(holder.style.minHeight) || 0, 90 + (parseFloat(area.style.height) || 24))
    },
  }
  Object.defineProperty(area, 'parentElement', { value: holder })
  Object.defineProperty(area, 'scrollHeight', {
    get() {
      measured.push(holder.offsetHeight)
      return Math.max(tall, parseFloat(area.style.height) || 24)
    },
  })
  return { area, holder, measured }
}

test('it is as tall as its text, up to the most, and shorter again for less of it', () => {
  for (const [tall, height, most, now] of [
    [200, 24, 320, 200],
    [500, 24, 320, 320],
    [46, 200, 320, 46],
  ]) {
    const { area } = boxed(tall, height)
    grown(area, most)
    assert.equal(area.style.height, `${now}px`)
  }
})

test('what holds it is as tall as it was while it is measured, and is let go of after', () => {
  const { area, holder, measured } = boxed(200, 178)
  grown(area, 320)
  assert.deepEqual(measured, [268])
  assert.equal(holder.style.minHeight, '')
  assert.equal(holder.offsetHeight, 290)
})

test('one held by nothing yet is measured all the same', () => {
  const area = { style: {}, parentElement: null, scrollHeight: 60 }
  grown(area, 360, 4)
  assert.equal(area.style.height, '64px')
})
