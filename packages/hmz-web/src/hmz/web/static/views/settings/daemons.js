// The daemons the page can show, as this browser keeps them: Local, this machine's own, which is
// always there, and every remote daemon kept beside it -- each with how it is reached and how far
// reaching it has got. A new one is reached over one of the carriers beneath it, all side by side:
// SSH, a Host of the ssh config or one written a part at a time; or TCP and P2P, each with the
// secret the other daemon made. Beside the form, what the one chosen is and what the other machine
// needs for it. One is reached again, changed, or taken away, asked first. Under Local's line are
// its secrets: those another machine reaches it with over TCP and P2P, each made, rotated and
// revoked here.

import { call, daemon, daemons, forget, hello, kindOf, known, onState, providers, reconnect, stateOf } from '../../api.js'
import { onto } from '../../app.js'
import { confirming } from '../../confirm.js'
import { acting, ago, copier, fill, h, icon, iconButton, problem, when } from '../../dom.js'
import { pieces, t } from '../../i18n.js'
import { modal } from '../../layers.js'
import { logs } from '../../logged.js'
import { pathPicker } from '../../paths.js'
import { explainDaemonFailure, formatDaemonDiagnostics } from '../../rpc/diagnostics.js'
import { routeKind, trusted } from '../../rpc/routes.js'

/** How far reaching each state has got, by a glyph, so nothing is said by colour alone. */
const STATES = {
  up: '●',
  connecting: '◐',
  asking: '◐',
  installing: '◐',
  failed: '✕',
  idle: '○',
}

/** How far reaching has got, as the page says it. */
const SAID = { up: t('up'), connecting: t('connecting'), asking: t('asking@@link'), installing: t('installing'), failed: t('failed'), idle: t('idle@@link') }

/**
 * The carriers a daemon is reached over, side by side as the form offers them: what each is
 * called, the kind of route it writes, and a route of that kind, as the page's pipe providers are
 * asked whether they open it.
 */
const CARRIERS = {
  ssh: ['SSH', 'ssh', 'ssh://host'],
  tcp: ['TCP', 'tcp', 'tcp://host:1'],
  p2p: ['P2P', 'p2p', 'p2p'],
}

/** What a carrier opened with a secret needs of the other machine, said beside the form. */
const SECRET_NEEDS = () =>
  pieces('The other machine makes a secret: run {command} there and paste it here. Its daemon has to listen for this carrier.', {
    command: h('code', { class: 'mono' }, 'hmz secret create <name>'),
  })

/**
 * What each carrier is and what the other machine needs for it, said beside the form: what it is
 * called, then a paragraph each.
 */
const ABOUT = {
  ssh: () => [
    t('Reach over SSH'),
    t('Reaches a machine the way ssh does, with your own keys and SSH config. Nothing has to run there first: hmz is started over the connection, and installed where it is missing. You are never asked for a password.'),
    t('Pick a Host of ~/.ssh/config, resolved through your config every time; or Custom, to write the host a part at a time.'),
  ],
  tcp: () => [t('Reach over TCP'), t('A port the other daemon listens on, reached straight and encrypted with its secret.'), SECRET_NEEDS()],
  p2p: () => [t('Reach over P2P'), t('A direct path found through public signalling, for a machine with no open port; encrypted with its secret.'), SECRET_NEEDS()],
}

export function draw(holder) {
  const listing = h('section', { class: 'panel', 'data-hmz': 'daemons' }, h('p', { class: 'loading', role: 'status' }, t('Reading the daemons…')))
  const writing = h('section', { class: 'panel', 'data-hmz': 'write-daemon' })
  fill(holder, listing, writing)
  let entries = []
  let editing = null
  let gone = false
  const states = new Map()
  const connects = new Map()
  // Where Local is: this machine, or the WSL distribution hmz runs in there.
  const where = h('td', { class: 'mono dim' }, t('this machine'))
  hello('local').then((said) => fill(where, said.wsl ? `${said.wsl} (WSL)` : said.machine || t('this machine')), () => {})
  // Local's secrets, under its line, kept as they are drawn however often the listing is.
  const secrets = drawSecrets()

  /** Reads the daemons again, and draws them. */
  async function read() {
    const mine = await known()
    if (gone) return
    entries = mine
    drawListing()
  }

  // A daemon's state, drawn again where it changes; Local up lists its secrets.
  const unwatch = onState((name, now) => {
    if (gone) return
    if (states.has(name)) {
      const entry = entries.find((one) => one.name === name) || { name, routes: [] }
      fill(states.get(name), shownState(now, entry))
    }
    // A daemon that is reached offers no Connect.
    if (connects.has(name)) connects.get(name).hidden = now.state === 'up'
    if (name === 'local') secrets.drawn(now.state === 'up')
  })

  /** The Connect of one daemon's line, drawn only while the daemon is not reached. */
  function connect(name) {
    const button = acting(t('Connect'), () => reconnect(name), { kind: 'btn small quiet', busy: t('Connecting…') })
    button.hidden = stateOf(name).state === 'up'
    connects.set(name, button)
    return button
  }

  function drawListing() {
    states.clear()
    connects.clear()
    secrets.drawn(stateOf('local').state === 'up')
    const rows = entries.map((one) => {
      const local = one.name === 'local'
      // The daemon the whole page shows is said on its line; any other is switched to from its own.
      const shown = one.name === daemon()
      const use = shown ? null : h('button', { class: 'btn small', type: 'button', 'data-hmz': 'daemon-use', onclick: () => onto(one.name) }, t('Switch'))
      states.set(one.name, h('td', {}, shownState(stateOf(one.name), one)))
      const line = h(
        'tr',
        { 'data-hmz': 'daemon', 'data-name': one.name },
        h('td', {}, h('span', { class: 'daemon-named' }, h('b', {}, local ? t('Local') : one.name), shown ? h('span', { class: 'chip', 'data-hmz': 'daemon-current' }, t('Current')) : null)),
        h('td', { 'data-hmz': 'daemon-via' }, local ? '' : kindOf(one)),
        local ? where : h('td', { class: 'mono' }, reached(one)),
        states.get(one.name),
        h(
          'td',
          {},
          local
            ? h('div', { class: 'row' }, use, connect('local'))
            : h(
                'div',
                { class: 'row' },
                use,
                connect(one.name),
                h('button', { class: 'btn small quiet', type: 'button', onclick: () => edit(one) }, t('Edit')),
                confirming({
                  label: t('Remove'),
                  ask: t('Remove {name}?', { name: one.name }),
                  yes: t('Remove'),
                  small: true,
                  act: async () => {
                    // How to reach it is all that goes: its machine keeps everything as it is.
                    await daemons.remove(one.name)
                    forget(one.name)
                    // Another daemon may go by its name next: nothing kept of its conversations is that one's.
                    logs.dropOf(one.name)
                    if (editing && editing.name === one.name) (editing = null), drawWriting()
                    await read()
                  },
                }),
              ),
        ),
      )
      return local ? [line, h('tr', { class: 'daemon-own', 'data-hmz': 'daemon-own', 'data-name': one.name }, h('td', { colspan: '5' }, secrets.node))] : [line]
    })
    fill(
      listing,
      h('h2', {}, t('Daemons')),
      h(
        'p',
        { class: 'dim', 'data-hmz': 'daemons-about' },
        t('Every machine this page reaches. The page shows one of them at a time: switch to another here, or from the menu at the foot of the sidebar. Under Local are its secrets, which other machines reach it with over TCP and P2P.'),
      ),
      entries.length > 1 ? null : h('p', { class: 'dim', 'data-hmz': 'daemons-none' }, t('Only Local so far. Add another machine under New daemon.')),
      h('div', { class: 'table-wrap' }, h('table', { class: 'daemons-table' }, h('thead', {}, h('tr', {}, h('th', {}, t('Name')), h('th', {}, t('Kind')), h('th', {}, t('Address')), h('th', {}, t('State')), h('th', {}, ''))), h('tbody', {}, rows))),
    )
  }

  function edit(one) {
    editing = one
    drawWriting()
    writing.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  function drawWriting() {
    const was = editing || { name: '', routes: [] }
    const carrier = editing ? carrierOf(editing) : Object.keys(CARRIERS).find(opens) || 'ssh'
    const fields = parsed(was.routes[0] || '')
    let made = () => ({})
    let hosts = null
    // The hosts of Local's ssh config, as its ssh driver finds them, read once a carrier asks for them.
    const offered = () => (hosts ||= call('machines.discover', { driver: 'ssh' }, { on: 'local' }).then((said) => (said.found || []).map((one) => ({ alias: (one.config && one.config.alias) || one.name }))))
    const name = text('daemon-name', was.name, 'gpu-box', { required: true })
    const kinds = h('div', { class: 'segmented', role: 'group', 'aria-label': t('Kind'), 'data-hmz': 'daemon-kind' })
    const body = h('div', { class: 'grid' })
    const about = h('aside', { class: 'daemon-about', 'data-hmz': 'daemon-about', 'aria-live': 'polite' })
    // The routes after the one its carrier writes, in the order tried: every one where the first
    // is of no carrier the form offers, which its carrier's field then leaves as it is.
    const odd = Boolean(editing) && CARRIERS[carrier][1] !== routeKind(was.routes[0] || '')
    const more = routeList(odd ? was.routes : was.routes.slice(1), 'daemon-routes')
    const routes = h('div', { class: 'grid' })
    const pressed = (label, on, act) => h('button', { type: 'button', 'aria-pressed': String(on), onclick: act }, label)
    const pick = (chosen) => {
      fill(
        kinds,
        Object.entries(CARRIERS)
          .filter(([key]) => opens(key) && (!editing || key === chosen))
          .map(([key, [label]]) => pressed(label, key === chosen, () => key !== chosen && pick(key))),
      )
      made = { ssh: drawSsh, tcp: drawTcp, p2p: drawP2p }[chosen]()
      fill(routes, editing ? part(odd ? t('Routes') : t('More routes'), 'daemon-routes', more.node, true, t('Tried in this order, each as tcp://host:port, p2p or another route.')) : null)
      const [title, ...said] = ABOUT[chosen]()
      fill(about, h('h3', {}, title), said.map((one) => h('p', {}, one)))
    }

    /** The secret a TCP or P2P daemon is reached with: never shown again, kept where none is typed. */
    function secretField() {
      const keeps = Boolean(editing?.secret)
      const input = h('input', { type: 'password', id: 'daemon-secret', autocomplete: 'off', spellcheck: 'false', placeholder: keeps ? t('Left empty, kept as it is') : 'xxxx-xxxx-xxxx-…' })
      return {
        node: part(t('Secret'), 'daemon-secret', input, true, t('A secret the other daemon made, which this browser keeps.')),
        read() {
          const typed = input.value.trim()
          if (!typed) return {}
          // Read as a secret is read, and kept as one is written.
          const read = typed.replace(/[\s-]/g, '').toLowerCase()
          if (!/^[a-z2-7]{32}$/.test(read)) throw new Error(t('That is not a secret.'))
          return { secret: read.match(/.{4}/g).join('-') }
        },
      }
    }

    /** TCP: the address the other daemon listens on, and its secret. */
    function drawTcp() {
      const first = was.routes[0] || ''
      const address = text('daemon-address', routeKind(first) === 'tcp' ? first.slice('tcp://'.length) : '', 'host:port')
      const secret = secretField()
      fill(body, part(t('Address'), 'daemon-address', address, true, t('Where the other daemon listens, as host:port.')), secret.node)
      return () => {
        if (odd && !address.value.trim()) return { route: '', ...secret.read() }
        const route = `tcp://${address.value.trim()}`
        if (routeKind(route) !== 'tcp') throw new Error(t('Say the address as {example}.', { example: 'host:port' }))
        return { route, ...secret.read() }
      }
    }

    /** P2P: the secret alone, which finds the other daemon too. */
    function drawP2p() {
      const secret = secretField()
      fill(body, secret.node)
      return () => ({ route: 'p2p', ...secret.read() })
    }

    /** SSH: a Host of the ssh config, reached as ssh resolves it; or Custom, written a part at a time. */
    function drawSsh() {
      const taken = new Set(entries.flatMap((one) => one.routes))
      const aliased = editing && /^ssh:\/\/[^@:?]+$/.test(was.routes[0] || '')
      const custom = editing && !aliased
      const own = aliased ? [fields.host] : []
      const options = (list, first) => [
        h('option', { value: '' }, first),
        list.map((one) => h('option', { value: one, selected: aliased && one === fields.host }, one)),
        h('option', { value: CUSTOM, selected: custom }, t('Custom')),
      ]
      const alias = h('select', { id: 'daemon-alias' }, options(own, t('Reading SSH config…')))
      const said = h('div')
      const stored = custom ? fields : {}
      const host = text('daemon-host', stored.host, 'box.example')
      const user = text('daemon-user', stored.user, 'me')
      const port = h('input', { type: 'number', id: 'daemon-port', min: '1', max: '65535', step: '1', value: stored.port ? String(stored.port) : '', placeholder: '22' })
      const key = pathPicker({ value: stored.identity || '', files: true, label: t('Identity file'), id: 'daemon-identity', placeholder: '~/.ssh/id_ed25519', from: 'local' })
      const jump = text('daemon-jump', stored.jump, 'user@jump')
      const extra = pairs(stored.options || [], 'daemon-options')
      const written = h(
        'div',
        { class: 'grid wide', 'data-hmz': 'daemon-custom' },
        part(t('Host'), 'daemon-host', host),
        part(t('User'), 'daemon-user', user),
        part(t('Port'), 'daemon-port', port),
        part(t('Identity file'), 'daemon-identity', key.node),
        part(t('Proxy jump'), 'daemon-jump', jump),
        part(t('SSH options'), 'daemon-options', extra.node, true),
      )
      const shown = () => (written.hidden = alias.value !== CUSTOM)
      offered().then(
        (found) => {
          // Those not added yet, and an edited daemon's own.
          const list = [...own, ...found.map((one) => one.alias).filter((one) => !own.includes(one) && !taken.has(sshRoute({ host: one })))]
          const chosen = alias.value
          fill(alias, options(list, t('Pick a host')))
          alias.value = chosen
        },
        (error) => fill(said, problem(error)),
      )
      alias.addEventListener('change', () => {
        shown()
        if (alias.value && alias.value !== CUSTOM && !name.value.trim()) name.value = alias.value.replace(/[^A-Za-z0-9._-]/g, '-').replace(/^[._-]+/, '')
      })
      shown()
      // Its secret is for the untrusted routes tried after it, where it has any.
      const secret = secretField()
      fill(body, part(t('Host'), 'daemon-alias', h('div', {}, alias, said), true, t('Hosts come from ~/.ssh/config.')), written, secret.node)
      return () => {
        if (alias.value !== CUSTOM) {
          if (!alias.value) throw new Error(t('Pick a host of your SSH config.'))
          return { route: sshRoute({ host: alias.value }), ...secret.read() }
        }
        if (!host.value.trim()) throw new Error(t('Say the host.'))
        return { route: sshRoute({ host: host.value.trim(), user: user.value.trim(), port: port.value, identity: key.value(), jump: jump.value.trim(), options: extra.read() }), ...secret.read() }
      }
    }

    /** Writes what the form holds: the daemon kept as its routes say, with its secret where it has one. */
    async function save() {
      const { route, secret } = made()
      const called = name.value.trim()
      const routes = route ? [route, ...more.read().filter((one) => one !== route)] : more.read()
      if (!routes.length) throw new Error(t('A daemon needs at least one route.'))
      // An untrusted route is opened with a secret alone: one typed, or the one kept.
      const bare = !secret && !editing?.secret && routes.find((one) => routeKind(one) && !trusted(one))
      if (bare) throw new Error(t('{route} needs the secret of the daemon it reaches.', { route: bare }))
      const changes = { name: called, routes, ...(secret ? { secret } : {}) }
      if (editing) {
        await daemons.update(editing.name, changes)
        // Reached afresh, by its new name, routes or secret.
        forget(editing.name)
        // What was kept of its conversations may be another machine's from here on.
        logs.dropOf(editing.name)
      } else {
        await daemons.add(changes)
      }
      editing = null
      drawWriting()
      await read()
    }

    fill(
      writing,
      h('h2', {}, editing ? t('Edit {name}', { name: editing.name }) : t('New daemon')),
      h(
        'div',
        { class: 'daemon-write' },
        h(
          'form',
          { class: 'form', onsubmit: (event) => event.preventDefault() },
          h('div', { class: 'row' }, kinds),
          h('div', { class: 'grid' }, part(t('Name'), 'daemon-name', name, false, t('What this page calls it: letters, digits, ., _ and -.'))),
          body,
          routes,
          h(
            'div',
            { class: 'row' },
            acting(editing ? t('Save') : t('Add'), save, { kind: 'btn primary', busy: t('Saving…') }),
            editing ? h('button', { class: 'btn quiet', type: 'button', onclick: () => ((editing = null), drawWriting()) }, t('New daemon')) : null,
          ),
        ),
        about,
      ),
    )
    pick(carrier)
  }

  /**
   * Local's secrets, once it is up: each its name, when it was made and last used, rotated or
   * revoked, each asked first; one more made under a name. A secret made or rotated is shown
   * once, in a dialog, to be typed into the other machine.
   */
  function drawSecrets() {
    const node = h('div', { class: 'form', 'data-hmz': 'daemon-secrets' })
    const listed = h('div', { 'data-hmz': 'secrets' })
    let up = null
    const on = { on: 'local' }
    /** Shows a secret just made, this once. */
    const show = ({ name, secret }) => {
      const dialog = h(
        'dialog',
        { class: 'secret-dialog', 'data-hmz': 'secret-shown', 'aria-label': name },
        h('h3', {}, name),
        h('p', {}, h('code', { class: 'mono', 'data-hmz': 'secret-value' }, secret)),
        h('p', { class: 'dim' }, t('Type this secret into the client now; it is not shown again.')),
        h('div', { class: 'row' }, copier(t('Copy'), secret), h('button', { class: 'btn primary', type: 'button', autofocus: true, onclick: () => dialog.close() }, t('Done@@close'))),
      )
      dialog.addEventListener('close', () => dialog.remove())
      document.body.append(dialog)
      modal(dialog)
    }
    const row = (one) =>
      h(
        'li',
        { class: 'row', 'data-hmz': 'secret', 'data-name': one.name },
        h('b', {}, one.name),
        h('span', { class: 'dim' }, t('made {when}', { when: when(one.created) })),
        h('span', { class: 'dim' }, one.used ? t('used {when}', { when: ago(one.used) }) : t('never used')),
        confirming({
          label: t('Rotate'),
          ask: t('Rotate {name}? Whoever reaches this daemon with it is cut off until given the new one.', { name: one.name }),
          yes: t('Rotate'),
          small: true,
          danger: false,
          act: async () => (show(await call('secrets.rotate', { name: one.name }, on)), list()),
        }),
        confirming({
          label: t('Revoke'),
          ask: t('Revoke {name}?', { name: one.name }),
          yes: t('Revoke'),
          small: true,
          act: async () => (await call('secrets.revoke', { name: one.name }, on), list()),
        }),
      )
    const list = () =>
      call('secrets.list', {}, on).then(
        (answer) => fill(listed, answer.length ? h('ul', { class: 'list-rows' }, answer.map(row)) : h('p', { class: 'dim' }, t('No secret yet.'))),
        (error) => fill(listed, problem(error)),
      )
    const naming = text('secret-name', '', 'laptop')
    const make = acting(
      t('New secret'),
      async () => {
        const name = naming.value.trim()
        if (!name) throw new Error(t('Say a name for the secret.'))
        show(await call('secrets.generate', { name }, on))
        naming.value = ''
        await list()
      },
      { kind: 'btn small', busy: t('Making the secret…') },
    )
    return {
      node,
      /** Draws them again where Local has come up or gone since. */
      drawn(now) {
        if (up === now) return
        up = now
        const heading = h('h3', {}, t('Secrets'))
        const about = h('p', { class: 'dim', 'data-hmz': 'secrets-about' }, t('A secret is what another machine types to reach Local over TCP or P2P: make one for each.'))
        const give = h('p', { class: 'note', 'data-hmz': 'secrets-give' }, t('Whoever holds a secret can do on this machine what you can.'))
        if (!now) return fill(node, heading, about, h('p', { class: 'dim', 'data-hmz': 'secrets-none' }, t('Not reached. Connect to it to see its secrets.')))
        // A line is held for them while they are read, so that what is under it moves the least.
        fill(listed, h('p', { class: 'loading', role: 'status' }, t('Reading the secrets…')))
        list()
        fill(node, heading, about, give, listed, h('div', { class: 'row' }, part(t('Name'), 'secret-name', naming, false, t('Lowercase letters, digits and -.')), make))
      },
    }
  }

  read()
    .catch((error) => fill(listing, h('h2', {}, t('Daemons')), problem(error)))
    .then(() => {
      if (holder.contains(writing)) drawWriting()
    })
  return () => {
    gone = true
    unwatch()
  }
}

function shownState({ state, detail = '' }, entry = { name: '', routes: [] }) {
  if (state !== 'failed') {
    return h(
      'div',
      { class: ['daemon-state', `daemon-${state}`], 'data-hmz': 'daemon-state' },
      h('span', { class: 'glyph', 'aria-hidden': 'true' }, STATES[state] || '·'),
      h('span', {}, SAID[state] || state),
      detail ? h('div', { class: 'dim daemon-detail' }, detail) : null,
    )
  }
  const explained = explainDaemonFailure({ name: entry.name, routes: entry.routes || [], state, detail })
  const copy = copier(t('Copy diagnostics'), () =>
    formatDaemonDiagnostics({ name: entry.name, routes: entry.routes || [], state, detail }),
  )
  return h(
    'div',
    { class: ['daemon-state', 'daemon-failed'], 'data-hmz': 'daemon-state' },
    h('span', { class: 'glyph', 'aria-hidden': 'true' }, STATES.failed),
    h('span', {}, SAID.failed),
    h('div', { class: 'daemon-reason', 'data-hmz': 'daemon-cause' }, explained.cause),
    h('div', { class: 'dim daemon-detail', 'data-hmz': 'daemon-next' }, explained.nextStep),
    detail ? h('div', { class: 'dim mono daemon-detail', 'data-hmz': 'daemon-raw-detail' }, detail) : null,
    h(
      'div',
      { class: 'row daemon-help', 'data-hmz': 'daemon-help' },
      h(
        'a',
        { class: 'daemon-help-link', href: explained.helpUrl, target: '_blank', rel: 'noopener noreferrer', 'data-hmz': 'daemon-help-link' },
        t('Troubleshooting'),
      ),
      copy,
    ),
  )
}

/** An `ssh` route's parts, percent-decoded; nothing for any other route. */
function parsed(route) {
  const found = /^ssh:\/\/(?:([^@/?]*)@)?(\[[^\]]*\]|[^:/?]*)(?::([0-9]*))?(?:\?(.*))?$/.exec(route)
  if (!found) return {}
  const decoded = (text) => {
    try {
      return decodeURIComponent(text)
    } catch {
      return text
    }
  }
  const said = { user: decoded(found[1] || ''), host: decoded(found[2] || ''), port: found[3] || '', identity: '', jump: '', options: [] }
  for (const param of (found[4] || '').split('&').filter(Boolean)) {
    const [key, ...rest] = param.split('=')
    const value = decoded(rest.join('='))
    if (key === 'identity') said.identity = value
    else if (key === 'jump') said.jump = value
    else if (key === 'option') {
      const [option, ...more] = value.split('=')
      said.options.push([option, more.join('=')])
    }
  }
  return said
}

/** An `ssh` route of its parts, each percent-encoded. */
function sshRoute({ host, user = '', port = '', identity = '', jump = '', options = [] }) {
  const params = [
    ...(identity ? [`identity=${encodeURIComponent(identity)}`] : []),
    ...(jump ? [`jump=${encodeURIComponent(jump)}`] : []),
    ...options.map(([key, value]) => `option=${encodeURIComponent(`${key}=${value}`)}`),
  ]
  return `ssh://${user ? `${encodeURIComponent(user)}@` : ''}${host.startsWith('[') ? host : encodeURIComponent(host)}${port ? `:${port}` : ''}${params.length ? `?${params.join('&')}` : ''}`
}

/** What stands in the SSH host dropdown for a host written a part at a time. */
const CUSTOM = '\u0000custom'

/** Whether a pipe provider here opens a carrier's routes. */
function opens(carrier) {
  return providers.some((one) => one.opens(CARRIERS[carrier][2]))
}

/** The carrier a daemon is reached over, by its first route; TCP for a route of another kind. */
function carrierOf(one) {
  const kind = routeKind(one.routes[0] || '')
  return Object.keys(CARRIERS).find((key) => CARRIERS[key][1] === kind) || 'tcp'
}


function text(id, value, placeholder, extra = {}) {
  return h('input', { type: 'text', id, value: value || '', placeholder, autocomplete: 'off', spellcheck: 'false', ...extra })
}

/** A field: what it is called, what is written in it, and under it, where given, what it is for. */
function part(label, id, input, wide = false, hint = '') {
  return h('div', { class: ['field', wide && 'wide'] }, h('label', { for: id }, label), input, hint ? h('div', { class: 'hint' }, hint) : null)
}

/** Where a daemon is reached, as its routes say, the first first. */
function reached(one) {
  return one.routes.join(', ')
}

/** Routes, one a row, in the order tried: one more added, any taken away or moved up. */
function routeList(values, id) {
  const rows = h('div', { class: 'list-rows', id, 'data-hmz': 'route-editor' })
  const add = h('button', { class: 'btn small quiet', type: 'button' }, icon('plus'), t('Add'))
  const row = (value) => {
    const line = h(
      'div',
      { class: 'list-row' },
      h('input', { type: 'text', value, placeholder: 'tcp://host:port', 'aria-label': t('Route'), class: 'route', spellcheck: 'false' }),
      iconButton('up', t('Move up'), { class: 'small', onclick: () => line.previousElementSibling && line.previousElementSibling.before(line) }),
      iconButton('close', t('Remove'), { class: 'small', onclick: () => line.remove() }),
    )
    rows.append(line)
  }
  for (const value of values) row(value)
  add.addEventListener('click', () => {
    row('')
    rows.lastElementChild.querySelector('input').focus()
  })
  return {
    node: h('div', { class: 'list-editor' }, rows, add),
    read: () => [...rows.querySelectorAll('.route')].map((input) => input.value.trim()).filter(Boolean),
  }
}

/** SSH options, a name and its value a row, in order and any name more than once: one more added, any taken away. */
function pairs(values, id) {
  const rows = h('div', { class: 'list-rows', id, 'data-hmz': 'pair-editor' })
  const add = h('button', { class: 'btn small quiet', type: 'button' }, icon('plus'), t('Add'))
  const row = (key, value) => {
    const line = h(
      'div',
      { class: 'list-row' },
      h('input', { type: 'text', value: key, placeholder: t('Name'), 'aria-label': t('Option'), class: 'pair-key' }),
      h('input', { type: 'text', value, placeholder: t('Value'), 'aria-label': t('Value'), class: 'pair-value' }),
      iconButton('close', t('Remove'), { class: 'small', onclick: () => line.remove() }),
    )
    rows.append(line)
  }
  for (const [key, value] of values) row(key, String(value))
  add.addEventListener('click', () => {
    row('', '')
    rows.lastElementChild.querySelector('input').focus()
  })
  return {
    node: h('div', { class: 'list-editor' }, rows, add),
    read: () => [...rows.children].map((line) => [line.querySelector('.pair-key').value.trim(), line.querySelector('.pair-value').value.trim()]).filter(([key]) => key),
  }
}
