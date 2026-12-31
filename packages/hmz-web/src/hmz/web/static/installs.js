// Asking before hmz is installed on a remote daemon's machine: while a daemon is `asking`, a dialog
// over whatever the page shows, one daemon at a time. Humanize Desktop asks as well where there is
// an hmz and not the programs of its own release, which it says in the detail. `Install` answers
// yes; `Not now`, Escape and a press beside it answer no; and it goes, unanswered, once the daemon
// is no longer asking.

import { answer, onState } from './api.js'
import { h } from './dom.js'
import { t } from './i18n.js'
import { modal } from './layers.js'

/** The daemons asking, in the order they began to, and the detail each does with. */
const asking = new Map()
/** The dialog shown, and the daemon it asks about. */
let shown = null

/** What is asked about a daemon: with an hmz there, `detail` says which, and why that is not enough. */
function question(name, detail) {
  const [, bare] = /^(hmz\b.*) is there without its programs\.$/.exec(detail) ?? []
  if (bare) return t('{there} is on {name} without its programs. Install them? "Not now" connects through that hmz, which has to fetch them itself.', { there: bare, name })
  const [, old] = /^(hmz\b.*) is there, and is too old to be reached\.$/.exec(detail) ?? []
  if (old) return t('{there} on {name} is too old to be reached. Install a newer release beside it? {there} stays.', { there: old, name })
  const [, there, ours] = /^(hmz\b.*) is there, and not (hmz .+)\.$/.exec(detail) ?? []
  if (!there) return t('hmz is not installed on {name}. Install it?', { name })
  return t('{there} is on {name}, and not {ours}. Install {ours} beside it? {there} stays, and "Not now" connects through it.', { there, name, ours })
}

/** Asks about the daemon that has waited longest, where nothing is asked yet. */
function ask() {
  const [name, detail] = asking.entries().next().value ?? []
  if (shown || name === undefined) return
  const text = question(name, detail)
  const dialog = h(
    'dialog',
    { class: 'install-dialog', 'data-hmz': 'install-dialog', 'data-daemon': name, 'aria-label': text },
    h('p', {}, text),
    h(
      'div',
      { class: 'row' },
      h('button', { class: 'btn quiet', type: 'button', autofocus: true, 'data-hmz': 'install-no', onclick: () => dialog.close('no') }, t('Not now')),
      h('button', { class: 'btn primary', type: 'button', 'data-hmz': 'install-yes', onclick: () => dialog.close('yes') }, t('Install')),
    ),
  )
  shown = { name, dialog }
  dialog.addEventListener('close', () => {
    dialog.remove()
    shown = null
    // The page gone elsewhere under it, the daemon still asks; no longer asking, nobody is answered.
    if (dialog.returnValue !== 'away' && asking.delete(name)) answer(name, dialog.returnValue === 'yes')
    ask()
  })
  document.body.append(dialog)
  modal(dialog, 'away')
}

onState((name, { state, detail }) => {
  if (state === 'asking') asking.set(name, detail)
  else if (asking.delete(name) && shown?.name === name) shown.dialog.close('away')
  ask()
})
