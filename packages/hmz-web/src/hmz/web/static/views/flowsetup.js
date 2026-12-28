// What a flow picked on New epic is set up with, as its panel `Flow setup` holds it: an
// environment for each environment role, an agent for each role -- a row a role, its nous
// picked from a chip -- its params, its budget, where it is backed up and whether its flow and its
// environment are profiled, set up as the workspace last started that flow, or as the epic picked
// up was, the way `/flow` in the terminal interface sets one up. All of it is in sight at once:
// nothing in the panel shows or hides a part of it.

import { h, permitted, secondsOf } from '../dom.js'
import { t } from '../i18n.js'
import { harnessName, naming } from '../names.js'
import { paramsForm } from '../asking/form.js'
import { modelChip } from '../chips/model.js'
import { envPicker } from '../pickers.js'

/**
 * The set-up of one flow, as the panel draws it.
 *
 * @param {object} flow The flow, as `flows.get` answers it.
 * @param {object} how
 * @param {object|null} how.ran The epic picked up, as `runs.get` answers it, if any.
 * @param {object|null} how.kept What it is set up with where no epic is picked up: what the
 *   workspace remembers, or what a copy carries.
 * @param {object} how.backends The CLIs and environments there are, as `readBackends` reads them.
 * @param {object[]} how.runtimes The runtimes saved.
 * @param {{targets: object[], defaults: string[]}} how.backup The backup targets there are, and
 *   those a new epic goes to.
 * @param {string} how.folder The folder picked, '' for none: where an environment role left blank works.
 * @param {() => void} how.changed Told as a nous is picked: the set-up has changed.
 * @returns {{envs: Node[], parts: Node[], read: () => object, gather: () => object, saved: (said: object) => void, leave: () => void}}
 *   `envs`, a row an environment role; `parts`, the rest; `read`, what a start sends, refused
 *   where a required role has no agent or no limit bounds the budget, with `mend` putting the
 *   focus where it is set; `gather`, the same whether or not it would start.
 */
export function flowSetup(flow, { ran, kept: remembered, backends, runtimes, backup, folder, changed }) {
  const kept = ran
    ? {
        agents: Object.fromEntries(ran.agents.map((one) => [one.role, one.runs])),
        envs: Object.fromEntries(ran.envs.map((one) => one.split('=')).map(([role, ...spec]) => [role, spec.join('=')])),
        params: ran.params,
        budget: ran.budget || {},
        profile_flow: ran.profile_flow,
        profile_environment: ran.profile_environment,
      }
    : { ...(remembered || {}) }
  const agents = flow.agents.filter((one) => !one.auto)
  // One that is where the flow runs is asked of nobody, but for one that was put elsewhere.
  const envs = flow.envs.filter((one) => !one.auto || (kept.envs || {})[one.name])
  const pickers = {}
  const places = {}
  // A role a row: its name, and the nous that fills it on a chip whose menu opens under it.
  const roles = agents.map((role) => {
    pickers[role.name] = modelChip({ name: role.name, clis: role.clis }, (kept.agents || {})[role.name] || '', () => changed(), { up: false, align: 'start' })
    // Its name whole, and what the role is held to -- its harness, what it may touch, its skills -- where its name is pointed at.
    const about = () => [role.name, role.harness ? harnessName(role.harness) : '', permitted(role.permission), role.skills.length ? t('skills: {names}', { names: role.skills.join(', ') }) : ''].filter(Boolean).join(' · ')
    return h(
      'div',
      { class: 'setup-row', 'data-hmz': 'role-row', 'data-role': role.name },
      naming(h('span', { class: 'setup-name' }, h('span', { class: 'setup-role' }, role.name), role.required ? null : h('span', { class: 'dim' }, t('Optional'))), (el) => el.setAttribute('data-tip', about())),
      pickers[role.name].node,
    )
  })
  // An environment role a row: left blank, it works in the folder.
  const rooms = envs.map((role) => {
    places[role.name] = envPicker(role, (kept.envs || {})[role.name] || '', backends, runtimes, { folder })
    const wants = [role.driver && role.driver, role.cpu && `${role.cpu} CPU`, role.memory && `${Math.ceil(role.memory / 2 ** 30)} GiB`, role.gpu && `${role.gpu} GPU`, role.image && role.image].filter(Boolean)
    return h('div', { class: 'setup-row', 'data-hmz': 'env', 'data-role': role.name }, h('span', { class: 'setup-name' }, h('span', { class: 'setup-role' }, role.name), wants.length ? h('span', { class: 'dim' }, wants.join(' · ')) : null), places[role.name].node)
  })
  // The same form a person answers a question with: a field for each param, by its type.
  const params = paramsForm(flow.params, kept.params || {})
  const budget = budgetFields(kept.budget || {})
  const profileFlow = h('input', { type: 'checkbox', checked: Boolean(kept.profile_flow), 'data-hmz': 'profile-flow' })
  const profileEnvironment = h('input', { type: 'checkbox', checked: Boolean(kept.profile_environment), 'data-hmz': 'profile-environment' })
  // Where the epic is backed up: as the one picked up was, else as saved, else the defaults.
  const goesTo = ran ? ran.backup : (kept.backup ?? backup.defaults)
  const targets = backup.targets.map((one) => h('label', { class: 'check', title: one.url }, h('input', { type: 'checkbox', value: one.name, checked: goesTo.includes(one.name) }), one.name))
  /** What the flow is set up with, as a start sends it, whether or not it would start. */
  function gather() {
    const agentsSaid = {}
    for (const [role, one] of Object.entries(pickers)) if (one.value()) agentsSaid[role] = one.value()
    const envsSaid = {}
    for (const [role, one] of Object.entries(places)) if (one.value()) envsSaid[role] = one.value()
    const backupSaid = targets.map((one) => one.firstChild).filter((one) => one.checked).map((one) => one.value)
    // The defaults left as they are go on following the defaults, rather than being kept.
    const followed = kept.backup == null && backupSaid.length === backup.defaults.length && backupSaid.every((one) => backup.defaults.includes(one))
    return { agents: agentsSaid, envs: envsSaid, params: params.read(), budget: budget.read(), profile_flow: profileFlow.checked, profile_environment: profileEnvironment.checked, backup: targets.length && !followed ? backupSaid : undefined }
  }
  /** What the flow is set up with, as a start sends it. */
  function read() {
    // Not started with a role nobody fills, or with nothing bounding what it spends: said, and
    // what is missing is where the keys are.
    const unfilled = agents.find((role) => role.required && !pickers[role.name].value())
    if (unfilled) throw Object.assign(new Error(t('Pick an agent for {role}.', { role: unfilled.name })), { mend: () => pickers[unfilled.name].open() })
    if (!budget.read()) throw Object.assign(new Error(t('Set at least one limit of the budget.')), { mend: () => budget.fields.querySelector('input').focus() })
    return gather()
  }
  const parts = [
    roles.length ? h('section', { class: 'option-group', 'data-hmz': 'setup-agents' }, h('h3', {}, t('Agents')), h('div', { class: 'setup-rows' }, roles)) : null,
    params.fields.length ? h('section', { class: 'option-group' }, h('h3', {}, t('Parameters')), h('div', { class: 'grid' }, params.fields)) : null,
    h('section', { class: 'option-group' }, h('h3', {}, t('Budget')), budget.fields, h('span', { class: 'hint' }, t('At least one limit.'))),
    targets.length ? h('section', { class: 'option-group', 'data-hmz': 'backup' }, h('h3', {}, t('Backup')), h('div', { class: 'row' }, targets)) : null,
    h('div', { class: 'row' }, h('label', { class: 'check' }, profileFlow, t('Profile flow')), h('label', { class: 'check' }, profileEnvironment, t('Profile environment'))),
  ]
  return {
    envs: rooms,
    parts,
    read,
    gather,
    // Saved, what was saved is what the form was set up with: backup targets saved go on being kept.
    saved(said) {
      if (said.backup !== undefined) kept.backup = said.backup
    },
    leave() {
      for (const one of Object.values(pickers)) one.leave()
    },
  }
}

/**
 * The fields of a budget: what it may cost, how long it may take, and how much it may write,
 * and for each whether the turn under way when it is reached may finish.
 */
function budgetFields(kept) {
  const cost = h('input', { type: 'number', min: '0', step: '0.01', value: kept.cost === 'Infinity' ? '' : kept.cost ?? '', placeholder: t('dollars'), 'aria-label': t('Most it may cost, in dollars') })
  const minutes = h('input', { type: 'number', min: '0', step: '1', value: minutesOf(kept.duration), placeholder: t('minutes'), 'aria-label': t('Longest it may take, in minutes') })
  const tokens = h('input', { type: 'number', min: '0', step: '1000', value: kept.output_tokens ?? '', placeholder: t('output tokens'), 'aria-label': t('Most output tokens it may write') })
  // Graceful is one flag for every limit, or one apiece; a box apiece either way.
  const graces = Object.fromEntries(
    ['cost', 'duration', 'output_tokens'].map((limit) => [
      limit,
      h('input', { type: 'checkbox', checked: (kept.graceful && typeof kept.graceful === 'object' ? kept.graceful[limit] : kept.graceful) !== false }),
    ]),
  )
  return {
    fields: h(
      'div',
      { class: 'row' },
      h('label', { class: 'field' }, h('span', { class: 'label' }, t('Cost, $')), cost),
      h('label', { class: 'field' }, h('span', { class: 'label' }, t('Time, min')), minutes),
      h('label', { class: 'field' }, h('span', { class: 'label' }, t('Output tokens')), tokens),
      h('label', { class: 'check' }, graces.cost, t('Cost graceful')),
      h('label', { class: 'check' }, graces.duration, t('Time graceful')),
      h('label', { class: 'check' }, graces.output_tokens, t('Tokens graceful')),
    ),
    read() {
      const said = {}
      if (cost.value !== '') said.cost = Number(cost.value)
      if (minutes.value !== '') said.duration = Number(minutes.value) * 60
      if (tokens.value !== '') said.output_tokens = Number(tokens.value)
      if (!Object.keys(said).length) return null
      const flags = Object.fromEntries(Object.entries(graces).map(([limit, box]) => [limit, box.checked]))
      const every = Object.values(flags)
      said.graceful = every.every((one) => one === every[0]) ? every[0] : flags
      return said
    },
  }
}

/** A duration a budget kept, as seconds or as ISO 8601, in whole minutes. */
function minutesOf(duration) {
  const seconds = secondsOf(duration)
  return seconds === null ? '' : String(Math.round(seconds / 60))
}
