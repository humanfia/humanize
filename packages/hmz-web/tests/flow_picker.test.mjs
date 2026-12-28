// The flow a new epic runs, on a picker under its box,
// picked from a menu over the picker.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { page } from './page.mjs'

const { body, el } = page()
globalThis.getComputedStyle = () => ({ paddingTop: '6px', borderTopWidth: '1px' })

const { flowPicker } = await import('../src/hmz/web/static/flow-picker.js')
const { choice } = await import('../src/hmz/web/static/shell.js')
const { dismiss } = await import('../src/hmz/web/static/layers.js')
const { h } = await import('../src/hmz/web/static/dom.js')

/** A picker in the row under a box, as a form holds it. */
function under(node) {
  const row = el('div', { class: 'composer-under' }, node)
  body.append(row)
  return row
}

test('the picker says None until a flow is picked, and is named by what it picks', () => {
  const picker = flowPicker({ rows: () => [] })
  under(picker.node)
  // It says what it picks as well as what is picked.
  assert.equal(picker.button.querySelector('.chip-value').textContent, 'Flow: None')
  assert.equal(picker.button.querySelector('[data-part=flow]').textContent, 'None')
  assert.equal(picker.button.getAttribute('aria-label'), 'Flow: None')
  assert.equal(picker.button.dataset.flow, '')
  picker.set('rlcr')
  assert.equal(picker.button.querySelector('.chip-value').textContent, 'Flow: rlcr')
  assert.equal(picker.button.getAttribute('aria-label'), 'Flow: rlcr')
  assert.equal(picker.button.dataset.flow, 'rlcr')
  picker.set('')
  assert.equal(picker.button.getAttribute('aria-label'), 'Flow: None')
  picker.node.remove()
})

test('a name cut short is said whole where the picker is pointed at, and one that is not says nothing', async () => {
  globalThis.Element = body.constructor
  await import('../src/hmz/web/static/ui.js')
  const picker = flowPicker({ rows: () => [] })
  const row = under(picker.node)
  const name = picker.button.querySelector('[data-part=flow]')
  /** The tip of the picker, once the pointer has come to it and rested. */
  const pointed = async (at) => {
    const told = Object.assign(new Event('pointerover'), { clientX: at, clientY: 1 })
    // The words on it take no pointer: it is the picker that is pointed at.
    Object.defineProperty(told, 'target', { value: picker.button })
    document.dispatchEvent(told)
    await new Promise((done) => setTimeout(done, 300))
    return document.querySelector('.tip')?.textContent ?? null
  }
  try {
    picker.set('goal')
    Object.assign(name, { clientWidth: 100, scrollWidth: 100 })
    assert.equal(await pointed(1), null)
    picker.set('@local/a_flow_of_a_long_name')
    name.scrollWidth = 300
    assert.equal(await pointed(2), '@local/a_flow_of_a_long_name')
  } finally {
    dismiss('route')
    row.remove()
  }
})

test('pressed, the picker opens the menu its form makes, and a row of it picks', () => {
  const picked = []
  const picker = flowPicker({ rows: (close) => [choice({ label: 'goal', act: () => picked.push('goal'), close }), choice({ label: 'rlcr', act: () => picked.push('rlcr'), close })] })
  const row = under(picker.node)
  picker.button.click()
  const menu = picker.node.querySelector('[role=menu]')
  assert.ok(menu, 'a menu opens')
  assert.equal(menu.getAttribute('aria-label'), 'Flow')
  const rows = menu.querySelectorAll('[role=menuitem]')
  assert.deepEqual(rows.map((one) => one.querySelector('.choice-label').textContent), ['goal', 'rlcr'])
  rows[1].click()
  assert.deepEqual(picked, ['rlcr'])
  dismiss()
  row.remove()
})

test('a menu opened before the flows are read says so, and lists them in its place once they are', () => {
  let read = false
  const picker = flowPicker({ rows: (close) => (read ? [choice({ label: 'goal', close })] : [h('p', { 'data-hmz': 'flows-reading' }, 'Reading flows…')]) })
  const row = under(picker.node)
  picker.button.click()
  const menu = picker.node.querySelector('[role=menu]')
  assert.ok(menu.querySelector('[data-hmz=flows-reading]'))
  read = true
  picker.again()
  // The same menu, open where it was, made anew.
  assert.equal(picker.node.querySelector('[role=menu]'), menu)
  assert.equal(menu.querySelector('[data-hmz=flows-reading]'), null)
  assert.deepEqual(menu.querySelectorAll('[role=menuitem]').map((one) => one.querySelector('.choice-label').textContent), ['goal'])
  dismiss()
  // Shut, there is nothing to make anew.
  picker.again()
  assert.equal(picker.node.querySelector('[role=menu]'), null)
  row.remove()
})
