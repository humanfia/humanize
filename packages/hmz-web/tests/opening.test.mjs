// The page as it is let in: what the daemon's harnesses are called is read before the first view
// is drawn, whichever view the address names, and again of another daemon the page goes to. A
// daemon slow to say it, or that refuses to, holds no view back for long: ids stand meanwhile.

import './files.mjs'
import assert from 'node:assert/strict'
import { after, test } from 'node:test'

import { daemon, provider, sleep, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
const main = el('main', { id: 'page' })
body.append(el('a', { class: 'skip' }), el('div', { class: 'app' }, el('aside', { id: 'sidebar' }), el('div', { class: 'scrim' }), main), el('div', { class: 'overlay', hidden: '' }))
document.getElementById = (id) => body.querySelector(`[id=${id}]`)
// The colours theme.js paints before the page is.
window.hmzPaint = () => ({})
globalThis.history = { state: null, replaceState() {} }

/** A daemon that reads any harness's session, and says what `list` does of its harnesses. */
const saying = (list) =>
  daemon({
    methods: {
      'chat.harness.get': ({ harness, session }) => ({ harness, id: session, title: 'Rename the poster', workspace: '/w', updated: 0, continuable: false, trace: [] }),
      'harnessdrivers.list': list,
    },
  })
const called = (id, name) => ({ harness_drivers: [{ id, name, aliases: [] }] })
const times = (served) => served.calls.filter((one) => one.method === 'harnessdrivers.list').length

const here = saying(async () => {
  await sleep(50)
  return called('one', 'Harness One')
})
const refusing = saying(async () => {
  throw new Error('no')
})
let say = () => {}
const slow = saying(() => new Promise((yes) => (say = yes)))
const other = saying(async () => {
  await sleep(50)
  return called('four', 'Harness Four')
})

const api = await import('../src/hmz/web/static/api.js')
const reached = { refusing, slow, other }
api.providers.splice(0, api.providers.length, {
  opens: () => true,
  open: (route, secret) => provider(reached[route.split('//')[1]] || here).open(route, secret),
})
for (const name of Object.keys(reached)) await api.daemons.add({ name, routes: [`ssh://${name}`] })

/** What the view drawn calls its harness, once there is one drawn: the first thing it was called. */
async function first(within = 5000) {
  const tag = () => main.querySelector('[data-hmz=harness-name]')
  await until(tag, within)
  return tag().textContent
}
/** Goes to a session of a harness, on a daemon, as an address does. */
function goes(on, harness) {
  main.replaceChildren()
  location.hash = `#/${on ? `@${on}/` : ''}harness/${harness}/ses_1?workspace=%2Fw`
  window.dispatchEvent(new Event('hashchange'))
}

location.hash = '#/harness/one/ses_1?workspace=%2Fw'
await import('../src/hmz/web/static/app.js')

// What the page goes on reading keeps node up.
after(() => process.exit())

test('what a harness is called where a view is opened by its address', async (t) => {
  await t.test('the first view drawn calls a harness by its name', async () => {
    assert.equal(await first(), 'Harness One')
    assert.equal(times(here), 1)
  })

  await t.test('on another daemon the first view calls a harness by the name that one gives it', async () => {
    goes('other', 'four')
    assert.equal(await first(), 'Harness Four')
    assert.equal(times(other), 1)
  })

  await t.test('a daemon that refuses to say leaves the id, at once', async () => {
    const began = Date.now()
    goes('refusing', 'two')
    assert.equal(await first(), 'two')
    assert.ok(Date.now() - began < 450, `drawn after ${Date.now() - began} ms`)
  })

  await t.test('a daemon slow to say holds the view back for a moment only, and is heard later', async () => {
    goes('slow', 'three')
    assert.equal(await first(2000), 'three')
    say(called('three', 'Harness Three'))
    await until(() => main.querySelector('[data-hmz=harness-name]').textContent === 'Harness Three')
  })
})
