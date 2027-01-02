// A session refused as `FolderUntrusted`: the dialog asking whether to trust its folder, asked once,
// drawn in a page with no browser. protocol/flow: `FolderUntrusted`; protocol/daemon/openrpc.json:
// `folders.trust`, and an epic's Ending, whose `why` ends with the command that trusts it.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { until } from './helpers.mjs'
import { page } from './page.mjs'

const { body } = page()
const make = document.createElement
document.createElement = (tag) => {
  const el = make(tag)
  if (tag !== 'dialog') return el
  el.returnValue = ''
  el.showModal = () => (el.open = true)
  el.close = (value) => {
    if (!el.open) return
    el.open = false
    if (value !== undefined) el.returnValue = value
    setTimeout(() => el.dispatchEvent(new Event('close')))
  }
  return el
}

const { offers, untrusted } = await import('../src/hmz/web/static/trusting.js')

const HERE = 'The project settings of /w/app are not trusted as they are now: .claude/settings.json (hooks.*.*.hooks.*). Trust them with `hmz env trust /w/app`.'
const THERE = 'The project settings of /srv/app are not trusted as they are now: .codex/config.toml (mcp_servers). Trust them with `hmz env trust --env ssh@box /srv/app`.'

/** What the daemon was asked, each `folders.trust` answered as it would be. */
function daemon() {
  const asked = []
  const asks = async (method, params, { on }) => {
    asked.push([on, method, params])
    return { env: params.env || '', root: params.path, digest: '0'.repeat(64), found: [] }
  }
  return { asked, asks }
}

const dialogs = () => body.querySelectorAll('[data-hmz=trust-dialog]')
const asked = async () => {
  await until(() => dialogs().length === 1 && dialogs()[0].open)
  return dialogs()[0]
}
const gone = () => until(() => dialogs().length === 0)
const ended = (seq, why, error = 'FolderUntrusted') => ({ type: 'ended', seq, run: 1, how: 'failed', why, error, fields: {} })

test('the folder is read off the command the message ends with', () => {
  assert.deepEqual(untrusted(HERE), { env: '', root: '/w/app' })
  assert.deepEqual(untrusted(`FolderUntrusted: ${HERE}`), { env: '', root: '/w/app' })
  assert.deepEqual(untrusted(THERE), { env: 'ssh@box', root: '/srv/app' })
  assert.equal(untrusted('HarnessSandboxed: no fence here'), null)
  assert.equal(untrusted(`${HERE} And then something else.`), null)
  // Each word as a POSIX shell takes it back.
  const trust = (words) => `Trust them with \`hmz env trust ${words}\`.`
  assert.deepEqual(untrusted(trust("'/w/my app'")), { env: '', root: '/w/my app' })
  assert.deepEqual(untrusted(trust("'/w/it'\\''s'")), { env: '', root: "/w/it's" })
  assert.deepEqual(untrusted(trust("'/w/a`b'")), { env: '', root: '/w/a`b' })
  assert.deepEqual(untrusted(trust("--env 'ssh@my box' $'/w/a\\x1b\\u0085\\\\\\''")), { env: 'ssh@my box', root: "/w/a\x1b\x85\\'" })
  for (const words of ['/w/a;rm', '$(id)', "'/w/a", '/w/a /w/b', "$'\\U00110000'"]) assert.equal(untrusted(trust(words)), null, words)
})

test('a character of control is shown by its code, and the focus starts on Not now', async () => {
  const { asked: calls, asks } = daemon()
  const said = "The project settings of /w/a\x1b[2J are not trusted as they are now: .mcp.json\x9b\u202e. Trust them with `hmz env trust $'/w/a\\x1b[2J'`."
  offers('odd', [ended(1, said)], { asks })
  const dialog = await asked()
  const text = dialog.querySelector('[data-hmz=trust-said]').textContent
  assert.ok(!/[\x1b\x9b\u202e]/.test(text), text)
  assert.ok(text.includes('.mcp.json\\x9b\\u202e'), text)
  assert.ok(text.includes('/w/a\\x1b[2J'), text)
  assert.ok(dialog.querySelector('[data-hmz=trust-no]').hasAttribute('autofocus'))
  dialog.querySelector('[data-hmz=trust-yes]').click()
  await until(() => calls.length === 1)
  assert.deepEqual(calls, [['odd', 'folders.trust', { path: '/w/a\x1b[2J' }]])
  await gone()
})

test('an epic ended as FolderUntrusted asks, and Trust this folder trusts it there', async () => {
  const { asked: calls, asks } = daemon()
  offers('local', [{ type: 'started', seq: 1, run: 1 }, ended(2, `FolderUntrusted: ${HERE}`)], { asks })
  const dialog = await asked()
  // The daemon's message names the files, and is what is asked about.
  assert.ok(dialog.querySelector('[data-hmz=trust-said]').textContent.includes(HERE))
  assert.deepEqual(dialog.querySelectorAll('button').map((one) => one.textContent), ['Not now', 'Trust this folder'])
  dialog.querySelector('[data-hmz=trust-yes]').click()
  await gone()
  await until(() => calls.length === 1)
  assert.deepEqual(calls, [['local', 'folders.trust', { path: '/w/app' }]])
  // Drawn again, the same ending asks nothing again.
  offers('local', [ended(2, `FolderUntrusted: ${HERE}`)], { asks })
  assert.equal(dialogs().length, 0)
})

test('a chat turn refused so asks, and a folder of another machine is trusted there', async () => {
  const { asked: calls, asks } = daemon()
  offers('box', [{ type: 'event', seq: 7, run: 2, kind: 'failed', session: 'claude/1', text: THERE }], { asks })
  ;(await asked()).querySelector('[data-hmz=trust-yes]').click()
  await until(() => calls.length === 1)
  assert.deepEqual(calls, [['box', 'folders.trust', { path: '/srv/app', env: 'ssh@box' }]])
  await gone()
})

test('a folder answered no is not asked about again, a refusal of another sort never', async () => {
  const { asked: calls, asks } = daemon()
  offers('far', [ended(3, HERE)], { asks })
  ;(await asked()).querySelector('[data-hmz=trust-no]').click()
  await gone()
  // Refused again, later: the same folder of the same daemon is not asked about.
  offers('far', [ended(9, HERE)], { asks })
  // Nor is what names no folder, nor an ending of another class.
  offers('far', [ended(10, 'HarnessSandboxed: no fence here', 'HarnessSandboxed'), ended(11, THERE, 'HarnessSandboxed')], { asks })
  assert.equal(dialogs().length, 0)
  // Escape is a no too.
  offers('far', [ended(12, THERE)], { asks })
  ;(await asked()).close()
  await gone()
  offers('far', [ended(13, THERE)], { asks })
  assert.equal(dialogs().length, 0)
  assert.deepEqual(calls, [])
})
