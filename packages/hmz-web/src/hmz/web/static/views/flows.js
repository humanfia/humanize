// The flows, in the two pages `/flow` opens on in the terminal interface. Installed: a card for
// each entry point on offer on the daemon -- `id` for a flow of one, `id:key` for each of one of
// several -- by where it came from, each installed out of a flowverse with its version and any
// newer one, and what could not be read where flows are kept, and why; and, one opened, what it
// declares, with starting it, updating it and uninstalling it. The page is the daemon's and no
// folder's: it names, picks and depends on no workspace, and a workspace an address names is
// left out of it. Flowverses: a tab for every flowverse flows are installed out of -- not a
// project's flows or yours, which are places rather than flowverses -- the first open with no
// press, showing where it is fetched from and what names it, why it lists nothing where it is
// no flowverse, every flow it lists -- held in it or pointed at by a ref to a flow -- with every
// version of each, its `v<semver>` tags apart from its other ones, and what it skipped, and
// why; installing, switching, updating and uninstalling one; with adding, fetching and removing
// one. What a card or a tab opens stands under them, so that none moves. Where there is nothing
// to list, the page says so and offers what gets something there.

import { unread } from '../again.js'
import { call, given, hash, poll, refresh } from '../api.js'
import { covered, stays } from '../app.js'
import { confirming } from '../confirm.js'
import { acting, empty, fill, h, icon, iconButton, permitted, problem, runsAsYou } from '../dom.js'
import { t } from '../i18n.js'
import { entryOf, flowOf, harnessName, naming, verseName, versionName } from '../names.js'
import { afterPress } from '../press.js'
import { bar, picks, tabbed } from '../shell.js'
import { copy, menuOn, toast } from '../ui.js'

export function mount(root, { query }) {
  let tab = query.get('tab') === 'verses' ? 'verses' : 'installed'
  let chosen = query.get('flow') || ''
  let verse = query.get('verse') || ''
  const tabs = h('div', { class: 'flows-tabs' })
  const said = h('div', { class: 'flows-said', 'aria-live': 'polite' })
  const list = h('div', { class: 'gallery', 'data-hmz': 'flows' }, h('p', { class: 'loading', role: 'status' }, t('Reading the flows…')))
  const shown = h('section', { class: 'flow-detail', 'aria-live': 'polite', hidden: true })
  const page = h('div', { class: 'view-pad wide' }, tabs, said, list, shown)
  fill(root, h('div', { class: 'view' }, bar({ title: t('Flows') }), h('div', { class: 'view-scroll' }, page)))

  /** Every flowverse, what is installed out of them, and the newer versions there are. */
  let verses = null
  /** The entry points on offer, as `flows.list` last answered: a flow's are said where it is opened. */
  let offered = []
  /** What `flows.list` last answered, drawn again once what is installed and newer is read. */
  let flowsRead = null
  let stop = () => {}
  let stopVerses = () => {}
  // What was read is drawn once no press is on a card, and only on the tab it is of.
  const flowed = afterPress(list, (data, error) => tab === 'installed' && drawFlows(data, error))
  const versed = afterPress(list, (error) => tab === 'verses' && drawVerses(error))
  // It stands over the cards and what one opens, and would push them down from under a press.
  const updated = afterPress(page, drawUpdates)

  const watch = () => {
    stop()
    stopVerses()
    stays({ tab: tab === 'verses' ? 'verses' : '', flow: tab === 'installed' ? chosen : '', verse: tab === 'verses' ? verse : '' })
    // Picked by the keys, a tab is drawn again: the focus stays on it.
    const held = tabs.contains(document.activeElement)
    fill(tabs, tabbed([['installed', t('Installed')], ['verses', t('Flowverses')]], tab, (key) => {
      tab = key
      watch()
    }))
    if (held) tabs.querySelector('[aria-selected=true]').focus()
    stopVerses = poll('flowverses.list', {}, 30000, (data, error) => {
      if (data) verses = data
      if (!error) updated()
      if (tab === 'verses') versed(error)
      // The flows read first are drawn without what is newer: drawn again with it.
      else if (data && flowsRead) flowed(flowsRead)
    })
    if (tab === 'installed') {
      stop = poll('flows.list', {}, 30000, (data, error) => {
        // Known as it is read, not as it is drawn: drawn again meanwhile, it is not what was before.
        if (data) {
          flowsRead = data
          offered = data.flows
        }
        flowed(data, error)
      })
      if (chosen) show(chosen)
      else open()
    } else {
      stop = () => {}
      // The one the address names, or the first: the tabs, once read, open that one.
      if (verse) openVerse(verse)
      else if (verses) openVerse(verses.verses[0].name)
      else put()
    }
  }

  /** Puts what a card or a tab opened under them, or, of nothing, nothing: where the view is, unmoved. */
  function put(...made) {
    shown.hidden = !made.length
    fill(shown, ...made)
  }

  /**
   * Shows what a card opened, scrolled no further than it takes to be seen, nor so far that the
   * card it was opened from leaves the view.
   */
  function open(...made) {
    put(...made)
    if (!made.length) return
    const scroller = shown.closest('.view-scroll')
    const view = scroller.getBoundingClientRect()
    const box = shown.getBoundingClientRect()
    const card = list.querySelector('.card[aria-pressed=true]')
    const needed = Math.min(box.top - view.top, box.bottom - view.bottom)
    // How far under the view's top its card is, where the card is in the view to be kept there.
    const kept = card ? card.getBoundingClientRect().top - view.top : -1
    scroller.scrollTop += Math.max(0, kept < 0 ? needed : Math.min(needed, kept))
  }

  /** Says what changed -- in the page's words where it has them, else the daemon's -- and reads again what it changed. */
  async function change(method, body, done = '') {
    const answer = await call(method, given(body))
    fill(said, h('p', { class: 'note', role: 'status' }, done || answer.said || t('Done.')))
    refresh('flowverses.list')
    refresh('flows.list')
    return answer
  }

  /** What a card's menu does, said while it goes: then what changed, or a toast of why not. */
  function busy(doing, method, body, done) {
    fill(said, said.querySelector('[data-hmz=update-banner]'), h('p', { class: 'loading', role: 'status', 'data-hmz': 'busy' }, doing))
    change(method, body, done).catch((error) => {
      said.querySelector('[data-hmz=busy]')?.remove()
      toast(error.message)
    })
  }

  function drawUpdates() {
    const updates = verses ? verses.updates : []
    const banner = said.querySelector('[data-hmz=update-banner]')
    if (banner) banner.remove()
    if (!updates.length) return
    said.prepend(
      h(
        'div',
        { class: 'note', 'data-hmz': 'update-banner' },
        h('b', {}, t('{n} updates', { n: updates.length })),
        ' ',
        updates.map((one) => h('span', { class: 'chip' }, `${one.flow} ${one.from} → ${one.to}`)),
      ),
    )
  }

  // ------------------------------------------------------------------ installed

  /** Where an epic of the flow is started. */
  const newEpic = (flow) => hash(`/new?flow=${encodeURIComponent(flow)}`)

  /** Opens `Flowverses`, where a flow is installed from. */
  const browse = () => {
    tab = 'verses'
    chosen = ''
    watch()
    tabs.querySelector('[aria-selected=true]')?.focus()
  }

  function drawFlows(data, error) {
    if (!data) {
      fill(list, error ? problem(error) : h('p', { class: 'loading' }, t('Reading the flows…')))
      return
    }
    // An entry point is of the flow installed: `@theirs/demo:x` is `@theirs/demo`'s.
    const installedAs = Object.fromEntries(((verses && verses.installed) || []).map((one) => [one.flow, one]))
    const updatesOf = Object.fromEntries(((verses && verses.updates) || []).map((one) => [one.flow, one]))
    const installed = (name) => installedAs[flowOf(name)]
    const updates = (name) => updatesOf[flowOf(name)]
    const skipped = skippedOf(data.skipped || [], (one) => `${verseName(one.whose)} · ${one.at}`, 'flows-skipped')
    if (!data.flows.length) {
      fill(
        list,
        empty(
          t('No flows installed yet.'),
          t(' A flow is what an epic runs. Install one from a flowverse.'),
          h('button', { class: 'btn primary', type: 'button', 'data-hmz': 'flows-browse', onclick: browse }, t('Browse Flowverses')),
        ),
        skipped,
      )
      return
    }
    const whose = {}
    for (const one of data.flows) (whose[one.whose] ||= []).push(one)
    fill(
      list,
      Object.entries(whose).map(([from, flows]) =>
        h(
          'section',
          { class: 'gallery-group' },
          h('h2', { class: 'kicker' }, verseName(from)),
          h(
            'div',
            { class: 'cards' },
            flows.map((one) => {
              const card = h(
                'button',
                { class: ['card', one.name === chosen && 'chosen'], type: 'button', 'data-flow': one.name, 'aria-pressed': String(one.name === chosen) },
                h('span', { class: 'card-mark', 'aria-hidden': 'true' }, one.name.replace(/^@[^/]+\//, '').slice(0, 1).toUpperCase()),
                h(
                  'span',
                  { class: 'card-name' },
                  one.name,
                  installed(one.name) ? h('span', { class: 'node-tag version' }, installed(one.name).version) : null,
                  updates(one.name) ? h('span', { class: 'node-tag fresh version' }, t('{version} out', { version: updates(one.name).to })) : null,
                ),
                one.about ? h('span', { class: 'card-about' }, one.about) : null,
              )
              card.addEventListener('click', () => show(one.name))
              return menuOn(card, () => [
                { head: one.name },
                { label: t('New epic'), glyph: 'new', href: newEpic(one.name) },
                { label: t('Show'), glyph: 'open', act: () => show(one.name) },
                '-',
                updates(one.name) ? { label: t('Update to {version}', { version: updates(one.name).to }), glyph: 'download', act: () => busy(t('Updating {name}…', { name: flowOf(one.name) }), 'flowverses.install', { flow: flowOf(one.name), version: updates(one.name).to }) } : null,
                { label: t('Copy name'), glyph: 'copy', act: () => copy(one.name, t('Name copied')) },
              ])
            }),
          ),
        ),
      ),
      skipped,
    )
  }

  /**
   * What could not be read, and why, folded under how many: each where it is, `at` as `where`
   * says it, and why it was passed over. Nothing, for nothing skipped.
   */
  function skippedOf(skipped, where, hmz) {
    if (!skipped.length) return null
    return h(
      'details',
      { class: 'skipped', 'data-hmz': hmz },
      h('summary', {}, t('{n} skipped', { n: skipped.length })),
      h('ul', { class: 'tree' }, skipped.map((one) => h('li', { 'data-hmz': 'skipped' }, h('span', { class: 'mono' }, where(one)), h('div', { class: 'dim' }, one.why)))),
    )
  }

  async function show(name) {
    chosen = name
    // Read again under a dialog opened over it, the address is the dialog's own.
    if (!covered()) stays({ flow: name })
    for (const card of list.querySelectorAll('.card')) {
      card.classList.toggle('chosen', card.dataset.flow === name)
      card.setAttribute('aria-pressed', String(card.dataset.flow === name))
    }
    put(h('p', { class: 'loading', role: 'status' }, t('Reading {name}…', { name })))
    let flow
    try {
      // The entry points on offer, where none were read yet: a flow opened by its address.
      ;[flow, offered] = await Promise.all([call('flows.get', { name }), offered.length ? offered : call('flows.list', {}).then((data) => data.flows, () => offered)])
    } catch (error) {
      if (chosen === name) open(unread(error, () => show(name)))
      return
    }
    // Another flow was chosen while this one was read: what it says is no longer asked for.
    if (chosen !== name) return
    // Installed, updated and uninstalled is the flow, whichever of its entry points is open.
    const whole = flowOf(name)
    const installed = ((verses && verses.installed) || []).find((one) => one.flow === whole)
    const update = ((verses && verses.updates) || []).find((one) => one.flow === whole)
    const actions = [h('a', { class: 'btn primary', href: newEpic(flow.name) }, icon('new'), t('New epic'))]
    if (update) actions.push(acting(t('Update to {version}', { version: update.to }), () => change('flowverses.install', { flow: whole, version: update.to }), { busy: t('Updating…') }))
    if (installed) actions.push(confirming({ label: t('Uninstall'), ask: t('Uninstall {name}?', { name: whole }), yes: t('Uninstall'), no: t('Cancel'), act: () => change('flowverses.uninstall', { flow: whole }) }))
    const params = Object.entries(flow.params.properties || {})
    // Its other entry points, where it has several: each a flow of its own to start.
    const entries = entryOf(name) ? offered.filter((one) => flowOf(one.name) === whole && entryOf(one.name)) : []
    open(
      h('header', {}, h('div', {}, h('div', { class: 'kicker' }, installed ? `${verseName(installed.verse)} · ${installed.version}` : t('flow')), h('h2', {}, flow.name)), h('div', { class: 'row' }, actions)),
      update ? runsAsYou() : null,
      flow.description ? h('p', { class: 'prose' }, flow.description) : null,
      h(
        'dl',
        { class: 'facts' },
        h('dt', {}, t('ref')),
        h('dd', { class: 'mono' }, flow.ref),
        entries.length ? [h('dt', {}, t('entries')), h('dd', { 'data-hmz': 'entries' }, entries.map((one) => h('div', {}, h('b', { class: 'mono' }, `:${entryOf(one.name)}`), one.about ? h('span', { class: 'dim' }, ` — ${one.about}`) : null)))] : null,
        installed ? [h('dt', {}, t('source')), h('dd', { class: 'mono' }, installed.url || verseName(installed.verse))] : null,
        h('dt', {}, t('resumable')),
        h('dd', {}, flow.resumable ? t('yes') : t('no')),
        h('dt', {}, t('agents')),
        h('dd', {}, flow.agents.length ? flow.agents.map((role) => h('div', {}, h('b', {}, role.name), role.auto ? h('span', { class: 'dim' }, t(' (a person, answering here)')) : null, role.harness ? [' ', naming(h('span', { class: 'chip', title: role.harness }), (el) => fill(el, harnessName(role.harness)))] : null, role.auto ? null : h('div', { class: 'dim' }, permitted(role.permission)))) : '—'),
        h('dt', {}, t('environments')),
        h('dd', {}, flow.envs.length ? flow.envs.map((role) => h('div', {}, h('b', {}, role.name), role.auto ? h('span', { class: 'dim' }, t(' (the folder the epic runs in)')) : null, !role.auto && role.driver ? [' ', h('span', { class: 'chip', title: role.driver }, role.driver)] : null)) : '—'),
        h('dt', {}, t('params')),
        h('dd', {}, params.length ? params.map(([key, one]) => h('div', {}, one.title ? h('b', { title: key }, one.title) : h('b', { class: 'mono' }, key), one.description ? h('span', { class: 'dim' }, ` — ${one.description}`) : null)) : t('none')),
      ),
    )
  }

  // ------------------------------------------------------------------ flowverses

  function drawVerses(error) {
    if (!verses) {
      fill(list, error ? problem(error) : h('p', { class: 'loading' }, t('Reading the flowverses…')))
      return
    }
    // A tab says the name alone: where one is fetched from, and what state it is in, is said
    // once, in what it opens.
    const row = tabbed(verses.verses.map((one) => [one.name, verseName(one.name)]), verse, openVerse)
    row.classList.add('verse-tabs')
    row.setAttribute('aria-label', t('Flowverses'))
    row.dataset.hmz = 'verses'
    verses.verses.forEach((one, at) => {
      const tab = row.children[at]
      tab.dataset.verse = one.name
      tab.id = `verse-tab-${at}`
      // A long name is cut short on its tab, and said whole where it is pointed at -- with why
      // it lists nothing, where it is no flowverse.
      tab.title = one.error ? `${verseName(one.name)}: ${one.error}` : verseName(one.name)
      if (one.error) tab.dataset.error = 'true'
      menuOn(tab, () => [
        { head: one.url || verseName(one.name) },
        { label: t('Open'), glyph: 'open', act: () => openVerse(one.name) },
        !one.fixed || one.name === 'official' ? { label: t('Fetch'), glyph: 'resume', act: () => busy(t('Fetching {name}…', { name: verseName(one.name) }), 'flowverses.fetch', { name: one.name }, fetched(one.name)) } : null,
        one.url ? { label: t('Copy URL'), glyph: 'copy', act: () => copy(one.url, t('URL copied')) } : null,
      ])
    })
    // Its form closes when chosen again, onto the first flowverse.
    const add = iconButton('plus', t('Add flowverse'), { 'data-hmz': 'add-verse', 'aria-pressed': String(adding()), onclick: () => {
      if (adding()) return openVerse(verses.verses[0].name)
      verse = ''
      stays({ tab: 'verses' })
      choose('')
      add.setAttribute('aria-pressed', 'true')
      put(addVerse())
    } })
    // A ref to a flowverse passed over, its name taken, is said under the tabs: it names no tab.
    fill(list, h('div', { class: 'verse-bar' }, row, add), skippedOf(verses.skipped || [], (one) => one.at, 'verses-skipped'))
    labelled()
    // No press is asked for: the first is open, save where the form adding one is -- and in
    // place of one the address names that is not listed.
    if (!adding() && (!verse || (missed === verse && !listed(verse)))) openVerse(verses.verses[0].name)
  }

  /** Whether a flowverse of a name is among those listed. */
  const listed = (name) => verses.verses.some((one) => one.name === name)
  /** The flowverse asked for last that could not be read. */
  let missed = ''
  /** What is said once a flowverse is fetched, by the name the page gives it. */
  const fetched = (name) => t('Fetched {name}.', { name: verseName(name) })

  /** Says what is under the tabs is the panel of the tab picked, where one is. */
  function labelled() {
    const tab = list.querySelector('[role=tab][data-verse][aria-selected=true]')
    if (tab) {
      shown.setAttribute('role', 'tabpanel')
      shown.setAttribute('aria-labelledby', tab.id)
    } else {
      shown.removeAttribute('role')
      shown.removeAttribute('aria-labelledby')
    }
  }

  /** Whether the form adding a flowverse is what is shown. */
  const adding = () => Boolean(shown.querySelector('[data-hmz=add-verse-form]'))

  /** Marks the tab of the flowverse called `name` picked, and no other: Add flowverse's neither. */
  function choose(name) {
    const row = list.querySelector('[data-hmz=verses]')
    if (row) picks(row, name)
    labelled()
    list.querySelector('[data-hmz=add-verse]')?.setAttribute('aria-pressed', 'false')
  }

  function addVerse() {
    const url = h('input', { type: 'text', placeholder: t('git+URL, archive URL or path'), 'aria-label': t('URL'), required: true })
    const name = h('input', { type: 'text', placeholder: t('Name (optional)'), 'aria-label': t('Name') })
    const form = h('form', { class: 'form', 'data-hmz': 'add-verse-form' }, h('h2', {}, t('Add flowverse')), h('div', { class: 'row' }, h('label', { class: 'field' }, h('span', { class: 'label' }, t('URL')), url), h('label', { class: 'field' }, h('span', { class: 'label' }, t('Name')), name)), h('div', { class: 'row' }, h('button', { class: 'btn primary', type: 'submit' }, t('Add'))))
    form.addEventListener('submit', async (event) => {
      event.preventDefault()
      form.querySelector('.error')?.remove()
      const button = form.querySelector('button')
      button.disabled = true
      button.textContent = t('Adding…')
      try {
        const answer = await change('flowverses.add', { url: url.value.trim(), name: name.value.trim() })
        const added = String(answer.said || '').replace(/^added /, '')
        if (added) openVerse(added)
      } catch (error) {
        form.append(problem(error))
      } finally {
        button.disabled = false
        button.textContent = t('Add')
      }
    })
    return form
  }

  // What a tab opens stands right under the tabs, and is put there unscrolled: it is there on
  // arrival, and a long index must not carry the tabs out of the view.
  async function openVerse(name) {
    verse = name
    missed = ''
    if (!covered()) stays({ tab: 'verses', verse: name })
    choose(name)
    put(h('p', { class: 'loading', role: 'status' }, t('Reading {name}…', { name: verseName(name) })))
    // And the entry points on offer, which say what an installed flow of it is started as: asked
    // beside it, and said once they are read, holding up nothing of the rest.
    const entering = call('flows.list', {}).then((data) => data.flows, () => null)
    let index
    try {
      index = await call('flowverses.get', { name })
    } catch (error) {
      if (verse !== name) return
      // One that is not listed gives way to the first, at once or once they are read.
      if (verses && !listed(name)) return openVerse(verses.verses[0].name)
      missed = name
      put(unread(error, () => openVerse(name)))
      return
    }
    if (verse !== name) return
    // Fetching it again is the arrow right after its name: busy itself while it goes, and said
    // so where nothing moves for it, so that the arrow stays under what pressed it.
    const fetching = !index.fixed || name === 'official' ? iconButton('resume', t('Fetch'), { 'data-hmz': 'fetch-verse' }) : null
    const going = h('span', { class: 'sr-only', role: 'status', 'data-hmz': 'fetching-verse' })
    fetching?.addEventListener('click', async () => {
      if (fetching.getAttribute('aria-busy')) return
      fetching.setAttribute('aria-busy', 'true')
      going.textContent = t('Fetching {name}…', { name: verseName(name) })
      try {
        await change('flowverses.fetch', { name }, fetched(name))
        if (verse !== name) return
        // What it opened is drawn again, the arrow with it: the focus it held stays on it.
        const held = document.activeElement === fetching
        await openVerse(name)
        if (held && verse === name) shown.querySelector('[data-hmz=fetch-verse]')?.focus()
      } catch (error) {
        toast(error.message)
      } finally {
        going.textContent = ''
        fetching.removeAttribute('aria-busy')
      }
    })
    const remove = index.fixed ? null : confirming({ label: t('Remove'), ask: t('Remove {name} and every flow installed out of it?', { name }), yes: t('Remove'), no: t('Cancel'), act: async () => {
      await change('flowverses.remove', { name })
      // The first is Humanize's own, which is never removed.
      openVerse(verses.verses[0].name)
    } })
    // Nothing listed: fetched, it lists none, and another flowverse may; else it is yet to be
    // fetched, which the arrow by its name does, pressed from here.
    const adds = () => {
      list.querySelector('[data-hmz=add-verse]')?.click()
      shown.querySelector('[data-hmz=add-verse-form] input')?.focus()
    }
    // The arrow takes the focus, and keeps it once what it fetched is drawn.
    const fetches = () => {
      fetching.focus()
      fetching.click()
    }
    const nothing = () =>
      index.error
        ? null
        : index.fetched || !fetching
        ? empty(
            t('This flowverse lists no flow.'),
            t(' Add another flowverse to find more.'),
            h('button', { class: 'btn', type: 'button', 'data-hmz': 'verse-add', onclick: adds }, t('Add flowverse')),
          )
        : empty(
            t('Not fetched yet.'),
            t(' Fetch this flowverse to see what it lists.'),
            h('button', { class: 'btn primary', type: 'button', 'data-hmz': 'verse-fetch', onclick: fetches }, t('Fetch')),
          )
    /** What says each row's entry points, once they are read. */
    const entered = []
    put(
      h('header', {}, h('div', { class: 'verse-head' }, h('h2', { title: verseName(name) }, verseName(name)), fetching, fetching ? going : null), remove ? h('div', { class: 'row' }, remove) : null),
      h('p', { class: 'dim mono verse-url' }, index.url || t('local')),
      whence(index),
      index.edited ? h('p', { class: 'note' }, t('Something is written into it: fetching resets it to what its repository says.')) : null,
      index.error ? h('p', { class: 'error', role: 'alert', 'data-hmz': 'verse-error' }, index.error) : null,
      index.flows.length
        ? [runsAsYou(), h('div', { class: 'releases', 'data-hmz': 'index' }, index.flows.map((one) => release(name, one, entered)))]
        : nothing(),
      skippedOf(index.skipped, (one) => one.at, 'verse-skipped'),
    )
    for (const says of entered) says()
    const flows = await entering
    if (!flows || verse !== name) return
    offered = flows
    for (const says of entered) says()
  }

  /** Reads again what is installed and what is newer, before a flowverse is drawn on it. */
  async function relisted() {
    try {
      verses = await call('flowverses.list', {})
    } catch {
      // The poll reads it again.
    }
  }

  /**
   * What a flowverse is fetched from, and what names it -- Humanize itself, a ref to a flowverse in
   * the workspace, or one in your own flows -- as the daemon says them.
   */
  function whence(index) {
    const kind = { git: t('git repository'), archive: t('archive'), local: t('on the daemon’s machine') }[index.source]
    // One nothing names any more says so as its error, and has nothing to say here.
    if (!kind) return null
    const named = { builtin: t('Humanize’s own'), workspace: t('named in this workspace'), user: t('named in your flows') }[index.origin]
    return h('p', { class: 'row verse-whence', 'data-hmz': 'verse-whence' }, h('span', { class: 'node-tag', 'data-hmz': 'verse-source' }, kind), named ? h('span', { class: 'node-tag', 'data-hmz': 'verse-origin' }, named) : null)
  }

  /**
   * One flow a flowverse lists: what it is called and is, where a ref to a flow points, its entry
   * points once installed, and its versions -- the `v<semver>` tags apart from the other ones --
   * picked, installed, switched to or updated to, and uninstalled.
   */
  function release(name, one, entered) {
    // Newer than what this read of the flowverse says is installed: one said of another
    // version, read before an install, is not.
    const update = ((verses && verses.updates) || []).find((each) => each.flow === one.flow && each.from === one.installed)
    const option = (each) =>
      h(
        'option',
        { value: each.version, selected: each.version === one.installed },
        [each.version === one.default ? t('{version} (default)', { version: versionName(each) }) : versionName(each), each.version === one.installed ? ' ✓' : ''].join(''),
      )
    const ordered = one.versions.filter((each) => each.semver)
    const others = one.versions.filter((each) => !each.semver)
    // Where none is installed by default, one is to be picked: nothing installs before.
    const unpicked = !one.installed && !one.default && one.versions.length > 1 ? h('option', { value: '', disabled: true, selected: true }, t('Pick a version')) : null
    const pick = one.versions.length
      ? h(
          'select',
          { 'aria-label': t('Version of {name}', { name: one.id }) },
          unpicked,
          ordered.length && others.length ? [h('optgroup', { label: t('Releases') }, ordered.map(option)), h('optgroup', { label: t('Other tags') }, others.map(option))] : one.versions.map(option),
        )
      : null
    if (pick && !one.installed && !unpicked) pick.value = one.default || one.versions[0].version
    // Installed with a newer one out: that one, which is what installing it now does.
    if (pick && update) pick.value = update.to
    const label = () => (!one.installed ? t('Install') : update && pick.value === update.to ? t('Update') : t('Switch'))
    const go = pick
      ? acting(label(), async () => {
          try {
            await change('flowverses.install', { flow: one.flow, version: pick.value })
          } catch (error) {
            // Said by what it pressed, which then says again what it does with what is picked.
            setTimeout(ready)
            throw error
          }
          await relisted()
          openVerse(name)
        }, { kind: 'btn small', busy: t('Installing…') })
      : null
    const button = go && go.querySelector('button')
    const ready = () => {
      button.textContent = label()
      button.disabled = !pick.value || pick.value === one.installed
    }
    if (pick) {
      pick.addEventListener('change', ready)
      ready()
    }
    const remove = one.installed ? confirming({ label: t('Uninstall'), ask: t('Uninstall {name}?', { name: one.flow }), yes: t('Uninstall'), no: t('Cancel'), small: true, act: async () => {
      await change('flowverses.uninstall', { flow: one.flow })
      await relisted()
      openVerse(name)
    } }) : null
    const entries = h('div', { class: 'dim', 'data-hmz': 'entries', hidden: true })
    // Not installed, or offered bare: what its hmz.toml declares, as the flowverse lists it.
    const declared = !one.installed || (one.entries || []).length > 1 ? one.entries || [] : []
    entered.push(() => {
      const named = one.installed ? offered.filter((each) => flowOf(each.name) === one.flow && entryOf(each.name)) : []
      const chips = named.length
        ? named.map((each) => h('span', { class: 'chip mono', title: each.about || '' }, each.name))
        : declared.map((each) => h('span', { class: 'chip mono', title: [each.name, each.description].filter(Boolean).join(' — ') }, declared.length > 1 ? `${one.flow}:${each.key}` : one.flow))
      entries.hidden = !chips.length
      fill(entries, chips.length ? [t('Entry points:'), ' ', chips] : null)
    })
    return h(
      'div',
      { class: 'release', 'data-hmz': 'release', 'data-flow': one.flow, 'data-kind': one.kind },
      h(
        'div',
        {},
        h('b', {}, one.name || one.id),
        one.name && one.name !== one.id ? h('span', { class: 'mono dim', 'data-hmz': 'flow-id' }, one.id, ' ') : null,
        h('span', { class: 'node-tag' }, one.kind === 'ref' ? t('ref') : t('held here')),
        ' ',
        one.installed ? h('span', { class: 'node-tag version' }, t('{version} installed', { version: one.installed })) : null,
        update ? [' ', h('span', { class: 'node-tag fresh version', 'data-hmz': 'release-update' }, t('{version} out', { version: update.to }))] : null,
        one.description ? h('div', { class: 'dim' }, one.description) : null,
        one.kind === 'ref' && one.url ? h('div', { class: 'dim mono', 'data-hmz': 'flow-url' }, one.url) : null,
        entries,
        one.versions.length ? null : h('div', { class: 'dim' }, t('No version found; see what was skipped.')),
      ),
      // The version and what installs it end the line, whatever else it offers standing before them.
      h('div', { class: 'row' }, remove, pick, go),
    )
  }

  watch()
  return () => {
    stop()
    stopVerses()
  }
}
