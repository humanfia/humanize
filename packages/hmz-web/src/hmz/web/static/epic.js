// What one epic is, whichever way it is read: the flows it ran, its agents and the people it
// had, each agent with the sessions it opened and each session with its turns over time, and
// who handed to whom -- off the records of the run going, as the terminal interface's monitor
// works them out, or off the epic written down and, once read, the logs it kept.
//
// A chat is no epic: it is listed and read by `chat.*`, by its id. Its row and its record are read
// here into the shape an epic's have
// (chats.js), marked a chat by their `kind`, so that every list and the view of a conversation
// draw the two alike where they are alike.
//
// An agent goes by its own name, never by the role it fills: the role is only a parameter it
// was given, said beside the name. A session is named as the run going names it,
// `<agent>/<n>`, the n-th its agent opened; a run written down names its sessions the same
// way, in the order they were opened, so an address to a session stays one as its run ends.

import { call, daemon, poll } from './api.js'
import { chatDetail } from './chats.js'
import { agentLabel } from './chips/agent.js'
import { flowName, lane, lasting } from './dom.js'
import { t } from './i18n.js'
import { current, follow, placed } from './held.js'
import { harnessName, modelName } from './names.js'
import { keep, kept } from './shell.js'

/**
 * Follows one epic or chat, or -- named "" -- the one going on a host: what it wrote down, read again
 * every so often, and the records of the host going with it while one is -- and after, for as
 * long as they are still of it. An epic written down long ago reaches no runs at all.
 *
 * @param {string} name The epic, or the chat's id, or "" for the one going.
 * @param {string|{workspace: string, slot: string}} where The host to look for the one going on,
 *   for an epic not named: a workspace's own, or a chat's.
 * @param {(seen: {detail: object|null, kept: boolean, error: Error|null, held: object|null, going: object|null, none: boolean, workspace: string}) => void} told
 * @param {{chat?: boolean, had?: object|null}} [of] Whether what is named is a chat; and `had`,
 *   what the page kept of it when it last saw it (logs.js), which stands, marked `kept`, until
 *   the daemon answers: drawn at once, and never the word of the daemon -- no host is followed
 *   on it, and one the daemon says is not there is not there.
 * @returns {() => void} What stops following.
 */
export function watch(name, where, told, { chat: aChat = false, had = null } = {}) {
  const seen = { detail: had, kept: Boolean(had), error: null, held: null, going: null, none: false, workspace: placed(where).workspace }
  let unfollow = null
  let followed = ''
  /** Follows a host's runs in place of whichever were followed: whether it was another. */
  const follows = (host) => {
    const key = `${host.workspace}\n${host.slot || ''}`
    if (key === followed) return false
    if (unfollow) unfollow()
    // Marked first: following tells what it holds at once, which comes back through here.
    followed = key
    unfollow = follow(host, (state) => {
      // As it stands now: it goes on changing as the host tells more, before this is told again.
      seen.held = { ...state }
      tell()
    })
    return true
  }
  let named = ''
  const tell = () => {
    if (seen.detail) seen.workspace = seen.detail.workspace
    // The host going with the epic is followed once it is, and the host asked of until then --
    // a chat carried on, on a host of its own -- or for an epic not named.
    const asked = placed(where)
    // Only a host the daemon says holds it: one kept of it may have gone since, and attaching is no way to ask.
    const host = name && seen.detail && seen.detail.held && !seen.kept ? { workspace: seen.detail.workspace, slot: seen.detail.slot } : !name || asked.slot ? asked : null
    if (host && follows(host)) return
    const run = seen.held ? going(seen.held) : null
    const standing = seen.held && seen.held.standing.run
    // Named by the host once it writes one: the epic going there, or the chat (`chat`, its
    // `epic` then "") -- on a chat's host, which holds that chat alone, over before the page
    // came as it may be.
    const wrote = standing ? standing.chat || standing.epic || '' : ''
    const chat = Boolean(run && wrote && asked.slot.startsWith('chat:'))
    // Read once for each life of the host's: a chat carried on goes on in the same record, which
    // has by then written down what it opened before.
    const life = !name && run && (run.live || chat) && wrote ? `${wrote}\n${seen.held.epoch}` : ''
    if (life && life !== named) {
      named = life
      whole(wrote, Boolean(standing.chat)).then((found) => {
        if (named !== life) return
        seen.detail = found
        tell()
      }, () => {})
    }
    seen.none = !name && Boolean(seen.held && (seen.held.connected || seen.held.gone)) && !(run && (run.live || chat))
    // The records of the epic going are this one's while it goes, and still once it has ended,
    // for as long as the records held are of it rather than of one started since.
    const ours = Boolean(seen.detail && run && (wrote === seen.detail.name || seen.detail.held || same(seen.detail, run.started)))
    seen.going = !name || ours ? run : null
    told(seen)
  }
  const stop = name
    ? poll(aChat ? 'chat.get' : 'runs.get', aChat ? { chat: name } : { name }, 4000, (data, error) => {
        seen.error = error
        // Gone: nothing read of it before, or kept of it, stands in its place.
        if (error && error.status === 404) Object.assign(seen, { detail: null, kept: false })
        else if (data) Object.assign(seen, { detail: aChat ? chatDetail(data) : data, kept: false })
        tell()
      })
    : () => {}
  tell()
  return () => {
    stop()
    if (unfollow) unfollow()
  }
}

/** An epic, or a chat, whole, as the view reads either. */
function whole(name, chat) {
  return chat ? call('chat.get', { chat: name }).then(chatDetail) : call('runs.get', { name })
}

/** Whether the start the records say is the start an epic wrote down, as the server matches them. */
function same(detail, started) {
  return started.flow === detail.flow && started.task === detail.task && Math.abs((started.at || 0) - Date.parse(detail.began) / 1000) <= SAME
}

/** How far apart, in seconds, the host's start and the epic's own may be and be one start. */
const SAME = 120

/**
 * Whether what is read is a chat, read as a conversation rather than as a flow: by its kind -- a
 * row's as chats.js says it, a `started` record's `kind`, a host's `epic_kind` --
 * and, where none is given, as a host's run of before chats had a kind of their own, by its flow
 * named `chat`.
 *
 * @param {{kind?: string, epic_kind?: string, flow?: string}} epic
 */
export function chatting(epic) {
  if (!epic) return false
  const kind = epic.kind || epic.epic_kind
  return kind ? kind === 'chat' : flowName(epic.flow) === 'chat'
}

/**
 * How an epic is marked: as it stands, save that one going or stopping, asked something no person has
 * looked at yet, is asking, and once every question has been looked at, waiting. A chat is
 * marked as a chat app marks one: running while its agent answers, asking while its reply waits
 * unseen, whether or not a host still holds it, failed where it failed, and stopped otherwise:
 * never by whether a host holds it.
 *
 * @param {string} how How the epic stands.
 * @param {{chat?: boolean, turn?: string, asked?: string[], epic?: string}} of Whether it is a chat, its turn, and the `<run>:<question>` keys it waits on a person for.
 */
export function markOf(how, { chat = false, turn = '', asked = [], epic = '' } = {}) {
  if (chat) {
    // Only a turn its host says is open answers what it owed: one folding away is still said going.
    if (turn === 'running') {
      owe(epic, [])
      return 'running'
    }
    if (asked.length) owe(epic, asked)
    const waits = waitsOn(epic, asked)
    if (waits.some((key) => !looked().has(lookedKey(epic, key)))) return 'asking'
    return ['failed', 'refused', 'crashed'].includes(how) ? how : 'stopped'
  }
  // A question comes before the stopping of the epic that asks it.
  if ((how !== 'running' && how !== 'stopping') || !asked.length) return how
  return asked.some((key) => !looked().has(lookedKey(epic, key))) ? 'asking' : 'waiting'
}

/** What each chat last waited on a person for, kept in this browser so folding away hides none of it. */
const OWED = 'hmz-owed'
let owes = null

const owedKey = (epic) => `${daemon()} ${epic}`

/** What a chat waits on a person for: what its host lists or, where it lists nothing, what this browser kept it owing. */
export function waitsOn(epic, asked = []) {
  return asked.length ? asked : owed()[owedKey(epic)] || []
}

function owed() {
  if (!owes) {
    try {
      owes = JSON.parse(kept(OWED, '{}')) || {}
    } catch {
      owes = {}
    }
  }
  return owes
}

/** Keeps what a chat waits on, or forgets it once a turn opens; what folds away keeps the last. */
function owe(epic, asked) {
  const all = owed()
  const key = owedKey(epic)
  if (!asked.length && !(key in all)) return
  if (asked.length && String(all[key]) === String(asked)) return
  delete all[key]
  if (asked.length) all[key] = asked
  owes = Object.fromEntries(Object.entries(all).slice(-LOOKS))
  keep(OWED, JSON.stringify(owes))
}

/** The questions a person has looked at, kept in this browser, and how many it keeps. */
const LOOKED = 'hmz-seen'
const LOOKS = 500
let looks = null

/** A question by the daemon and the epic it is asked in, as two hosts number theirs alike. */
const lookedKey = (epic, key) => `${daemon()} ${epic} ${key}`

function looked() {
  if (!looks) {
    try {
      looks = new Set(JSON.parse(kept(LOOKED, '[]')))
    } catch {
      looks = new Set()
    }
  }
  return looks
}

/** Marks the questions of an epic a person has looked at, and says so for the marks drawn of them. */
export function lookedAt(epic, asked) {
  const all = looked()
  // A chat folded away waits on nothing any more, save what it last waited on.
  const keys = [...new Set([...asked, ...(owed()[owedKey(epic)] || [])])].map((key) => lookedKey(epic, key))
  if (keys.every((key) => all.has(key))) return
  // Those still waiting are kept newest, so that no number looked at since forgets them.
  for (const key of keys) {
    all.delete(key)
    all.add(key)
  }
  looks = new Set([...all].slice(-LOOKS))
  keep(LOOKED, JSON.stringify([...looks]))
  window.dispatchEvent(new CustomEvent('hmz:seen'))
}

// What another tab looked at, or saw a chat wait on, is so here too.
window.addEventListener('storage', (event) => {
  if (event.key !== LOOKED && event.key !== OWED) return
  looks = null
  owes = null
  window.dispatchEvent(new CustomEvent('hmz:seen'))
})

/** The run in front of the held records, where they hold one, and how it stands. */
export function going(held) {
  const { number, run, records } = current(held)
  const started = records.find((one) => one.type === 'started') || (run && run.state !== 'idle' ? run : null)
  if (!started) return null
  const ended = records.findLast((one) => one.type === 'ended') || null
  const state = run && run.run === number ? run.state : 'idle'
  const offset = started.at && started.began !== undefined ? started.at - started.began : null
  return { number, started, ended, state, live: !ended && state !== 'idle', records, offset }
}

/**
 * Whether the host followed is done with what it was followed for, going or not: its run ended,
 * or the host went. A chat carried on that fails before it is ever seen going is so.
 *
 * @param {{held: object|null, going: object|null}} seen What `watch` tells.
 */
export function over(seen) {
  return Boolean((seen.going && seen.going.ended) || (seen.held && seen.held.gone))
}

/** Cached result of `turnsOf` when `records` has not grown (e.g. `figures`-only ticks). */
let turnsCache = null

/** The turns of each session of a run going, read off the records the runs told. */
export function turnsOf(records, offset) {
  if (turnsCache && turnsCache.records === records && turnsCache.len === records.length && turnsCache.offset === offset && turnsCache.last === records[records.length - 1]) {
    return turnsCache.result
  }
  const held = new Map()
  for (const record of records) {
    if (record.type === 'opened' && !record.person) held.set(record.key, { key: record.key, agent: record.agent || record.key.split('/')[0], role: record.role, cli: record.cli, model: record.model, turns: [] })
    if (record.type !== 'event' || !record.session) continue
    if (!held.has(record.session)) held.set(record.session, { key: record.session, agent: record.session.split('/')[0], role: '', cli: record.cli, model: record.model, turns: [] })
    const one = held.get(record.session)
    if (record.kind === 'begins') one.turns.push({ start: record.at, end: null })
    else if (record.kind === 'ends') {
      const open = one.turns.findLast((turn) => turn.end === null)
      if (open) open.end = record.at
    }
  }
  // A run that ended closes what its records left open, at the moment it ended.
  const ended = records.findLast((record) => record.type === 'ended')
  if (ended && offset !== null) {
    for (const one of held.values()) for (const turn of one.turns) if (turn.end === null) turn.end = ended.mono + offset
  }
  const result = [...held.values()]
  turnsCache = { records, len: records.length, offset, last: records[records.length - 1], result }
  return result
}

/** The last line read of each session of an epic, by epic and then session, in this tab. */
const reads = new Map()

/** Marks a session of an epic read as far as its records go now. */
export function read(epic, key, records) {
  const last = records.reduce((most, one) => (one.type === 'event' && one.session === key ? Math.max(most, one.seq) : most), 0)
  if (!reads.has(epic)) reads.set(epic, new Map())
  reads.get(epic).set(key, last)
}

/** Whether a session of an epic said anything since it was last read here. */
function unread(epic, key, records) {
  const was = (reads.get(epic) && reads.get(epic).get(key)) || 0
  return records.some((one) => one.type === 'event' && one.session === key && one.kind === 'text' && one.seq > was)
}

/** The sessions of a run written down, each named as the run going named it. */
export function sessionsOf(detail) {
  const counted = {}
  return detail.sessions.map((one) => {
    counted[one.agent] = (counted[one.agent] || 0) + 1
    return { ...one, key: `${one.agent}/${counted[one.agent]}`, traced: `${one.backend}:${one.ident}` }
  })
}

/** What each agent of the run going is, and the rest of what its graph is drawn from. */
export function live(held, run, detail) {
  const epic = detail ? detail.name : ''
  const { started, records, offset } = run
  const figures = held.figures
  const sessions = turnsOf(records, offset)
  const people = started.outworlders || []
  // Each agent by its name, with the role it fills: one a host named none for by that role,
  // and a person by the role it answers.
  const names = started.names || {}
  const roleOf = new Map((started.roles || Object.keys(started.agents || {})).map((role) => [names[role] || role, role]))
  for (const one of sessions) if (one.agent && !roleOf.has(one.agent)) roleOf.set(one.agent, one.role || '')
  for (const one of people) if (!roleOf.has(one)) roleOf.set(one, one)
  const working = new Set(((figures && figures.sessions) || []).filter((one) => one.working).map((one) => one.name))
  const peopleSet = new Set(people)
  const figuresByAgent = new Map(((figures && figures.agents) || []).map((one) => [one.name, one]))
  const sessionsByAgent = new Map()
  for (const one of sessions) {
    let list = sessionsByAgent.get(one.agent)
    if (!list) sessionsByAgent.set(one.agent, (list = []))
    list.push(one)
  }
  const latestTextSeq = new Map()
  for (const one of records) {
    if (one.type === 'event' && one.session && one.kind === 'text') {
      const prev = latestTextSeq.get(one.session) || 0
      if (one.seq > prev) latestTextSeq.set(one.session, one.seq)
    }
  }
  const readBySession = reads.get(epic)
  const isUnread = (key) => (latestTextSeq.get(key) || 0) > ((readBySession && readBySession.get(key)) || 0)
  const now = Date.now() / 1000
  let earliest = now
  let latestEnd = 0
  for (const one of sessions) {
    for (const turn of one.turns) {
      if (turn.start < earliest) earliest = turn.start
      if ((turn.end || 0) > latestEnd) latestEnd = turn.end || 0
    }
  }
  const from = started.at || earliest
  const last = records.findLast((one) => one.at)
  const to = run.live ? now : Math.max(from + 1, last ? last.at : now, latestEnd)
  const specs = Object.fromEntries(((detail && detail.agents) || []).map((one) => [one.name, one.runs]))
  const agents = [...roleOf].map(([name, role], index) => {
    const figure = figuresByAgent.get(name)
    const person = peopleSet.has(name)
    const given = started.agents && typeof started.agents[role] === 'string' ? started.agents[role] : ''
    const mine = sessionsByAgent.get(name) || []
    return {
      name,
      role,
      person,
      color: lane(person ? -1 : index),
      spec: person ? '' : specs[name] || given,
      said: person ? t('a person') : runsSaid(specs[name] || given),
      working: Boolean(figure && figure.working),
      status: figure ? (figure.working ? t('working {time}', { time: figure.lasting }) : t('idle {time}', { time: figure.lasting })) : person ? '' : t('not started'),
      turns: figure ? figure.turns : mine.reduce((sum, one) => sum + one.turns.length, 0),
      tokens: figure ? figure.tokens : '',
      under: figure ? figure.under : [],
      sessions: mine.map((one) => ({ key: one.key, about: [harnessName(one.cli), modelName(one.model)].filter(Boolean).join(' · '), working: working.has(one.key) || one.turns.some((turn) => turn.end === null), turns: one.turns, unread: isUnread(one.key) })),
    }
  })
  return {
    flow: started.flow,
    frames: [{ flow: started.flow, names: [...roleOf.keys()] }],
    agents,
    handovers: ((figures && figures.handovers) || []).filter((one) => one.from !== one.to),
    latest: figures && figures.latest,
    from,
    to,
    live: run.live,
  }
}

/** What an agent runs as the page names it: a nous that is no harness's model, as written. */
const runsSaid = (spec) => agentLabel(spec) || spec

/** What each agent of a run written down was, from its epic and -- once read -- its logs. */
export function written(detail, traced) {
  const sessions = sessionsOf(detail)
  const names = [...new Set([...detail.agents.map((one) => one.name), ...sessions.map((one) => one.agent)])]
  const turns = new Map((traced || []).map((one) => [one.key, one.actions.filter((action) => action.category === 'turn').map((action) => ({ start: action.start, end: action.start + action.seconds }))]))
  const given = Object.fromEntries(detail.agents.map((one) => [one.name, one]))
  // The flows it ran, the one it was started with first: an agent is drawn in the flow its
  // first session was opened in.
  const sessionsByAgent = new Map()
  for (const one of sessions) {
    let list = sessionsByAgent.get(one.agent)
    if (!list) sessionsByAgent.set(one.agent, (list = []))
    list.push(one)
  }
  const frames = [{ flow: detail.flow, names: [] }]
  const frameByFlow = new Map([[detail.flow, frames[0]]])
  for (const name of names) {
    const first = (sessionsByAgent.get(name) || [])[0]
    const flow = first && first.flow ? first.flow : detail.flow
    let frame = frameByFlow.get(flow)
    if (!frame) {
      frame = { flow, names: [] }
      frames.push(frame)
      frameByFlow.set(flow, frame)
    }
    frame.names.push(name)
  }
  const agents = names.map((name, index) => {
    const mine = sessionsByAgent.get(name) || []
    const count = mine.reduce((sum, one) => sum + (turns.get(one.traced) || []).length, 0)
    return {
      name,
      role: given[name] ? given[name].role : '',
      person: false,
      color: lane(index),
      spec: given[name] ? given[name].runs : '',
      said: runsSaid(given[name] ? given[name].runs : ''),
      working: false,
      status: traced ? t('{n} turns', { n: count }) : t('{n} sessions', { n: mine.length }),
      // Its status says them already.
      turns: null,
      tokens: '',
      under: [],
      sessions: mine.map((one) => ({ key: one.key, about: [harnessName(one.backend), one.provider].filter(Boolean).join('@'), working: false, turns: turns.get(one.traced) || [] })),
    }
  })
  const all = [...turns.values()].flat()
  const began = Date.parse(detail.began) / 1000
  const from = all.length ? Math.min(...all.map((turn) => turn.start)) : began
  const to = all.length ? Math.max(...all.map((turn) => turn.end)) : detail.ended ? Date.parse(detail.ended) / 1000 : began + 1
  return { flow: detail.flow, frames: frames.filter((one) => one.names.length || one.flow === detail.flow), agents, handovers: traced ? handed(sessions, traced) : [], latest: null, from, to, live: false }
}

/** Who handed to whom in a run written down: each turn, in the order taken, after another agent's. */
function handed(sessions, traced) {
  const agentOf = Object.fromEntries(sessions.map((one) => [one.traced, one.agent]))
  const taken = traced
    .flatMap((one) => one.actions.filter((action) => action.category === 'turn').map((action) => ({ start: action.start, agent: agentOf[one.key] || one.agent || one.key })))
    .sort((a, b) => a.start - b.start)
  const counts = new Map()
  for (let index = 1; index < taken.length; index++) {
    const [from, to] = [taken[index - 1].agent, taken[index].agent]
    if (from === to) continue
    counts.set(`${from}\n${to}`, (counts.get(`${from}\n${to}`) || 0) + 1)
  }
  return [...counts].map(([pair, count]) => {
    const [from, to] = pair.split('\n')
    return { from, to, count }
  })
}

/** How long a run took, or has been going. */
export function took(detail, run) {
  if (run && run.started.at) {
    const end = run.ended ? run.ended.at ?? (run.offset !== null ? run.ended.mono + run.offset : null) : Date.now() / 1000
    if (end) return lasting(end - run.started.at)
  }
  if (detail && detail.ended) return lasting((Date.parse(detail.ended) - Date.parse(detail.began)) / 1000)
  return ''
}
