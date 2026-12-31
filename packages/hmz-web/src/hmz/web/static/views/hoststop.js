// `#/hosts/stop?workspace=<path>`: stopping a folder's hosts, asked first in a dialog over the
// page: which folder, that every epic and chat running there stops, then `Cancel` and `Stop host`.
// A folder the daemon holds no host for has nothing to
// stop, and says so; what the daemon refuses is said in the dialog, in its words.

import { unread } from '../again.js'
import { refresh } from '../api.js'
import { shut } from '../app.js'
import { fill, h, problem } from '../dom.js'
import { hostsOf, stopHosts } from '../hosts.js'
import { t } from '../i18n.js'
import { nameOf } from '../places.js'
import { dragged } from '../shell.js'
import { toast } from '../ui.js'

export function mount(root, { parts, query }) {
  // Only `stop` is a page of it, and only of a folder named.
  const workspace = parts[1] === 'stop' ? query.get('workspace') || '' : ''
  const said = h('div', { class: 'delete-said', role: 'alert' })
  const doing = h('button', { class: 'btn danger', type: 'button', disabled: true, 'data-hmz': 'stop-host-confirm' }, t('Stop host'))
  const keep = h('button', { class: 'btn quiet', type: 'button', 'data-first': true, 'data-hmz': 'stop-host-cancel', onclick: shut }, t('Cancel'))
  // Styled as deleting a chat is: a small dialog of one question.
  root.classList.add('dialog-delete', 'dialog-stop-host')
  root.setAttribute('aria-label', t('Stop host'))
  fill(
    root,
    dragged(h('div', { class: 'dialog-head delete-head' }, h('h2', { class: 'dialog-title' }, t('Stop host'))), 'deep', 'narrow'),
    h(
      'div',
      { class: 'dialog-body delete-body' },
      h('p', { class: 'delete-title', title: workspace, 'data-hmz': 'stop-host-folder' }, nameOf(workspace) || workspace),
      h('p', { class: 'delete-about' }, t('Every epic and chat running in {path} stops with its host.', { path: workspace })),
      said,
    ),
    h('div', { class: 'dialog-foot delete-foot' }, keep, doing),
  )
  let gone = false
  const reads = () => hostsOf(workspace).then(
    (hosting) => {
      if (gone) return
      fill(said)
      if (hosting.length) doing.disabled = false
      else fill(said, h('p', { 'data-hmz': 'no-host' }, t('No host runs for this folder.')))
    },
    (error) => !gone && fill(said, unread(error, reads)),
  )
  reads()
  doing.addEventListener('click', async () => {
    doing.disabled = keep.disabled = true
    doing.textContent = t('Stopping…')
    fill(said)
    try {
      // Those it holds as the answer is given: one started since the dialog opened stops too.
      await stopHosts(await hostsOf(workspace))
    } catch (error) {
      if (gone) return
      fill(said, problem(error))
      doing.disabled = keep.disabled = false
      doing.textContent = t('Stop host')
      return
    }
    refresh('hosts.list')
    refresh('hosts.running')
    toast(t('Stopping'))
    if (!gone) shut()
  })
  return () => {
    gone = true
  }
}
