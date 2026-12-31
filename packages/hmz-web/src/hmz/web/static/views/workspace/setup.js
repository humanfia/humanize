// What a workspace was last set up with: the flow it opens on and every flow set up there -- its
// directory is said over the page, by the dialog -- and
// forgetting all of it -- which also stops it being offered, where no epic ran there -- and,
// under it, `Host status`: each host the daemon holds for it, as it says of itself, or that none
// runs, which starts none. The workspace is the one the dialog is of (views/workspace.js).

import { unread } from '../../again.js'
import { confirming } from '../../confirm.js'
import { fill, h, when } from '../../dom.js'
import { clientsOf, heldIn, holding } from '../../hosts.js'
import { t } from '../../i18n.js'

export function draw(holder, query, parts, scope) {
  const body = h('div', { class: 'reading' }, h('p', { class: 'loading', role: 'status' }, t('Reading the settings…')))
  const host = h('section', { class: 'panel', 'data-hmz': 'workspace-host' }, h('h2', {}, t('Host status')), h('p', { class: 'loading', role: 'status' }, t('Reading the host…')))
  fill(holder, body, host)

  const shown = (settings, forgot) => {
    fill(
      body,
      h(
        'section',
        { class: 'panel' },
        h(
          'dl',
          { class: 'facts' },
          h('dt', {}, t('default flow')),
          h('dd', {}, settings.flow || t('none')),
          h('dt', {}, t('configured')),
          h('dd', {}, settings.flows.length ? settings.flows.join(', ') : t('none')),
        ),
        forgot === undefined ? null : h('p', { class: 'note', role: 'status' }, forgot ? t('Forgotten.') : t('Nothing to forget.')),
        h(
          'p',
          { class: 'row' },
          confirming({
            label: t('Forget'),
            ask: settings.flows.length ? t('Forget how {n} flows were set up here?', { n: settings.flows.length }) : t('Forget how every flows were set up here?'),
            yes: t('Forget'),
            no: t('Cancel'),
            act: async () => {
              const answer = await scope.call('settings.forget', { workspace: settings.workspace })
              shown(answer, answer.forgot)
            },
          }),
        ),
      ),
    )
  }

  const settings = () => scope
    .call('settings.get', { workspace: scope.workspace })
    .then(shown)
    .catch((error) => fill(body, unread(error, settings)))
  settings()

  const hosts = () => hosted(scope)
    .then((statuses) =>
      fill(
        host,
        h('h2', {}, t('Host status')),
        statuses.length ? statuses.map(facts) : h('p', { class: 'note', 'data-hmz': 'no-host' }, t('No host runs for this folder.')),
      ),
    )
    .catch((error) => fill(host, h('h2', {}, t('Host status')), unread(error, hosts)))
  hosts()
}

/** What each host held for the workspace says of itself, in the order taken on. */
async function hosted(scope) {
  const held = heldIn(await scope.call('hosts.list'), scope.workspace)
  // One that answers for none is said by its entry in the list.
  return Promise.all(held.map((one) => scope.call('hosts.status', { workspace: one.workspace, slot: one.slot }).catch(() => ({ ...one, attached: 0 }))))
}

/** One host, as it says of itself: its slot where it is no workspace's own, its process, when it started, its clients and what it holds. */
function facts(status) {
  return h(
    'dl',
    { class: 'facts', 'data-hmz': 'host', 'data-slot': status.slot || '' },
    status.slot ? [h('dt', {}, t('slot')), h('dd', { class: 'mono' }, status.slot)] : null,
    h('dt', {}, t('process id')),
    h('dd', { class: 'mono', 'data-hmz': 'host-pid' }, String(status.pid)),
    h('dt', {}, t('started')),
    h('dd', {}, when(status.started) || t('none')),
    h('dt', {}, t('clients')),
    h('dd', {}, clientsOf(status)),
    h('dt', {}, t('holds')),
    h('dd', {}, holding(status)),
  )
}
