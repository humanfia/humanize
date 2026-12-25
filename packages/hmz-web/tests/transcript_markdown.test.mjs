// A transcript's lines where the page's Markdown bundle loads: one here that says what it was
// given, served at the bundle's address, for which lines are drawn by it and when.

import './files.mjs'
import assert from 'node:assert/strict'
import { register } from 'node:module'
import { test } from 'node:test'

import { until } from './helpers.mjs'
import { page } from './page.mjs'

// The bundle loads only once the test lets it, so a line can be drawn before it has, however
// fast the module loader is.
let loaded
globalThis.markdownLoads = new Promise((resolve) => {
  loaded = resolve
})
const bundle = "await globalThis.markdownLoads; export const render = (md) => '<p>' + md + '</p>'"
const hooks = `
export async function resolve(specifier, context, next) {
  if (specifier === '/vendor/markdown.js') return { url: 'data:text/javascript,' + encodeURIComponent(${JSON.stringify(bundle)}), shortCircuit: true }
  return next(specifier, context)
}`
register(`data:text/javascript,${encodeURIComponent(hooks)}`)

const { body, el } = page()
globalThis.HTMLElement = body.constructor

const { line } = await import('../src/hmz/web/static/transcript.js')

test('a line drawn before the bundle loads is drawn by it once it has, a thread read at its end staying there', async () => {
  const early = line('text', 'said *early*')
  const scroller = el('div', { class: 'thread-scroll' }, early)
  Object.assign(scroller, { scrollTop: 380, scrollHeight: 500, clientHeight: 100 })
  body.replaceChildren(scroller)
  const said = early.querySelector('.said-md')
  assert.equal(said.querySelector('.ask-plain').textContent, 'said *early*')
  loaded()
  await until(() => said.innerHTML)
  assert.equal(said.innerHTML, '<p>said *early*</p>')
  assert.equal(scroller.scrollTop, scroller.scrollHeight)
})

test('once the bundle has loaded, a line is drawn by it at once, never as text first', async () => {
  await until(() => line('you', 'probe').querySelector('.said-md').innerHTML)
  const said = line('you', 'hello **you**').querySelector('.said-md')
  assert.equal(said.innerHTML, '<p>hello **you**</p>')
  assert.equal(said.querySelector('.ask-plain'), null)
  // A tool's line is its text still.
  assert.equal(line('tool', 'ls').querySelector('.said-md'), null)
})
