import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { page } from './page.mjs'

const { body, el } = page()
const { composer } = await import('../src/hmz/web/static/composer.js')
const { chain, closed, dismiss, opened } = await import('../src/hmz/web/static/layers.js')

/** A box that offers one file for whatever is typed, in the page; and the list it offers it in. */
function box() {
  const made = composer({
    placeholder: 'Message',
    label: 'Message',
    submit: async () => {},
    complete: (text) => ({ from: 0, to: text.length, groups: [{ label: 'Files', items: [{ insert: '@notes.md', name: 'notes.md', about: '', tag: 'file', hint: '', refused: false }] }] }),
  })
  body.append(made.node)
  made.node.box = { left: 0, top: 200, width: 390, height: 60 }
  return { ...made, list: made.node.querySelector('[data-hmz=completions]') }
}

/** A menu open by a chip, as its owner keeps it. */
function menu() {
  const node = el('div', { class: 'popover' })
  body.append(node)
  const layer = {
    node,
    anchor: el('button'),
    close() {
      closed(layer)
      node.remove()
    },
  }
  opened(layer)
  return layer
}

/** Types into a box, and waits for what it offers. */
async function typed(made, text) {
  made.text.value = text
  await made.again()
}

test('what a box offers closes as a menu opens, as a dialog does, and as the page goes elsewhere', async () => {
  const made = box()
  await typed(made, '@')
  assert.equal(made.list.hidden, false)
  // The window sized or left, or the sidebar folded, it stays: nothing came to stand over it.
  for (const why of ['resize', 'blur', 'fold']) dismiss(why)
  assert.equal(made.list.hidden, false)
  menu().close()
  assert.equal(made.list.hidden, true)
  for (const why of ['dialog', 'route']) {
    await typed(made, '@')
    assert.equal(made.list.hidden, false)
    dismiss(why)
    assert.equal(made.list.hidden, true)
  }
  made.node.remove()
})

test('what a box offers closes no menu: it is no layer of its own', async () => {
  const made = box()
  const open = menu()
  await typed(made, '@')
  assert.equal(made.list.hidden, false)
  assert.deepEqual(chain(), [open])
  open.close()
  // The menu closed, what is offered stays: only one opening takes it away.
  assert.equal(made.list.hidden, false)
  made.node.remove()
})

test('closed by a key, what a box offers opens again with what is typed next, and closes as before', async () => {
  const made = box()
  await typed(made, '@')
  made.text.dispatchEvent(Object.assign(new Event('keydown', { cancelable: true }), { key: 'Escape' }))
  assert.equal(made.list.hidden, true)
  await typed(made, '@n')
  assert.equal(made.list.hidden, false)
  menu().close()
  assert.equal(made.list.hidden, true)
  made.node.remove()
})

/** A box that offers those of `names` that start with what is typed, as they stand when it is asked. */
function catalogued(names) {
  const made = composer({
    placeholder: 'Message',
    label: 'Message',
    submit: async () => {},
    complete: async (text) => ({ from: 0, to: text.length, groups: [{ label: 'Commands', items: names.filter((one) => one.startsWith(text)).map((one) => ({ insert: one, name: one, about: '', tag: 'native', hint: '', refused: false })) }] }),
  })
  body.append(made.node)
  const list = made.node.querySelector('[data-hmz=completions]')
  const offered = () => list.querySelectorAll('[data-hmz=completion]').map((one) => one.querySelector('.complete-name').textContent)
  const picked = () => list.querySelector('.active')?.querySelector('.complete-name').textContent
  const presses = (key) => made.text.dispatchEvent(Object.assign(new Event('keydown', { cancelable: true }), { key }))
  return { ...made, list, offered, picked, presses }
}

test('what is typed before what there is to offer was read is offered it once it is', async () => {
  const names = []
  const made = catalogued(names)
  await typed(made, '/comp')
  assert.equal(made.list.hidden, true)
  names.push('/compact', '/review')
  await made.anew()
  assert.equal(made.list.hidden, false)
  assert.deepEqual(made.offered(), ['/compact'])
  made.node.remove()
})

test('what there is to offer read again opens no list that was closed, nor one nothing was typed for', async () => {
  const names = ['/compact']
  const made = catalogued(names)
  made.text.value = '/'
  await made.anew()
  assert.equal(made.list.hidden, true)
  await typed(made, '/')
  assert.equal(made.list.hidden, false)
  made.presses('Escape')
  await made.anew()
  assert.equal(made.list.hidden, true)
  await typed(made, '/c')
  made.text.dispatchEvent(new Event('blur'))
  await made.anew()
  assert.equal(made.list.hidden, true)
  made.node.remove()
})

test('what there is to offer read again leaves picked what was picked, and the first where that is gone', async () => {
  const names = ['/compact', '/context']
  const made = catalogued(names)
  await typed(made, '/co')
  made.presses('ArrowDown')
  assert.equal(made.picked(), '/context')
  names.unshift('/commit')
  await made.anew()
  assert.deepEqual(made.offered(), ['/commit', '/compact', '/context'])
  assert.equal(made.picked(), '/context')
  names.pop()
  await made.anew()
  assert.equal(made.picked(), '/commit')
  // Typed further just before, the best of what is offered is picked, not what was.
  made.presses('ArrowDown')
  assert.equal(made.picked(), '/compact')
  made.text.value = '/com'
  const late = made.again()
  await made.anew()
  await late
  assert.equal(made.picked(), '/commit')
  made.node.remove()
})

test('clicking a completion inserts it once and keeps focus in the textarea', async () => {
  const made = box()
  made.node.box = { left: 0, top: 200, width: 390, height: 60 }
  made.text.focus()
  await typed(made, '@')
  const item = made.node.querySelector('[data-hmz=completion]')
  let blurred = false
  const down = Object.assign(new Event('mousedown', { cancelable: true }), {
    preventDefault() {
      blurred = true
    },
  })
  item.dispatchEvent(down)
  assert.equal(blurred, true)
  item.click()
  assert.equal(made.text.value, '@notes.md')
  assert.equal(document.activeElement, made.text)
  made.node.remove()
})
