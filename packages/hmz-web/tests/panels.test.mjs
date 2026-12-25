import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { page } from './page.mjs'

const { body, el } = page()
// A panel sliding open is as wide, so far, as nothing; a panel is drawn 360 pixels wide.
globalThis.getComputedStyle = () => ({ width: '0px', getPropertyValue: (name) => (name === '--panel-wide' ? '360px' : '') })

const { sidePanel } = await import('../src/hmz/web/static/shell.js')

const main = el('main', { class: 'main' })
main.box.width = 900
body.append(el('div', { class: 'app' }, el('aside', { class: 'sidebar' }), main))

/** Lets what waits for the next frame run. */
const framed = () => new Promise((done) => setTimeout(done, 5))

test('a panel shut slides away still drawn, and nothing in it is reached meanwhile', async () => {
  const panel = sidePanel('One', { key: 'one', open: false })
  main.append(panel.node)
  await framed()
  assert.equal(panel.node.hidden, true)
  assert.equal(panel.node.inert, true)
  panel.open()
  assert.equal(panel.node.hidden, false)
  assert.equal(panel.node.inert, false)
  panel.set(false)
  assert.equal(panel.node.hidden, true)
  assert.equal(panel.node.inert, true)
  panel.node.remove()
})

test('a panel still sliding open counts as wide as a panel is drawn, and the one it leaves no room for shuts', async () => {
  const kept = sidePanel('Kept', { key: 'kept' })
  const opening = sidePanel('Opening', { key: 'opening', open: false })
  kept.node.box.width = 300
  opening.node.box.width = 0
  main.append(kept.node, opening.node)
  await framed()
  assert.equal(kept.node.hidden, false)
  // 900 less 300 less the 360 it is sliding to leaves the view less than it is read at.
  opening.node.getAnimations = () => [{ transitionProperty: 'width' }]
  opening.open()
  assert.equal(opening.node.hidden, false)
  assert.equal(kept.node.hidden, true)
  assert.equal(kept.node.inert, true)
})
