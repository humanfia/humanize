// A new epic, in the frame a new chat opens in: `New epic` in the bar, and the task typed into the
// box docked at the foot of the page, which Enter sends to start it. Under the box, at its left,
// what the epic is of, a picker each: `Folder`, `Flow` -- the flow it runs, picked from a menu
// over it, which also copies one into the folder's own flows to be edited there -- and `Setup`,
// which opens and shuts the panel beside the form, `Flow setup` (views/flowsetup.js), where
// everything the epic is set up with stands, set up as this directory last started that flow.
// Starting saves it, and so does `Save setup` at the panel's foot, which starts nothing; over the
// box, what the daemon says of the epic as it is set up (`flows.check`), asked a moment after each
// change. Picking a run up again is the same box, on that run. A new epic is of a flow: a new chat
// is a form of its own (views/newchat.js), which the sidebar opens beside this one. Which hmz
// serves it, the daemon, is the whole page's, picked at the foot
// of the sidebar and never here.

import { call, given, hash, refresh } from '../api.js'
import { covered, focusing, go, stays } from '../app.js'
import { checker } from '../checked.js'
import { folderChip } from '../chips/environment.js'
import { composer } from '../composer.js'
import { NO_FOLDER } from '../desk.js'
import { empty, fill, h, icon, problem } from '../dom.js'
import { flowPicker } from '../flow-picker.js'
import { ask } from '../held.js'
import { t } from '../i18n.js'
import { readBackends } from '../pickers.js'
import { pathPicker } from '../paths.js'
import { firstWorkspace, folderFiles, goneNote, goneSaid, mine, missing, nameOf, there, unplaced, workspacePicker, workspaces } from '../places.js'
import { bar, choice, dragged, narrow, section, sidePanel } from '../shell.js'
import { toast } from '../ui.js'
import { flowSetup } from './flowsetup.js'

/** Where a flow is installed from: Flows, which is of no folder, on its flowverses. */
const flowsAt = () => hash('/flows?tab=verses')

export function mount(root, { query }) {
  const resume = query.get('resume') || ''
  // Where the epic runs: the workspace the address names, or the one an epic picked up ran in --
  // or none, a directory of its own made as it starts, set up as where `hmz web` started is.
  let scratch = query.get('scratch') === '1'
  let workspace = scratch ? '' : query.get('workspace') || ''
  const place = workspacePicker(scratch ? null : workspace, (path) => {
    scratch = path === null
    workspace = path || ''
    files.clear()
    load(picked ? picked.name : '')
    // Gone since, or back: the form says so, or reads what the folder offers again.
  }, { none: true, hosted: true, went: (lost) => !scratch && lost !== gone && load(picked ? picked.name : query.get('flow') || ''), onList: () => syncFold() })
  // A task names a file as a first message does: `@` completes the paths of the folder picked.
  // An epic of no folder works in a directory made as it starts, which holds nothing to name yet.
  const files = folderFiles(() => (scratch ? '' : workspace))

  /** Whether the directory of the folder picked is gone: nothing is read of it, and nothing started in it. */
  let gone = false
  /** The flows on offer in the workspace picked, and whether they have been read yet. */
  let flows = []
  let flowsRead = false
  let backends = { clis: {}, installable: {}, envs: ['local'] }
  let runtimes = []
  /** The backup targets there are, and those a new epic goes to. */
  let backup = { targets: [], defaults: [] }
  /** The flow picked, as `flows.get` answers it, once read. */
  let picked = null
  /** The epic picked up again, as `runs.get` answers it, once read. */
  let run = null
  /** What the flow picked is set up with, as the panel draws it. */
  let setup = null
  /** Whether the set-up drawn is that of the flow and workspace picked, and so may be checked. */
  let drawn = false
  /** What a copy made is set up with, by the copy's name, until it is drawn. */
  let carried = null
  /** Which workspace was read last: one read after another was picked draws nothing. */
  let loading = ''
  /** Which flow was chosen last: one read after another was chosen draws nothing. */
  let choosing = ''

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
  // Over the box: what the daemon says of the epic as it is set up.
  const checkSaid = h('div', { class: 'new-check-said', 'data-hmz': 'new-check', 'aria-live': 'polite' })
  const checks = checker(
    (params) => call('flows.check', params, { behind: true }),
    (said) => fill(checkSaid, said ? h('p', { class: said.refused ? 'error' : 'note' }, said.text) : null),
  )
  // Said in the middle of the page where no flow is on offer: hmz ships none.
  const lacking = h('div', { 'data-hmz': 'no-flow', hidden: true })
  const top = bar({ title: resume ? t('Resume epic') : t('New epic') })

  // The panel: what the flow is for, where each environment role works, and the rest of what it
  // is set up with -- and, at its foot, `Save setup`, which starts nothing. Of no folder nothing is written.
  const about = h('p', { class: 'greeting-about' })
  const resumed = h('div', { class: 'resumed' })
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
  fill(panel.body, dragged(h('h2', { class: 'pane-title', 'data-hmz': 'pane-title' }, t('Flow setup')), 'deep', 'wide'), h('div', { class: 'panel-pane setup-pane' }, about, resumed, options), h('div', { class: 'setup-foot' }, saving))

  // Phone-only collapsible panel showing folder, flow, and Setup shortcut even while the keyboard is open.
  const foldSummaryText = h('span', { class: 'mobile-setup-summary' })
  const foldBody = h('div', { class: 'mobile-setup-body' })
  const mobileFold = h(
    'details',
    { class: 'mobile-setup-fold', 'data-hmz': 'mobile-setup-fold' },
    h('summary', { class: 'mobile-setup-head', 'data-hmz': 'mobile-setup-toggle' }, icon('flows'), foldSummaryText, icon('down')),
    foldBody,
  )
  /**
   * Whether the flow picked can be copied into the folder picked: a new epic, not one picked up
   * again; the folder read and there; and the flow not already its own.
   */
  const copyable = () => Boolean(picked && !resume && !scratch && workspace && !gone && !options.hasAttribute('aria-busy') && !flows.some((one) => one.whose === 'local' && one.name === picked.name))

  /** Whether the inline "Open folder…" form inside the phone summary fold is open. */
  let foldOpening = false
  let foldFolderErr = ''
  const foldFolderPicker = pathPicker({ label: t('Folder'), placeholder: '~/project' })
  foldFolderPicker.input.dataset.hmz = 'fold-workspace-path'

  function syncFold() {
    const folderLabel = scratch ? t('No folder') : workspace ? (gone ? t('{name} (missing)', { name: nameOf(workspace) }) : nameOf(workspace)) : '…'
    const flowLabel = picked ? picked.name : t('None')
    foldSummaryText.textContent = `${t('Folder')}: ${folderLabel} · ${t('Flow@@picker')}: ${flowLabel}`
    const pickFolder = (to) => {
      foldOpening = false
      foldFolderErr = ''
      if ((to === null) === scratch && (to || '') === workspace) {
        syncFold()
        return
      }
      scratch = to === null
      workspace = to || ''
      place.set(to)
      files.clear()
      load(picked ? picked.name : '')
    }
    const available = place.listed().filter((one) => there(one) || one.path === workspace)
    let folderForm = null
    if (foldOpening) {
      const openBtn = h('button', { class: 'btn small primary', type: 'submit', 'data-hmz': 'fold-folder-submit' }, t('Open'))
      const errNote = foldFolderErr ? h('span', { class: 'hint', role: 'alert' }, foldFolderErr) : null
      folderForm = h(
        'form',
        {
          class: 'mobile-folder-form',
          'data-hmz': 'fold-folder-form',
          onsubmit: async (event) => {
            event.preventDefault()
            if (openBtn.disabled) return
            openBtn.disabled = true
            openBtn.textContent = t('Opening…')
            try {
              const answer = await call('workspaces.add', { workspace: foldFolderPicker.input.value.trim(), ...(await mine()) })
              refresh('workspaces.list')
              foldFolderPicker.input.value = ''
              foldOpening = false
              foldFolderErr = ''
              pickFolder(answer.kept)
            } catch (error) {
              foldFolderErr = error instanceof Error ? error.message : String(error)
              openBtn.disabled = false
              openBtn.textContent = t('Open')
              syncFold()
            }
          },
        },
        foldFolderPicker.node,
        h(
          'div',
          { class: 'mobile-folder-actions' },
          openBtn,
          h(
            'button',
            {
              class: 'btn small quiet',
              type: 'button',
              onclick: () => {
                foldOpening = false
                foldFolderErr = ''
                syncFold()
              },
            },
            t('Cancel'),
          ),
        ),
        errNote,
      )
    }
    fill(
      foldBody,
      h(
        'div',
        { class: 'mobile-setup-group' },
        h('span', { class: 'label' }, t('Folder')),
        h(
          'div',
          { class: 'mobile-setup-choices' },
          h(
            'button',
            {
              type: 'button',
              class: ['btn small', scratch && 'primary'],
              'data-hmz': 'fold-folder-none',
              'aria-pressed': String(scratch),
              onclick: () => pickFolder(null),
            },
            t('No folder'),
          ),
          available.map((one) =>
            h(
              'button',
              {
                type: 'button',
                class: ['btn small', !scratch && workspace === one.path && 'primary'],
                'data-hmz': 'fold-folder',
                'data-folder': one.path,
                'aria-pressed': String(!scratch && workspace === one.path),
                onclick: () => pickFolder(one.path),
              },
              one.name || nameOf(one.path),
            ),
          ),
          h(
            'button',
            {
              type: 'button',
              class: 'btn small quiet',
              'data-hmz': 'fold-open-folder',
              'aria-expanded': String(foldOpening),
              onclick: () => {
                foldOpening = !foldOpening
                foldFolderErr = ''
                syncFold()
                if (foldOpening) foldFolderPicker.input.focus()
              },
            },
            icon('plus'),
            t('Open folder…'),
          ),
        ),
        folderForm,
      ),
      h(
        'div',
        { class: 'mobile-setup-group' },
        h('span', { class: 'label' }, t('Flow@@picker')),
        flows.length
          ? h(
              'div',
              { class: 'mobile-setup-choices' },
              flows.map((one) =>
                h(
                  'button',
                  {
                    type: 'button',
                    class: ['btn small', picked?.name === one.name && 'primary'],
                    'data-hmz': 'fold-flow',
                    'data-flow': one.name,
                    'aria-pressed': String(picked?.name === one.name),
                    onclick: () => {
                      mobileFold.open = false
                      pick(one.name)
                    },
                  },
                  one.name,
                ),
              ),
            )
          : h('span', { class: 'hint' }, flowsRead ? t('No flow installed yet.') : t('Reading flows…')),
      ),
      h(
        'div',
        { class: 'mobile-setup-actions' },
        h(
          'a',
          {
            class: 'btn small quiet',
            href: flowsAt(),
            'data-hmz': 'fold-open-flows',
          },
          icon('flows'),
          t('Open Flows'),
        ),
        copyable()
          ? h(
              'button',
              {
                type: 'button',
                class: 'btn small',
                'data-hmz': 'fold-copy-flow',
                onclick: () => {
                  const named = picked && picked.name
                  mobileFold.open = false
                  copyHere(named)
                },
              },
              icon('copy'),
              t('Copy here'),
            )
          : null,
        picked
          ? h(
              'button',
              {
                type: 'button',
                class: 'btn small',
                'data-hmz': 'fold-open-setup',
                onclick: () => {
                  mobileFold.open = false
                  panel.open()
                },
              },
              icon('panel'),
              t('Flow setup'),
            )
          : null,
      ),
    )
  }

  fill(
    root,
    h(
      'div',
      { class: 'view view-new view-desk view-epic-new', 'data-hmz': 'new-epic' },
      top,
      h('div', { class: 'desk-body' }, h('div', { class: 'desk-column' }, mobileFold, lacking)),
      h('div', { class: 'dock desk-dock' }, h('div', { class: 'new-check' }, checkSaid), box.node),
      panel.node,
    ),
  )
  syncFold()

  /** The menu of `Flow`: the flows on offer by where each comes from, copying one here, and where one is installed. */
  function flowRows(close) {
    const whose = {}
    for (const one of flows) (whose[one.whose] ||= []).push(one)
    const named = picked && picked.name
    const copy = copyable() ? choice({ label: t('Copy here'), about: t('copies the flow into this workspace to edit it'), glyph: 'copy', act: () => copyHere(named), close }) : null
    if (copy) copy.dataset.hmz = 'flow-copy'
    // Opened before the folder's flows are read: said so, and made anew once they are.
    const unread = !flowsRead ? h('p', { class: 'popover-lede', role: 'status', 'data-hmz': 'flows-reading' }, t('Reading flows…')) : null
    return [
      unread,
      Object.entries(whose).map(([from, list]) => [section(from), list.map((one) => choice({ label: one.name, about: one.about, chosen: named === one.name, act: () => pick(one.name), close }))]),
      copy,
      unread || flows.length ? h('hr') : null,
      choice({ label: t('Open Flows'), glyph: 'flows', href: flowsAt(), close }),
    ]
  }

  /** Picks a flow from the menu: the panel opens on it. */
  function pick(name) {
    choose(name, null).then(() => picked && picked.name === name && panel.open())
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
    picked = null
    run = null
    flow.set('')
    box.text.placeholder = t('Describe the task')
    setupButton.hidden = true
    panel.node.hidden = true
    fill(resumed)
    undrawn()
    syncFold()
  }

  /** Reads what a workspace offers -- its flows, and the one it last set up -- and opens one. */
  async function load(wanted) {
    const mine = (loading = scratch ? 'none' : workspace || 'here')
    // Asked for now: what takes the focus while this is read keeps it.
    const focus = focusing()
    fill(box.said)
    reading(true)
    // Another folder's flows are not this one's: read again, as an open menu says.
    flowsRead = false
    flow.again()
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
      const listed = await workspaces().catch(() => null)
      gone = !scratch && missing(workspace, listed)
      if (mine !== loading) return
      if (gone) {
        flows = []
        flowsRead = true
        flow.again()
        reading(false)
        lacking.hidden = true
        unpicked()
        fill(box.said, goneNote(workspace))
        syncFold()
        return
      }
      const [found, installed, saved, settings] = await Promise.all([call('flows.list', { workspace }), readBackends(workspace), call('machines.list'), call('settings.get').catch(() => null)])
      if (mine !== loading) return
      flows = found.flows
      flowsRead = true
      flow.again()
      syncFold()
      backends = installed
      runtimes = saved.machines || saved.runtimes || []
      // Unread, nothing is picked and the epic goes where the defaults say.
      backup = settings ? settings.backup : { targets: [], defaults: [] }
      // None is picked until the user picks one: only the epic picked up, or a flow the address
      // names that is on offer there, is opened on.
      const asked = flows.some((one) => one.name === wanted) ? wanted : ''
      const name = (ran && ran.flow) || asked || ''
      lacking.hidden = flows.length > 0
      if (!name) {
        // Nothing is picked, and nothing drawn of what was; with none on offer the page says
        // so where it is read, and where a flow is installed.
        reading(false)
        unpicked()
        if (!covered()) stays({ workspace: scratch ? '' : workspace, scratch: scratch ? '1' : '', flow: '', resume: '' })
        focus(box.text)
        if (!flows.length) fill(lacking, empty(t('No flow installed yet.'), t(' A new epic runs a flow. Install one from Flows, then start it here.'), h('a', { class: 'btn primary', href: flowsAt(), 'data-hmz': 'no-flow-open' }, t('Open Flows'))))
      } else return choose(name, ran, focus)
    } catch (error) {
      if (mine !== loading) return
      reading(false)
      // Nothing more is coming: the menu says what is on offer rather than go on reading.
      flowsRead = true
      flow.again()
      fill(box.said, problem(error))
    }
  }
  load(query.get('flow') || '')

  /** Picks a flow, reading it and drawing what it is set up with in the panel. */
  async function choose(name, ran, focus = focusing()) {
    choosing = name
    // A refusal said of the flow before, or of none, is no longer so.
    fill(box.said)
    const at = workspace
    run = ran
    // The address of a dialog opened over it is the dialog's own.
    if (!covered()) stays({ workspace: scratch ? '' : workspace, scratch: scratch ? '1' : '', flow: name, resume: ran ? ran.name : '' })
    flow.set(name)
    setupButton.hidden = false
    // The panel is as this browser last left it, open the first time.
    if (panel.node.hidden && !setup) panel.keptAs('hmz-flow-panel', true)
    reading(true)
    let read
    try {
      read = await call('flows.get', { name, workspace })
    } catch (error) {
      if (choosing !== name) return
      reading(false)
      fill(box.said, problem(error))
      return
    }
    // Another flow, or another workspace's, was chosen while this one was read.
    if (choosing !== name || at !== workspace) return
    picked = read
    reading(false)
    syncFold()
    setupButton.setAttribute('aria-pressed', String(!panel.node.hidden))
    fill(resumed, ran ? h('p', { class: 'note' }, t('Picks up {name}, carrying on from where it stopped.', { name: ran.name })) : null)
    // What the page asked in the middle, asked in the box.
    box.text.placeholder = ran ? t('Describe the task') : t('What should {name} do?', { name })
    undrawn()
    setup = flowSetup(picked, {
      ran,
      kept: carried && carried.name === picked.name ? carried.kept : picked.remembered,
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
    if (ran && !box.text.value) {
      box.text.value = ran.task
      box.text.dispatchEvent(new Event('input'))
    }
    // Typed into next -- but not from under a dialog opened over it, out of what is typed there,
    // nor out of Ai-chan's drawer beside it, nor out of what took the focus while this was read.
    focus(box.text)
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
    checks.changed({ workspace, flow: picked.name, ...said, resume: run ? run.at : false })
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
      await call('flows.setup', { workspace, flow: picked.name, ...read })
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

  /**
   * Copies the picked flow into the folder, selects the copy and shows its path and name.
   */
  async function copyHere(name) {
    // What the menu was opened on, still picked and still to be copied.
    if (!copyable() || picked.name !== name) return
    const at = workspace
    // The copy is set up as the form is, where it is whole, else as the flow last was.
    let kept = null
    try {
      kept = setup && setup.read()
    } catch {
      kept = null
    }
    kept ||= { ...picked.remembered }
    fill(box.said)
    let answer
    try {
      answer = await call('flows.fork', given({ flow: name, workspace: at }))
    } catch (error) {
      if (at === workspace && choosing === name) fill(box.said, problem(error))
      return
    }
    // Another folder or flow was picked meanwhile: that one stays.
    if (at !== workspace || choosing !== name) return
    const copy = answer.name
    carried = { name: copy, kept }
    await load(copy)
    carried = null
    if (at !== workspace || !picked || picked.name !== copy) return
    fill(box.said, h('p', { class: 'note', role: 'status', 'data-hmz': 'flow-copied' }, t('Copied to {path}; edit it there, and {name} now names the copy.', { path: answer.at, name: copy })))
  }

  async function start(task) {
    if (gone) throw new Error(goneSaid(workspace))
    if (flowsRead && !flows.length) throw new Error(t('Install a flow first, from Flows.'))
    if (!picked || !setup) {
      // Flow: None starts nothing: focus the visible phone summary fold or the desktop picker.
      if (narrow.matches && matchMedia('(pointer: coarse)').matches) {
        mobileFold.open = true
        mobileFold.querySelector('[data-hmz=mobile-setup-toggle]')?.focus()
      } else {
        flow.button.focus()
      }
      throw new Error(t('Pick a flow to run first: open Flow under the box and choose one.'))
    }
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
    const started = await ask(workspace, 'start', { flow: picked.name, task, ...read, resume: run ? run.at : false, ...(scratch ? { scratch } : {}) }).catch((error) => {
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
