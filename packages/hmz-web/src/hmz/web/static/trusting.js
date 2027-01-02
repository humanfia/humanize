// A session refused for the project settings of a folder not trusted as they are now
// (`FolderUntrusted`): the daemon's message names each file and ends with the command that trusts
// them, each word of it as a POSIX shell takes it. The page asks once, in a dialog over whatever
// it shows, whether to trust that folder, a character of control shown by its code (`\x1b`).
// `Trust this folder` trusts it (`folders.trust`), after which the epic can be run or the message
// sent again; `Not now`, Escape and a press beside it leave it, and a folder so answered is not
// asked about again while the page is open.

import { call } from './api.js'
import { h } from './dom.js'
import { t } from './i18n.js'
import { modal } from './layers.js'
import { toast } from './ui.js'

/** The command the daemon's message ends with: its words, the machine where it is another and the folder. */
const COMMAND = /Trust them with `hmz env trust ([\s\S]+)`\.?\s*$/

/** What a backslash stands for in `$'...'`, where it is not a code. */
const ESCAPED = { '\\': '\\', "'": "'", '"': '"', n: '\n', t: '\t', r: '\r', e: '\x1b' }
/** A code in `$'...'`: `\xHH`, `\uHHHH` or `\UHHHHHHHH`. */
const CODE = /^(?:x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8}))/
/** What a shell would take for more than a word. */
const SPECIAL = '"`$&|;<>()*?[]{}~#!\n'

/**
 * A text as it is shown: each character of control, or that turns the direction of text or
 * shows as nothing, by its code, as `\x1b` or `\u202e`.
 *
 * @param {string} text A path, or a message that names some.
 * @returns {string} It, with nothing in it that a terminal would take for an order.
 */
export function visible(text) {
  return String(text).replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]/g, (one) => {
    const code = one.charCodeAt(0)
    return code <= 0xff ? `\\x${code.toString(16).padStart(2, '0')}` : `\\u${code.toString(16).padStart(4, '0')}`
  })
}

/** What `$'...'` says from `at`, after its opening quote, and where it ends; null unended. */
function dollared(said, at) {
  let word = ''
  while (at < said.length) {
    const one = said[at]
    if (one === "'") return [word, at + 1]
    if (one !== '\\' || at + 1 === said.length) {
      word += one
      at += 1
      continue
    }
    const code = CODE.exec(said.slice(at + 1))
    if (code) {
      const point = parseInt(code[1] || code[2] || code[3], 16)
      if (point > 0x10ffff) return null
      word += String.fromCodePoint(point)
      at += 1 + code[0].length
    } else {
      word += ESCAPED[said[at + 1]] ?? `\\${said[at + 1]}`
      at += 2
    }
  }
  return null
}

/** The words of a command as a POSIX shell takes them, `$'...'` with them; null where it would take them for more than words, or they do not end. */
function words(said) {
  const all = []
  let word = null
  let at = 0
  while (at < said.length) {
    const one = said[at]
    if (one === ' ' || one === '\t') {
      if (word !== null) all.push(word)
      word = null
      at += 1
      continue
    }
    word = word ?? ''
    if (one === "'") {
      const end = said.indexOf("'", at + 1)
      if (end < 0) return null
      word += said.slice(at + 1, end)
      at = end + 1
    } else if (said.startsWith("$'", at)) {
      const found = dollared(said, at + 2)
      if (!found) return null
      word += found[0]
      at = found[1]
    } else if (one === '\\' && at + 1 < said.length) {
      word += said[at + 1]
      at += 2
    } else if (SPECIAL.includes(one)) {
      return null
    } else {
      word += one
      at += 1
    }
  }
  if (word !== null) all.push(word)
  return all
}

/**
 * The folder a message says to trust, read off the command it ends with.
 *
 * @param {string} said What the daemon said, with the class it names before it or without.
 * @returns {{env: string, root: string}|null} The machine, '' for the daemon's own, and the root.
 */
export function untrusted(said) {
  const found = COMMAND.exec(String(said || ''))
  const all = found && words(found[1])
  if (all?.length === 3 && all[0] === '--env' && all[1] && all[2]) return { env: all[1], root: all[2] }
  if (all?.length === 1 && all[0] && !all[0].startsWith('-')) return { env: '', root: all[0] }
  return null
}

/** What a record says a session was refused with, where it may name a folder to trust. */
function refusal(record) {
  if (record.type === 'ended') return record.error === 'FolderUntrusted' ? String(record.why || '') : ''
  return record.type === 'event' && record.kind === 'failed' ? String(record.text || '') : ''
}

/** The refusals already looked at, and the folders answered no, each by its daemon. */
const seen = new Set()
const declined = new Set()
/** The dialog shown, while one is. */
let shown = null

/**
 * Asks about the first refusal among records that names a folder to trust and was not looked at
 * yet, unless its folder was answered no or a dialog is shown already.
 *
 * @param {string} on The daemon the records are of, by name.
 * @param {object[]} records What a run told: its ending, and what its sessions said.
 * @param {{asks?: typeof call}} [how] What asks the daemon.
 */
export function offers(on, records, { asks = call } = {}) {
  if (shown) return
  for (const record of records || []) {
    const said = refusal(record)
    const folder = said && untrusted(said)
    if (!folder) continue
    const key = JSON.stringify([on, record.run ?? null, record.seq ?? null, said])
    if (seen.has(key)) continue
    seen.add(key)
    const where = JSON.stringify([on, folder.env, folder.root])
    if (declined.has(where)) continue
    return ask(on, said, folder, { key, where, asks })
  }
}

function ask(on, said, { env, root }, { key, where, asks }) {
  const question = t('Trust this folder?')
  const dialog = h(
    'dialog',
    { class: 'install-dialog trust-dialog', 'data-hmz': 'trust-dialog', 'aria-label': question },
    h('h3', {}, question),
    h('p', { 'data-hmz': 'trust-said' }, visible(said)),
    h(
      'div',
      { class: 'row' },
      h('button', { class: 'btn quiet', type: 'button', autofocus: true, 'data-hmz': 'trust-no', onclick: () => dialog.close('no') }, t('Not now@@trust')),
      h('button', { class: 'btn primary', type: 'button', 'data-hmz': 'trust-yes', onclick: () => dialog.close('yes') }, t('Trust this folder')),
    ),
  )
  shown = dialog
  dialog.addEventListener('close', async () => {
    dialog.remove()
    shown = null
    const answer = dialog.returnValue
    // The page gone elsewhere under it, nothing was answered: it is asked when next it is shown.
    if (answer === 'away') return void seen.delete(key)
    if (answer !== 'yes') return void declined.add(where)
    try {
      await asks('folders.trust', env ? { path: root, env } : { path: root }, { on })
    } catch (error) {
      return void toast(error.message, 6000)
    }
    const named = env ? t('{root} on {env}', { root: visible(root), env: visible(env) }) : visible(root)
    toast(t('Trusted {where}. Run it or send it again.', { where: named }), 6000)
  })
  document.body.append(dialog)
  modal(dialog, 'away')
}
