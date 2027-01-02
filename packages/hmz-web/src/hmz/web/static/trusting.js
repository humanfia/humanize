// A session refused for the project settings of a folder not trusted as they are now
// (`FolderUntrusted`): the daemon's message names each file and ends with the command that trusts
// them. The page asks once, in a dialog over whatever it shows, whether to trust that folder.
// `Trust this folder` trusts it (`folders.trust`), after which the epic can be run or the message
// sent again; `Not now`, Escape and a press beside it leave it, and a folder so answered is not
// asked about again while the page is open.

import { call } from './api.js'
import { h } from './dom.js'
import { t } from './i18n.js'
import { modal } from './layers.js'
import { toast } from './ui.js'

/** The command the daemon's message ends with: the machine where it is another, and the folder. */
const COMMAND = /Trust them with `hmz env trust (?:--env (\S+) )?([^`]+)`\.?\s*$/

/**
 * The folder a message says to trust, read off the command it ends with.
 *
 * @param {string} said What the daemon said, with the class it names before it or without.
 * @returns {{env: string, root: string}|null} The machine, '' for the daemon's own, and the root.
 */
export function untrusted(said) {
  const found = COMMAND.exec(String(said || ''))
  return found ? { env: found[1] || '', root: found[2] } : null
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
    h('p', { 'data-hmz': 'trust-said' }, said),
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
    toast(t('Trusted {where}. Run it or send it again.', { where: env ? t('{root} on {env}', { root, env }) : root }), 6000)
  })
  document.body.append(dialog)
  modal(dialog, 'away')
}
