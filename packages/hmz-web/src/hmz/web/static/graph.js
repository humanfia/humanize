// An epic drawn as a graph: a frame for each flow it ran, a node for each agent -- and each
// person -- in the flow it worked in, the sessions an agent opened listed on its node, each as
// a lane of the turns it took over the run, and an arrow for each way the run handed from one
// agent to another, as many times as it did. While the run goes, the node working is lit, the
// last handover is the red one, and a line on every lane says where now is.

import { hash } from './api.js'
import { flowName, h, iconButton, lasting, svg, when } from './dom.js'
import { t } from './i18n.js'
import { pressing } from './press.js'
import { copy, menuOn } from './ui.js'

/** The measures the graph is laid out in, in pixels. */
const WIDE = 248
const HEAD = 70
const ROW = 32
const FOOT = 10
const APART = 150
const DOWN = 96
const INSET = 28
const LABEL = 34
const ACROSS = 4
/** The least a graph is shrunk to fit its height as it opens: past it, it is dragged through. */
const SMALLEST = 0.55
/** A view too short to stand two nodes one over another is a strip: what is in it is seen whole, or not read. */
const STRIP = 2 * (HEAD + ROW + FOOT) + DOWN
/** How far it zooms out and in. */
const LEAST = 0.2
const MOST = 3
/** How far a press moves before it drags the paper rather than clicks what is on it. */
const SLOP = 4
const BOW = 42

/**
 * How many agents stand side by side: as many as the view is wide enough for, at most four, and
 * two however narrow it is where it is shorter than it is wide, which has the room beside a node
 * that it has not under it.
 *
 * @param {{width: number, height: number}} view The canvas.
 * @returns {number}
 */
export function abreast(view) {
  const fits = Math.min(ACROSS, Math.floor((view.width + APART) / ((WIDE + APART) * 0.75)) || ACROSS)
  return Math.max(view.height < view.width ? 2 : 1, fits)
}

/**
 * How near a graph is drawn as it opens: as wide as the view and, where the view is tall enough,
 * with the room round its frames, never so small it cannot be read -- one taller than that is
 * dragged through. A strip is no view to drag through: however short it is, every frame is whole
 * in it and clear of the controls in its corners -- between their columns or between their rows,
 * whichever leaves the frames larger.
 *
 * @param {{width: number, height: number}} view The canvas.
 * @param {{width: number, height: number}} stage The frames with the room round them.
 * @param {{width: number, height: number}} frames The frames alone, in the stage's middle.
 * @param {{width: number, height: number}} corner What a control in a corner takes of the view, its margins counted.
 * @returns {number} The scale.
 */
export function fit(view, stage, frames, corner) {
  const roomy = Math.min(1, (view.width - 32) / stage.width, Math.max(SMALLEST, (view.height - 32) / stage.height))
  if (view.height >= STRIP) return Math.max(LEAST, roomy)
  const clear = Math.max((view.width - 2 * corner.width) / frames.width, (view.height - 2 * corner.height) / frames.height)
  return Math.max(LEAST, Math.min(roomy, (view.height - 32) / frames.height, clear))
}

/**
 * @param {{open: (name: string) => void}} handlers What picking an agent does.
 * @returns {{node: HTMLElement, draw: (model: object, focus: string, epic: string) => void}}
 */
export function graph({ open }) {
  const grid = h('div', { class: 'canvas-grid', 'aria-hidden': 'true' })
  const stage = h('div', { class: 'stage' })
  const canvas = h('div', { class: 'canvas', 'data-hmz': 'graph', role: 'group', 'aria-label': t('The agents of the epic and who handed to whom') }, grid, stage)
  const zoomed = h('span', { class: 'zoom-said', 'aria-live': 'polite' }, '100%')
  const zoom = h(
    'div',
    { class: 'zoom', role: 'group', 'aria-label': t('Zoom') },
    iconButton('minus', t('Zoom out'), { onclick: () => scale(at / 1.2) }),
    zoomed,
    iconButton('plus', t('Zoom in'), { onclick: () => scale(at * 1.2) }),
    iconButton('recenter', t('Recenter'), { onclick: () => recenter() }),
  )
  const node = h('div', { class: 'graph' }, canvas, zoom)
  menuOn(canvas, () => [
    { label: t('Recenter'), glyph: 'recenter', act: () => recenter() },
    { label: t('Actual size'), glyph: 'plus', act: () => scale(1) },
  ])
  // The paper has no edge: the view is where on it the canvas's corner is, and how near.
  let at = 1
  let x = 0
  let y = 0
  // Until it is moved, the graph keeps to the middle of a view that grows or shrinks.
  let moved = false
  let size = { width: 0, height: 0 }
  // The frames stand in the stage's middle, with room round them for the bows.
  let framed = { width: 0, height: 0 }
  let shape = ''
  let fitted = false
  const nodes = new Map()
  const capsuleMeta = new WeakMap()
  let boxes
  let links
  let previousFocus
  let lastScale = 0
  let pending = 0

  // Format a capsule's tooltip lazily on hover instead of formatting hundreds of dates during initial render.
  stage.addEventListener('pointerover', (event) => {
    const el = event.target?.closest?.('.capsule')
    if (!el) return
    const meta = capsuleMeta.get(el)
    if (!meta || meta.titled) return
    const long = Math.max(0, (meta.end ?? meta.to) - meta.start)
    const said = t('{session}, turn {turn}', { session: meta.key, turn: meta.index + 1 })
    el.title = t('{what}: {when}, {long}', { what: said, when: when(meta.start), long: meta.end === null ? t('still going') : lasting(long) })
    meta.titled = meta.end !== null
  })

  function schedule() {
    if (!pending) pending = requestAnimationFrame(() => {
      pending = 0
      show()
    })
  }

  function show() {
    stage.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${at})`
    const big = 120 * at
    if (lastScale !== at) {
      lastScale = at
      grid.style.setProperty('--grid-big', `${big}px`)
      grid.style.setProperty('--grid-small', `${24 * at}px`)
      const label = `${Math.round(at * 100)}%`
      if (zoomed.textContent !== label) zoomed.textContent = label
    }
    const ox = ((x % big) + big) % big - big
    const oy = ((y % big) + big) % big - big
    grid.style.transform = `translate3d(${ox}px, ${oy}px, 0)`
  }

  /** Zooms to a scale about a point of the canvas, which stays where it is: its middle unless said. */
  function scale(to, about = { x: canvas.clientWidth / 2, y: canvas.clientHeight / 2 }) {
    const next = Math.min(MOST, Math.max(LEAST, to))
    x = about.x - ((about.x - x) * next) / at
    y = about.y - ((about.y - y) * next) / at
    at = next
    moved = true
    schedule()
  }

  /** The graph as it opens: fitted to the view, in its middle. */
  function recenter() {
    if (!canvas.clientWidth || !size.width) return
    const width = canvas.clientWidth
    const height = canvas.clientHeight
    // The zoom control keeps to one corner, as far from the edges as what stands in the others.
    at = fit({ width, height }, size, framed, { width: zoom.offsetWidth + 2 * zoom.offsetLeft, height: 2 * (height - zoom.offsetTop) - zoom.offsetHeight })
    x = (width - size.width * at) / 2
    // One too tall for the view opens on its top, to be dragged down through.
    y = framed.height * at > height - 32 ? 16 : (height - size.height * at) / 2
    moved = false
    show()
  }

  /** Where on the canvas a pointer is. */
  const on = (event) => {
    const box = canvas.getBoundingClientRect()
    return { x: event.clientX - box.left, y: event.clientY - box.top }
  }

  // A pinch -- which a browser says as a wheel with Ctrl down -- and a mouse's wheel zoom about
  // the pointer; two fingers sliding over a trackpad move the paper. A trackpad is told from a
  // mouse as a browser lets it be: by its old wheelDelta, three times its delta the other way.
  canvas.addEventListener(
    'wheel',
    (event) => {
      event.preventDefault()
      const step = event.deltaMode === 1 ? 33 : event.deltaMode === 2 ? 400 : 1
      const sliding = !event.ctrlKey && (event.deltaX !== 0 || (event.wheelDeltaY ? event.wheelDeltaY === -3 * event.deltaY : event.deltaMode === 0))
      if (!sliding) {
        scale(at * Math.exp(-event.deltaY * step * (event.ctrlKey ? 0.01 : 0.0015)), on(event))
        return
      }
      x -= event.deltaX * step
      y -= event.deltaY * step
      moved = true
      schedule()
    },
    { passive: false },
  )
  // Safari, and so Humanize Desktop's window, says a pinch as a gesture of its own.
  let pinched = 1
  canvas.addEventListener('gesturestart', (event) => {
    event.preventDefault()
    pinched = at
  })
  canvas.addEventListener('gesturechange', (event) => {
    event.preventDefault()
    scale(pinched * event.scale, on(event))
  })

  // Dragging anywhere moves the paper, a node and all; a press that hardly moves is a click.
  let dragged = null
  let letGo = false
  canvas.addEventListener('pointerdown', (event) => {
    if (event.button > 1 || event.target.closest('input, textarea, select')) return
    dragged = { id: event.pointerId, from: { x: event.clientX, y: event.clientY }, was: { x, y }, moving: false }
  })
  canvas.addEventListener('pointermove', (event) => {
    if (!dragged || event.pointerId !== dragged.id) return
    const dx = event.clientX - dragged.from.x
    const dy = event.clientY - dragged.from.y
    if (!dragged.moving) {
      if (Math.hypot(dx, dy) < SLOP) return
      dragged.moving = true
      canvas.setPointerCapture(event.pointerId)
      canvas.classList.add('dragging')
      getSelection()?.removeAllRanges()
    }
    x = dragged.was.x + dx
    y = dragged.was.y + dy
    moved = true
    schedule()
  })
  const drop = (event) => {
    if (!dragged || event.pointerId !== dragged.id) return
    if (dragged.moving) {
      letGo = true
      canvas.classList.remove('dragging')
      setTimeout(() => (letGo = false))
    }
    dragged = null
  }
  // What a drag lets go over is not clicked.
  canvas.addEventListener(
    'click',
    (event) => {
      if (!letGo) return
      event.stopPropagation()
      event.preventDefault()
    },
    { capture: true },
  )
  canvas.addEventListener('pointerup', drop)
  canvas.addEventListener('pointercancel', drop)

  // A turn's label changes only when it starts or ends. The live clock moves
  // the capsules without reformatting their dates or replacing the links.
  function place(lane, session, from, to) {
    const span = Math.max(1, to - from)
    const { track, capsules } = lane
    while (capsules.length > session.turns.length) capsules.pop().el.remove()
    session.turns.forEach(({ start, end }, index) => {
      if (!capsules[index]) {
        const el = h('span', { class: 'capsule' })
        track.insertBefore(el, lane.now)
        capsules.push({ el })
      }
      const turn = capsules[index]
      const long = Math.max(0, (end ?? to) - start)
      if (turn.start !== start || turn.end !== end) {
        turn.el.classList.toggle('open', end === null)
        capsuleMeta.set(turn.el, { key: session.key, index, start, end, to, titled: false })
        turn.start = start
        turn.end = end
      } else if (lane.from === from && lane.to === to) return
      else if (end === null) {
        const meta = capsuleMeta.get(turn.el)
        if (meta) {
          meta.to = to
          meta.titled = false
        }
      }
      const left = `${Math.min(100, Math.max(0, ((start - from) / span) * 100)).toFixed(2)}%`
      const width = `max(3px, ${((long / span) * 100).toFixed(2)}%)`
      if (turn.left !== left) {
        turn.el.style.left = left
        turn.left = left
      }
      if (turn.width !== width) {
        turn.el.style.width = width
        turn.width = width
      }
    })
    lane.from = from
    lane.to = to
  }

  const across = () => abreast({ width: canvas.clientWidth, height: canvas.clientHeight })
  let last = null
  new ResizeObserver(() => {
    if (last && across() !== laidAcross) {
      shape = ''
      if (!moved) fitted = false
      draw(...last)
    } else if (!moved) recenter()
  }).observe(canvas)
  let laidAcross = ACROSS
  /** Whether it is to be drawn once the press down on it is over. */
  let owed = false
  const pressed = pressing(stage, () => {
    const draws = owed
    owed = false
    if (draws) draw(...last)
  })

  function shapeOf(model, epic) {
    let out = `${epic}\0${model.live ? 1 : 0}`
    for (const f of model.frames) {
      out += `\x01${f.flow}:${f.names.join(',')}`
    }
    for (const a of model.agents) {
      out += `\x02${a.name}\0${a.role}\0${a.spec}\0${a.said}\0${a.person ? 1 : 0}\0${a.color}`
      for (const s of a.sessions) out += `\x03${s.key}\0${s.about}`
    }
    return out
  }

  function draw(model, focus, epic) {
    last = [model, focus, epic]
    // An agent or a session pressed on stands until its click.
    if (pressed()) return void (owed = true)
    // Only a change in the layout or the destinations of links needs a new stage.
    const made = shapeOf(model, epic)
    const changed = made !== shape
    if (changed) {
      shape = made
      build(model, epic)
    }
    for (const agent of model.agents) {
      nodes.get(agent.name)?.(agent, agent.name === focus, model.from, model.to)
    }
    const latestFrom = model.latest?.[0] || ''
    const latestTo = model.latest?.[1] || ''
    const seenEdges = new Set()
    for (const one of model.handovers) {
      const key = `${one.from}\n${one.to}`
      seenEdges.add(key)
      const isLatest = latestFrom === one.from && latestTo === one.to
      let entry = links.items.get(key)
      if (!entry) {
        entry = edge(boxes[one.from], boxes[one.to], one, isLatest)
        if (!entry) continue
        links.svg.append(entry.el)
        links.items.set(key, entry)
      } else {
        if (entry.latest !== isLatest) {
          entry.latest = isLatest
          entry.el.classList.toggle('latest', isLatest)
          entry.path.setAttribute('marker-end', `url(#${isLatest ? 'arrow-latest' : 'arrow'})`)
        }
        if (entry.count !== one.count) {
          entry.count = one.count
          const said = `×${one.count}`
          const wide = 14 + said.length * 7
          entry.title.textContent = t('{from} handed to {to} {n} times', { from: one.from, to: one.to, n: one.count })
          entry.text.textContent = said
          entry.rect.setAttribute('x', String(entry.mid.x - wide / 2))
          entry.rect.setAttribute('width', String(wide))
        }
      }
    }
    for (const [key, entry] of links.items) {
      if (seenEdges.has(key)) continue
      entry.el.remove()
      links.items.delete(key)
    }
    if (focus && boxes[focus] && (changed || focus !== previousFocus)) {
      const box = boxes[focus]
      x = canvas.clientWidth / 2 - (box.x + box.w / 2) * at
      y = canvas.clientHeight / 2 - (box.y + box.h / 2) * at
      moved = true
      show()
    }
    previousFocus = focus
  }

  function build(model, epic) {
    const byName = Object.fromEntries(model.agents.map((one) => [one.name, one]))
    laidAcross = across()
    boxes = Object.create(null)
    const frames = []
    let y = 0
    let widest = 0
    for (const frame of model.frames) {
      const rows = []
      for (let index = 0; index < frame.names.length; index += laidAcross) rows.push(frame.names.slice(index, index + laidAcross))
      if (!rows.length) rows.push([])
      let inner = 0
      let height = LABEL
      for (const row of rows) {
        const tall = Math.max(HEAD + FOOT, ...row.map((name) => heightOf(byName[name])))
        inner = Math.max(inner, row.length * WIDE + Math.max(0, row.length - 1) * APART)
        row.forEach((name, index) => {
          boxes[name] = { x: INSET + index * (WIDE + APART), y: y + height, w: WIDE, h: heightOf(byName[name]) }
        })
        height += tall + DOWN
      }
      height = height - DOWN + INSET
      const width = Math.max(inner, WIDE) + INSET * 2
      frames.push({ flow: frame.flow, x: 0, y, w: width, h: height, names: frame.names })
      widest = Math.max(widest, width)
      y += height + DOWN * 0.6
    }
    // Every frame stands in the middle of the widest.
    for (const frame of frames) {
      const shift = (widest - frame.w) / 2
      frame.x = shift
      for (const name of frame.names) boxes[name].x += shift
    }
    // Room above and below for the widest bows, which reach out as far as the frames are wide.
    // Stacked one over another, they bow out to the sides instead.
    const room = INSET + Math.min(200, widest * 0.16)
    const aside = INSET + (laidAcross === 1 ? WIDE * 0.4 : 0)
    framed = { width: widest, height: Math.max(y - DOWN * 0.6, HEAD) }
    size = { width: framed.width + 2 * aside, height: framed.height + 2 * room }
    for (const box of Object.values(boxes)) {
      box.x += aside
      box.y += room
    }
    for (const frame of frames) {
      frame.x += aside
      frame.y += room
    }

    nodes.clear()
    const edges = svg(
      'svg',
      { class: 'edges', width: size.width, height: size.height, viewBox: `0 0 ${size.width} ${size.height}`, 'aria-hidden': 'true' },
      svg('defs', {}, arrow('arrow', 'edge-head'), arrow('arrow-latest', 'edge-head latest')),
    )
    links = { svg: edges, items: new Map() }
    stage.replaceChildren(
      ...frames.map((frame, index) =>
        h('div', { class: ['frame', index === 0 && 'root'], style: { left: `${frame.x}px`, top: `${frame.y}px`, width: `${frame.w}px`, height: `${frame.h}px` } }, h('span', { class: 'frame-label', title: frame.flow }, index === 0 ? t('flow') : t('called'), h('b', {}, flowName(frame.flow)))),
      ),
      edges,
      ...model.agents.filter((one) => boxes[one.name]).map((one) => agentNode(one, boxes[one.name], epic, model.live)),
    )
    stage.style.width = `${size.width}px`
    stage.style.height = `${size.height}px`
    if (!fitted && canvas.isConnected && canvas.clientWidth) {
      fitted = true
      recenter()
    } else show()
  }

  function agentNode(agent, box, epic, going) {
    let focused = false
    const lanes = []
    const dot = h('span', { class: 'dot live', 'aria-hidden': 'true', hidden: !agent.working })
    const stateText = document.createTextNode('')
    const state = h('span', { class: 'node-state' }, dot, stateText)
    const base = hash(`/epics/${encodeURIComponent(epic)}`)
    // The role an agent fills is said after its name, beside what it runs as; a person's is its name.
    const about = [agent.role !== agent.name && agent.role, agent.said].filter(Boolean).join(' · ')
    const head = h(
      'button',
      { class: 'node-head', type: 'button', 'aria-pressed': String(focused) },
      h('span', { class: 'node-name' }, h('i', { class: 'swatch', 'aria-hidden': 'true' }), agent.name, agent.person ? h('span', { class: 'node-tag' }, t('person')) : null),
      h('span', { class: 'node-spec', 'data-tip': agent.spec || null }, about || '—'),
      state,
    )
    head.addEventListener('click', () => open(agent.name))
    const sessions = agent.sessions.map((one) => {
      const track = h('span', { class: 'track', 'aria-hidden': 'true' })
      const now = going ? h('span', { class: 'now', style: { left: '100%' } }) : null
      if (now) track.append(now)
      const keyText = document.createTextNode('')
      const unreadDot = h('i', { class: 'unread', title: t('Unread'), hidden: true })
      const key = h('span', { class: 'session-key mono' }, keyText, unreadDot)
      const labelText = document.createTextNode('')
      const label = h('span', { class: 'sr-only' }, labelText)
      const link = h('a', { class: 'node-session', href: `${base}/sessions/${encodeURIComponent(one.key)}`, 'data-hmz': 'graph-session' }, key, track, label)
      lanes.push({ track, now, keyText, unreadDot, labelText, link, capsules: [] })
      return menuOn(link, () => [
        { head: one.key },
        { label: t('Open'), glyph: 'open', href: link.getAttribute('href') },
        { label: t('Copy link'), glyph: 'link', act: () => copy(link.href, t('Link copied')) },
      ])
    })
    const made = h(
      'div',
      {
        class: ['node', agent.working && 'working', agent.person && 'person', focused && 'focused', agent.sessions.some((one) => one.unread) && 'has-unread'],
        style: { left: `${box.x}px`, top: `${box.y}px`, width: `${box.w}px`, height: `${box.h}px`, '--lane': agent.color },
        'data-hmz': 'graph-agent',
        'data-agent': agent.name,
      },
      head,
      h(
        'div',
        { class: 'node-sessions' },
        h('a', { class: 'node-session node-log', href: `${base}/logs/${encodeURIComponent(agent.name)}`, 'data-hmz': 'graph-log' }, h('span', { class: 'session-key mono' }, t('≡ log')), h('span', { class: 'dim' }, agent.person ? t('asked and answered') : t('every session'))),
        sessions,
      ),
    )
    let lastState
    let lastWorking = Boolean(agent.working)
    let lastUnread = agent.sessions.some((one) => one.unread)
    nodes.set(agent.name, (next, selected, from, to) => {
      if (focused !== selected) {
        focused = selected
        made.classList.toggle('focused', selected)
        head.setAttribute('aria-pressed', String(selected))
      }
      const nextWorking = Boolean(next.working)
      if (lastWorking !== nextWorking) {
        lastWorking = nextWorking
        made.classList.toggle('working', nextWorking)
        dot.hidden = !nextWorking
      }
      const nextUnread = next.sessions.some((one) => one.unread)
      if (lastUnread !== nextUnread) {
        lastUnread = nextUnread
        made.classList.toggle('has-unread', nextUnread)
      }
      const text = [next.status, next.tokens ? t('{count} tokens', { count: next.tokens }) : ''].filter(Boolean).join(' · ')
      if (lastState !== text) {
        stateText.nodeValue = text
        lastState = text
      }
      next.sessions.forEach((one, i) => {
        const lane = lanes[i]
        const count = one.turns.length
        if (lane.count !== count || lane.working !== one.working || lane.unread !== one.unread || lane.about !== one.about) {
          lane.link.classList.toggle('working', one.working)
          lane.link.setAttribute('title', [one.key, one.about, t('{n} turns', { n: count })].filter(Boolean).join(' · '))
          lane.keyText.nodeValue = `${one.working ? '●' : '○'} ${one.key.split('/').pop()}`
          lane.unreadDot.hidden = !one.unread
          lane.labelText.nodeValue = one.working ? t('{session}: {count} turns, working', { session: one.key, count }) : t('{session}: {count} turns', { session: one.key, count })
          Object.assign(lane, { count, working: one.working, unread: one.unread, about: one.about })
        }
        place(lane, one, from, to)
      })
    })
    return menuOn(made, () => [
      { head: [agent.name, about].filter(Boolean).join(' · ') },
      agent.person ? null : { label: focused ? t('Shown') : t('Pick out'), glyph: 'agent', act: () => open(agent.name), disabled: focused },
      { label: t('Open log'), glyph: 'thread', href: `${base}/logs/${encodeURIComponent(agent.name)}` },
      ...agent.sessions.slice(0, 8).map((one) => ({ label: t('Open {name}', { name: one.key }), glyph: 'open', href: `${base}/sessions/${encodeURIComponent(one.key)}` })),
      '-',
      agent.spec && !agent.person ? { label: t('Copy agent'), glyph: 'copy', act: () => copy(agent.spec, t('Agent copied')) } : null,
    ])
  }

  return { node, draw, recenter }
}

function heightOf(agent) {
  // The log's row, then a row per session.
  return HEAD + ((agent ? agent.sessions.length : 0) + 1) * ROW + FOOT
}

function arrow(id, kind) {
  return svg('marker', { id, viewBox: '0 0 10 10', refX: '8.5', refY: '5', markerWidth: '7', markerHeight: '7', orient: 'auto-start-reverse' }, svg('path', { d: 'M0 0 10 5 0 10Z', class: kind }))
}

/**
 * One handover, bowed to one side so its way back is bowed to the other, from the edge of one
 * node to the edge of the next, with how many times it happened at its middle.
 */
function edge(from, to, one, last) {
  if (!from || !to) return null
  const a = { x: from.x + from.w / 2, y: from.y + from.h / 2 }
  const b = { x: to.x + to.w / 2, y: to.y + to.h / 2 }
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1
  const normal = { x: -(b.y - a.y) / length, y: (b.x - a.x) / length }
  // A handover past the nodes between bows wide enough to go round them.
  const bow = length > WIDE + APART + 10 ? Math.max(length * 0.3, WIDE * 0.75) : BOW
  const control = { x: (a.x + b.x) / 2 + normal.x * bow, y: (a.y + b.y) / 2 + normal.y * bow }
  const start = rim(from, a, control, 6)
  const end = rim(to, b, control, 10)
  const mid = { x: 0.25 * start.x + 0.5 * control.x + 0.25 * end.x, y: 0.25 * start.y + 0.5 * control.y + 0.25 * end.y }
  const said = `×${one.count}`
  const wide = 14 + said.length * 7
  const title = svg('title', {}, t('{from} handed to {to} {n} times', { from: one.from, to: one.to, n: one.count }))
  const path = svg('path', { d: `M${start.x} ${start.y} Q${control.x} ${control.y} ${end.x} ${end.y}`, 'marker-end': `url(#${last ? 'arrow-latest' : 'arrow'})` })
  const rect = svg('rect', { x: mid.x - wide / 2, y: mid.y - 10, width: wide, height: 20 })
  const text = svg('text', { x: mid.x, y: mid.y + 4, 'text-anchor': 'middle' }, said)
  const el = svg('g', { class: ['edge', last && 'latest'].filter(Boolean).join(' ') }, title, path, rect, text)
  return { el, title, path, rect, text, mid, count: one.count, latest: last }
}

/** Where a line from a node's middle towards a point leaves the node, and a little beyond. */
function rim(box, middle, toward, beyond) {
  const dx = toward.x - middle.x
  const dy = toward.y - middle.y
  const reach = Math.min(dx ? box.w / 2 / Math.abs(dx) : Infinity, dy ? box.h / 2 / Math.abs(dy) : Infinity)
  const length = Math.hypot(dx, dy) || 1
  return { x: middle.x + dx * reach + (dx / length) * beyond, y: middle.y + dy * reach + (dy / length) * beyond }
}
