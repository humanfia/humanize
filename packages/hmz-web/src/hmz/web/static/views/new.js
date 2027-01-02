// A new epic, in the frame a new chat opens in: `New epic` in the bar, and the task typed into the
// box docked at the foot of the page, which Enter sends to start it. Under the box, at its left,
// what the epic is of, a picker each: `Folder`, `Flow` -- the flow it runs, named by a path or an
// id typed into its menu, or picked from the catalogue it lists -- and `Setup`, which opens and
// shuts the panel beside the form, `Flow setup` (views/flowsetup.js), where everything the epic
// is set up with stands, set up as this directory last started that flow. A flow picked is shown
// from its hmz.toml alone: nothing of it is fetched or run until `Load` over the box, or the start,
// is pressed, and beside it stands where the flow is, the machine, and that its code runs there as
// you, outside the sandbox (flow-load.js). Starting saves the set-up, and so does `Save setup` at
// the panel's foot, which starts nothing; over the box, once the flow is loaded, what the daemon
// says of the epic as it is set up (`flows.check`), asked a moment after each change. Picking a run
// up again is the same box, on that run. A new epic is of a flow: a new chat
// is a form of its own (views/newchat.js), which the sidebar opens beside this one. Which hmz
// serves it, the daemon, is the whole page's, picked at the foot
// of the sidebar and never here.

import { onceUp } from '../again.js'
import { call, given, hash } from '../api.js'
import { covered, focusing, go, stays } from '../app.js'
import { checker } from '../checked.js'
import { folderChip } from '../chips/environment.js'
import { composer } from '../composer.js'
import { NO_FOLDER } from '../desk.js'
import { empty, fill, h, icon, problem } from '../dom.js'
import { fetchedSaid, loadSaid } from '../flow-load.js'
import { flowPicker } from '../flow-picker.js'
import { shortFlow } from '../flowrefs.js'
import { ask } from '../held.js'
import { t } from '../i18n.js'
import { readBackends } from '../pickers.js'
import { firstWorkspace, folderFiles, goneNote, goneSaid, missing, unplaced, workspacePicker, workspaces } from '../places.js'
import { bar, choice, dragged, section, sidePanel } from '../shell.js'
import { toast } from '../ui.js'
import { flowSetup } from './flowsetup.js'

/** Where the catalogue is looked through: Flows, which is of no folder. */
const flowsAt = () => hash('/flows')

export function mount(root, { query }) {
  const resume = query.get('resume') || ''
  // Where the epic runs: the workspace the address names, or the one an epic picked up ran in --
  // or none, a directory of its own made as it starts, set up as where `hmz-web` started is.
  let scratch = query.get('scratch') === '1'
  let workspace = scratch ? '' : query.get('workspace') || ''
  const place = workspacePicker(scratch ? null : workspace, (path) => {
    scratch = path === null
    workspace = path || ''
    files.clear()
    load(named)
    // Gone since, or back: the form says so, or reads the flow named again.
  }, { none: true, hosted: true, went: (lost) => !scratch && lost !== gone && load(named || query.get('flow') || '') })
  // A task names a file as a first message does: `@` completes the paths of the folder picked.
  // An epic of no folder works in a directory made as it starts, which holds nothing to name yet.
  const files = folderFiles(() => (scratch ? '' : workspace))

  /** Whether the directory of the folder picked is gone: nothing is read of it, and nothing started in it. */
  let gone = false
  /** The flows the catalogue lists, whether they have been read yet, and why not where they could not be. */
  let flows = []
  let flowsRead = false
  let flowsError = null
  let backends = { clis: {}, installable: {}, envs: ['local'] }
  let runtimes = []
  /** The backup targets there are, and those a new epic goes to. */
  let backup = { targets: [], defaults: [] }
  /** The flow picked, as it was named: a path or an id, which every call names it by. */
  let named = ''
  /** The flow picked, as `flows.get` answers it, once read: from its hmz.toml until it is loaded. */
  let picked = null
  /** Whether the flow picked was loaded, by a press: what its code declares, read. */
  let loaded = false
  /** The epic picked up again, as `runs.get` answers it, once read. */
  let run = null
  /** What the flow picked is set up with, as the panel draws it. */
  let setup = null
  /** Whether the set-up drawn is that of the flow and workspace picked, and so may be checked. */
  let drawn = false
  /** Which workspace was read last: one read after another was picked draws nothing. */
  let loading = ''
  /** Which flow was chosen last: one read after another was chosen draws nothing. */
  let choosing = ''
  /** Whether the workspace could not be read: read again, it opens the flow chosen last. */
  let unloaded = false

  const flow = flowPicker({ rows: (close) => flowRows(close) })
  // The panel of what the flow picked is set up with, opened and shut from under the box.
  const setupButton = h('button', { class: 'chip-btn desk-chip setup-toggle', type: 'button', 'data-hmz': 'setup', 'aria-label': t('Setup'), hidden: true }, icon('panel'), h('span', { class: 'chip-value' }, t('Setup')))
  const panel = sidePanel(t('Flow setup'), { key: 'hmz-flow-panel', hmz: 'flow-setup', told: (open) => setupButton.setAttribute('aria-pressed', String(open && Boolean(picked))) })
  setupButton.addEventListener('click', () => panel.set(panel.node.hidden))
  // Not drawn until a flow is read, whatever this browser last left it as.
  panel.node.hidden = true

  const box = composer({
    placeholder: t('Describe the task'),
    label: t('Task'),
    empty: true,
    busy: t('Starting…'),
    submit: (task) => start(task),
    complete: files.complete,
    desk: { add: ['files'], able: () => (scratch || !workspace ? NO_FOLDER : ''), left: [folderChip(place).node, flow.node, setupButton] },
  })
  box.node.dataset.hmz = 'start'
  // Over the box: what the daemon says of the epic as it is set up, once its flow is loaded.
  const checkSaid = h('div', { class: 'new-check-said', 'data-hmz': 'new-check', 'aria-live': 'polite' })
  const checks = checker(
    (params) => call('flows.check', params, { behind: true }),
    (said) => fill(checkSaid, said && said.text ? h('p', { class: said.refused ? 'error' : 'note' }, said.text) : null, said ? fetchedSaid(said.fetched) : null),
  )
  // Over the box too, until the flow picked is loaded: the button that loads it, and beside it
  // where the flow is, the machine, and that its code runs there as you, outside the sandbox.
  const loadButton = h('button', { class: 'btn', type: 'button', 'data-hmz': 'flow-load' }, t('Load'))
  loadButton.addEventListener('click', () => loads().catch(() => {}))
  const loadRow = h('div', { class: 'new-load', 'data-hmz': 'new-load', hidden: true })
  // Said in the middle of the page where no flow is picked: how one is named.
  const lacking = h('div', { 'data-hmz': 'no-flow', hidden: true })
  const top = bar({ title: resume ? t('Resume epic') : t('New epic') })

  // The panel: what the flow is for, where each environment role works, and the rest of what it
  // is set up with -- and, at its foot, `Save setup`, which starts nothing. Of no folder nothing is written.
  const about = h('p', { class: 'greeting-about' })
  const resumed = h('div', { class: 'resumed' })
  // Its entries, where its package has several, each a flow to pick; and what loading it fetched.
  const entered = h('div', { class: 'flow-entries', 'data-hmz': 'flow-entries' })
  const fetched = h('div', { 'data-hmz': 'flow-fetched' })
  const rooms = h('div', { class: 'setup-rows setup-envs' })
  const rest = h('div', { class: 'form' })
  // Where each environment role works, first; a flow with none has nothing to say of it.
  const rooming = h('section', { class: 'option-group', 'data-hmz': 'setup-environment', hidden: true }, h('h3', {}, t('Environment')), rooms)
  const options = h('div', { class: 'options', 'data-hmz': 'options' }, rooming, rest)
  // Any change of the set-up has it checked again a moment later.
  for (const kind of ['input', 'change']) options.addEventListener(kind, () => check())
  const saving = h('button', { class: 'btn', type: 'button', 'data-hmz': 'save-setup', hidden: true }, t('Save setup'))
  saving.addEventListener('click', () => save())
  // Headed by its name in a row as high as the bar, as a chat's pane is; what scrolls under it, and `Save setup` at the foot.
  fill(panel.body, dragged(h('h2', { class: 'pane-title', 'data-hmz': 'pane-title' }, t('Flow setup')), 'deep', 'wide'), h('div', { class: 'panel-pane setup-pane' }, about, resumed, entered, fetched, options), h('div', { class: 'setup-foot' }, saving))

  fill(
    root,
    h(
      'div',
      { class: 'view view-new view-desk view-epic-new', 'data-hmz': 'new-epic' },
      top,
      h('div', { class: 'desk-body' }, h('div', { class: 'desk-column' }, lacking)),
      h('div', { class: 'dock desk-dock' }, h('div', { class: 'new-check' }, loadRow, checkSaid), box.node),
      panel.node,
    ),
  )

  /**
   * The menu of `Flow`: a path or an id typed, the flows the catalogue lists, and where it is
   * looked through. The catalogue is read as the menu first opens, never before.
   */
  function flowRows(close) {
    if (!redrawing) list()
    const field = h('input', { type: 'text', class: 'input mono', 'aria-label': t('A path or an id'), placeholder: t('A path or an id'), spellcheck: 'false', autocomplete: 'off', value: named })
    const form = h('form', { class: 'flow-named', 'data-hmz': 'flow-named' }, field, h('button', { class: 'btn small', type: 'submit' }, t('Show')))
    form.addEventListener('submit', (event) => {
      event.preventDefault()
      const text = field.value.trim()
      if (!text) return
      close()
      pick(text)
    })
    // Opened before the catalogue is read: said so, and made anew once it is.
    const unread = !flowsRead ? h('p', { class: 'popover-lede', role: 'status', 'data-hmz': 'flows-reading' }, t('Reading flows…')) : null
    const unlisted = flowsRead && flowsError ? h('p', { class: 'popover-lede error', 'data-hmz': 'flows-unread' }, flowsError) : null
    return [
      form,
      unread,
      unlisted,
      flows.length ? [section(t('Catalogue')), flows.map((one) => choice({ label: shortFlow(one.id), about: [one.id, one.description].filter(Boolean).join(' — '), chosen: named === one.id, act: () => pick(one.id), close }))] : null,
      h('hr'),
      choice({ label: t('Open Flows'), glyph: 'flows', href: flowsAt(), close }),
    ]
  }

  /** Reads what the catalogue lists, once: the menu is made anew with it, or with why it could not be. */
  let listing = null
  let redrawing = false
  function list() {
    listing ||= call('catalog.list', {}).then(
      (answer) => {
        flows = answer.flows
        flowsError = null
      },
      (error) => {
        flows = []
        flowsError = error instanceof Error ? error.message : String(error)
        // Asked again as the menu next opens.
        listing = null
      },
    ).finally(() => {
      flowsRead = true
      redrawing = true
      try {
        flow.again()
      } finally {
        redrawing = false
      }
    })
    return listing
  }

  /** Picks a flow, named by a path or an id: the panel opens on it. */
  function pick(name) {
    choose(name, null).then(() => picked && named === name && panel.open())
  }

  /** Says the flow drawn is being read again, rather than leave the last one standing as if current. */
  function reading(on) {
    unchecked()
    fill(about, on ? h('span', { class: 'loading', role: 'status' }, t('Reading…')) : picked ? picked.description || '' : '')
    options.classList.toggle('stale', on)
    options.toggleAttribute('aria-busy', on)
  }

  /** Draws nothing of a flow picked: no panel, no Setup, and the picker says none. */
  function unpicked() {
    choosing = ''
    named = ''
    picked = null
    loaded = false
    run = null
    flow.set('')
    loadRow.hidden = true
    fill(loadRow)
    fill(entered)
    fill(fetched)
    box.text.placeholder = t('Describe the task')
    setupButton.hidden = true
    panel.node.hidden = true
    fill(resumed)
    undrawn()
  }

  /** Reads what a workspace is set up with, and opens the flow it is asked for, if any. */
  async function load(wanted) {
    const mine = (loading = scratch ? 'none' : workspace || 'here')
    unloaded = false
    // Asked for now: what takes the focus while this is read keeps it.
    const focus = focusing()
    fill(box.said)
    reading(true)
    try {
      const ran = resume ? await call('runs.get', { name: resume }) : null
      if (mine !== loading) return
      if (ran && !workspace) {
        scratch = false
        workspace = ran.workspace
        place.set(workspace)
      }
      // Never one that went: the first that is there, which the control then names.
      if (!workspace) {
        workspace = await firstWorkspace()
        if (!scratch) place.set(workspace)
      }
      // One the address named, or picked and gone since, stays picked and is said to be gone,
      // rather than swapped for a folder nobody asked for. Unread, the daemon says so itself.
      gone = !scratch && missing(workspace, await workspaces().catch(() => null))
      if (mine !== loading) return
      if (gone) {
        reading(false)
        lacking.hidden = true
        unpicked()
        fill(box.said, goneNote(workspace))
        return
      }
      const [installed, saved, settings] = await Promise.all([readBackends(workspace), call('machines.list'), call('settings.get').catch(() => null)])
      if (mine !== loading) return
      backends = installed
      runtimes = saved.machines
      // Unread, nothing is picked and the epic goes where the defaults say.
      backup = settings ? settings.backup : { targets: [], defaults: [] }
      // None is picked until the user picks one: only the epic picked up, or a flow the address
      // names, is opened on -- and read from its hmz.toml alone.
      const name = (ran && ran.flow) || wanted || ''
      lacking.hidden = Boolean(name)
      if (!name) {
        // Nothing is picked, and nothing drawn of what was: the page says how one is named.
        reading(false)
        unpicked()
        if (!covered()) stays({ workspace: scratch ? '' : workspace, scratch: scratch ? '1' : '', flow: '', resume: '' })
        focus(box.text)
        fill(lacking, empty(t('No flow picked yet.'), t(' A new epic runs a flow: name one by its path or its id, or pick one the catalogue lists.'), h('a', { class: 'btn primary', href: flowsAt(), 'data-hmz': 'no-flow-open' }, t('Open Flows'))))
      } else return choose(name, ran, focus)
    } catch (error) {
      if (mine !== loading) return
      reading(false)
      fill(box.said, problem(error))
      unloaded = true
      // Another flow picked meanwhile stays the one picked.
      const was = choosing
      onceUp(error, () => load(choosing === was ? wanted : choosing), () => mine === loading)
    }
  }
  load(query.get('flow') || '')

  /**
   * Picks a flow, named by a path or an id, and reads it from its hmz.toml alone: nothing of it is
   * fetched or run. What it is set up with is drawn once it is loaded, by a press.
   */
  async function choose(name, ran, focus = focusing()) {
    choosing = name
    named = name
    loaded = false
    lacking.hidden = true
    // A refusal said of the flow before, or of none, is no longer so.
    fill(box.said)
    const at = workspace
    run = ran
    // The address of a dialog opened over it is the dialog's own.
    if (!covered()) stays({ workspace: scratch ? '' : workspace, scratch: scratch ? '1' : '', flow: name, resume: ran ? ran.name : '' })
    flow.set(shortFlow(name))
    setupButton.hidden = false
    // The panel is as this browser last left it, open the first time.
    if (panel.node.hidden && !setup) panel.keptAs('hmz-flow-panel', true)
    reading(true)
    let read
    try {
      read = await call('flows.get', given({ workspace, flow: name }))
    } catch (error) {
      if (choosing !== name) return
      reading(false)
      fill(box.said, problem(error))
      onceUp(error, () => choose(name, ran), () => choosing === name && at === workspace && !unloaded)
      return
    }
    // Another flow, or another workspace's, was chosen while this one was read.
    if (choosing !== name || at !== workspace) return
    picked = read
    reading(false)
    setupButton.setAttribute('aria-pressed', String(!panel.node.hidden))
    fill(resumed, ran ? h('p', { class: 'note' }, t('Picks up {name}, carrying on from where it stopped.', { name: ran.name })) : null)
    // What the page asked in the middle, asked in the box.
    box.text.placeholder = ran ? t('Describe the task') : t('What should {name} do?', { name: read.name || shortFlow(name) })
    undrawn()
    drawEntries(name, read)
    fill(fetched)
    // Not loaded: beside the button that loads it, where it is and what loading it does.
    fill(loadRow, loadButton, loadSaid(name))
    loadRow.hidden = false
    if (ran && !box.text.value) {
      box.text.value = ran.task
      box.text.dispatchEvent(new Event('input'))
    }
    // Typed into next -- but not from under a dialog opened over it, out of what is typed there,
    // nor out of Ai-chan's drawer beside it, nor out of what took the focus while this was read.
    focus(box.text)
  }

  /** Its entries, where its package has several: each picked names the flow anew with its key. */
  function drawEntries(name, read) {
    const entries = read.entries || []
    if (entries.length < 2) return fill(entered)
    const key = /:([A-Za-z0-9_][A-Za-z0-9_.-]*)$/.exec(read.ref || '')?.[1] || ''
    // The reference without its entry: a path's last `:` holds no `/`, an id's is after its version.
    const place = name.replace(/:[A-Za-z0-9_][A-Za-z0-9_.-]*$/, '')
    fill(
      entered,
      h('p', { class: 'dim' }, t('Entry points:')),
      h(
        'div',
        { class: 'row' },
        entries.map((one) => {
          const button = h('button', { class: ['chip', one.key === key && 'chosen'], type: 'button', 'data-entry': one.key, title: [one.name, one.description].filter(Boolean).join(' — '), 'aria-pressed': String(one.key === key) }, one.key)
          button.addEventListener('click', () => one.key !== key && pick(`${place}:${one.key}`))
          return button
        }),
      ),
    )
  }

  /**
   * Loads the flow picked, as the press of `Load` or of the start: fetched where it is named by an
   * id, and its code run, to read what it declares; then what it is set up with is drawn.
   */
  async function loads() {
    if (!named || !picked || gone) throw new Error(t('Pick a flow to run first: open Flow under the box and choose one.'))
    if (loaded) return
    const name = named
    const at = workspace
    const ran = run
    loadButton.disabled = true
    fill(box.said)
    reading(true)
    let read
    try {
      read = await call('flows.get', given({ workspace, flow: name, load: true }))
    } catch (error) {
      if (named !== name || at !== workspace) return
      reading(false)
      fill(box.said, problem(error))
      throw error
    } finally {
      loadButton.disabled = false
    }
    if (named !== name || at !== workspace) return
    picked = read
    loaded = true
    reading(false)
    loadRow.hidden = true
    fill(loadRow)
    fill(fetched, fetchedSaid(read.fetched))
    if (read.unknown) {
      fill(rest, h('p', { class: 'note', 'data-hmz': 'flow-unknown' }, t('What this flow declares is told once an epic of it has started.')))
      return
    }
    undrawn()
    setup = flowSetup(picked, {
      ran,
      kept: picked.remembered,
      backends,
      runtimes,
      backup,
      folder: scratch ? '' : workspace,
      changed: () => check(),
    })
    fill(rooms, setup.envs)
    rooming.hidden = !setup.envs.length
    fill(rest, setup.parts)
    saving.hidden = scratch
    drawn = true
    check()
  }

  /** Draws nothing of a flow's set-up. */
  function undrawn() {
    setup?.leave()
    setup = null
    fill(rooms)
    rooming.hidden = true
    fill(rest)
  }

  /** Says nothing of a check, and asks none, until the form is drawn again. */
  function unchecked() {
    drawn = false
    checks.stop()
    fill(checkSaid)
    saving.hidden = true
  }

  /** Has the daemon check the epic as the form now holds it; one the form cannot yet read is not asked. */
  function check() {
    if (!drawn || !picked || !setup || gone) return
    let said
    try {
      said = setup.gather()
    } catch {
      checks.stop()
      fill(checkSaid)
      return
    }
    checks.changed({ workspace, flow: named, ...said, resume: run ? run.at : false })
  }

  /** Writes down what the form holds as what the workspace runs the flow with, starting nothing. */
  async function save() {
    if (!picked || !setup || gone || scratch) return
    const mine = setup
    /** Says why it was not saved over the box, in place of what the check said. */
    const refused = (error) => {
      checks.stop()
      fill(checkSaid, h('p', { class: 'error' }, error instanceof Error ? error.message : String(error)))
    }
    let read
    try {
      read = setup.read()
    } catch (error) {
      error.mend?.()
      refused(error)
      return
    }
    saving.disabled = true
    try {
      await call('flows.setup', { workspace, flow: named, ...read })
      // Another flow, or another workspace's, drawn since says nothing of this one.
      if (mine !== setup) return
      mine.saved(read)
      toast(t('Setup saved.'))
      check()
    } catch (error) {
      if (mine === setup) refused(error)
    } finally {
      saving.disabled = false
    }
  }

  async function start(task) {
    if (gone) throw new Error(goneSaid(workspace))
    if (!named || !picked) {
      // Flow: None starts nothing: said, and the picker it is picked from has the focus.
      flow.button.focus()
      throw new Error(t('Pick a flow to run first: open Flow under the box and choose one.'))
    }
    // Started before it was loaded: the start is the press that loads it, said as the button says it.
    if (!loaded) await loads()
    if (!setup) throw new Error(t('What this flow declares is told once an epic of it has started.'))
    let read
    try {
      read = setup.read()
    } catch (error) {
      // What is missing is set in the panel: it opens there.
      panel.open()
      error.mend?.()
      throw error
    }
    // The answer says which host the epic went to, which the page follows.
    const started = await ask(workspace, 'start', { flow: named, task, ...read, resume: run ? run.at : false, ...(scratch ? { scratch } : {}) }).catch((error) => {
      throw unplaced(error, workspace)
    })
    go(`/live?${new URLSearchParams(given({ workspace: started.workspace, slot: started.slot }))}`)
  }

  // Back from making an account or a runtime, the pickers offer it.
  const back = () => {
    if (!location.hash.startsWith(hash('/settings'))) readBackends(workspace).catch(() => {})
  }
  window.addEventListener('hashchange', back)
  return () => {
    // Left, what is still being read draws nothing -- above all, it never puts its flow in the
    // address of the view the page went on to.
    loading = null
    choosing = null
    checks.stop()
    window.removeEventListener('hashchange', back)
    place.leave()
    setup?.leave()
  }
}
