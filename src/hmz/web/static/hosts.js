// The hosts of a folder, as `hosts.list` lists them -- every host whose workspace it is, but an
// Ai-chan conversation's, which is hers and no folder's -- what each says of itself
// (`hosts.status`), letting their clients go (`hosts.detach`) and stopping them (`hosts.stop`)
// (Sections 3.5.7.2 and 3.11.4.5 of protocol/web/web.md). Nothing here starts a host.

import { call } from './api.js'
import { t } from './i18n.js'

/** The entries of a `hosts.list` answer held for a folder; none for no folder. */
export function heldIn(answer, path) {
  if (!path) return []
  return ((answer && answer.held) || []).filter((one) => one.workspace === path && !String(one.slot || '').startsWith('ai:'))
}

/** The hosts the daemon holds for a folder now. */
export async function hostsOf(path, { on } = {}) {
  return heldIn(await call('hosts.list', {}, { on }), path)
}

/** What a host holds, by its status: an epic, by its flow; a chat, by its name; or nothing. */
export function holding(status) {
  const kind = status.epic_kind || ''
  if (kind === 'flow') return [t('an epic'), status.flow].filter(Boolean).join(' · ')
  if (kind === 'chat') return [t('a chat'), status.chat].filter(Boolean).join(' · ')
  return t('nothing')
}

/** The clients attached to a host, by its status: how many, and each by its name. */
export function clientsOf(status) {
  const names = (status.clients || []).map((one) => one.name || one.client).filter(Boolean)
  const n = status.attached ?? names.length
  return names.length ? `${n} (${names.join(', ')})` : String(n)
}

/**
 * Asks the same of each host given, every one of them whatever the others answer: what those that
 * answered said, or else the first refusal. A host gone meanwhile (404) has nothing left to
 * answer, and is passed over.
 */
async function each(hosts, method, on) {
  const settled = await Promise.allSettled(hosts.map((one) => call(method, { workspace: one.workspace, slot: one.slot }, { on })))
  const refused = settled.filter((one) => one.status === 'rejected' && one.reason?.status !== 404)
  if (refused.length) throw refused[0].reason
  return settled.filter((one) => one.status === 'fulfilled').map((one) => one.value)
}

/** Lets every client of each host given go, leaving what runs there: how many were let go. */
export async function letGo(hosts, { on } = {}) {
  return (await each(hosts, 'hosts.detach', on)).reduce((sum, answer) => sum + (Number(answer && answer.let_go) || 0), 0)
}

/** Stops each host given, and with it every epic and chat it runs. */
export async function stopHosts(hosts, { on } = {}) {
  await each(hosts, 'hosts.stop', on)
}
