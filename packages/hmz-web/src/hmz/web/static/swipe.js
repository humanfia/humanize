// A row swiped to the left by a finger, as a chat app's is: what stands past its right edge --
// what can be done to it -- comes in as far as the row is dragged, and stays once it is dragged
// past half of that; and a row a finger rests on opens its menu. One row is open at a time, and a touch
// anywhere else, or another row opened, shuts it. Only a finger does either: a pointer has the
// row's menu under its other button.

import { HOLD } from './hold.js'

/** How far a finger moves before what it does is told: a swipe of the row, or a scroll of its list. */
export const SLOP = 8

/**
 * Which way a finger that moved is taken to go: `x`, along the row, which swipes it; `y`, which
 * scrolls its list; or '' while it has not moved far enough to say.
 */
export function axisOf(dx, dy) {
  if (Math.hypot(dx, dy) < SLOP) return ''
  return Math.abs(dx) > Math.abs(dy) ? 'x' : 'y'
}

/**
 * How far to the left a row dragged by `dx` is drawn, as a number not above 0: from where it
 * stood -- shut, or open by the width of what stands past it -- and no further than that width.
 */
export function offsetOf(dx, width, open) {
  return Math.max(-width, Math.min(0, (open ? -width : 0) + dx))
}

/** Whether a row let go at an offset stays open: dragged past half of what stands past it. */
export function restsOpen(offset, width) {
  return width > 0 && -offset > width / 2
}

/**
 * How far a drawer or sheet dragged along its close axis is drawn: clamped to `0` when pulled
 * past its resting edge opposite the close direction (`dir`: `-1` for left, `1` for right/down).
 */
export function dismissOffset(delta, dir) {
  return dir < 0 ? Math.min(0, delta) : Math.max(0, delta)
}

/**
 * Whether a drawer or sheet let go closes: dragged past its distance threshold, or flicked
 * quickly along the close direction past a short floor.
 */
export function dismissCloses(offset, size, dir, velocity = 0) {
  const moved = offset * dir
  const threshold = Math.min(84, Math.max(48, size * 0.28))
  return moved >= threshold || (velocity * dir >= 0.45 && moved >= 24)
}

/**
 * Lets a touch finger drag a drawer or sheet along one axis to close it, tracking the finger
 * with a temporary inline transform and snapping shut or back when released. Only primary touch
 * pointers are read, so desktop mouse dragging and vertical scrolling stay untouched.
 *
 * @param {HTMLElement} surface Element that moves while dragged.
 * @param {object} how
 * @param {'x'|'y'} how.axis Axis of the closing gesture.
 * @param {-1|1} how.dir Close direction along the axis (`-1` left, `1` right or down).
 * @param {() => void} how.onClose Called once the gesture crosses the close threshold.
 * @param {() => boolean} [how.active] Whether the surface is currently open and dismissible.
 * @param {() => boolean} [how.allow] Extra guard (e.g., no popover menu open).
 * @param {HTMLElement} [how.listen] Element receiving pointer events, defaults to `surface`.
 * @param {string} [how.handle] Selector whose descendants may always start the drag.
 * @param {string} [how.scroller] Selector of a vertical scroller that must be at top before dragging down.
 * @returns {() => void} Removes all attached listeners.
 */
export function dismissDrag(surface, { axis, dir, onClose, active = () => true, allow = () => true, listen = surface, handle = '', scroller = '' }) {
  /** Active touch tracking state, or null. */
  let touch = null
  const ignore = (target) => {
    if (!(target instanceof Element)) return false
    if (handle && target.closest(handle)) return false
    return Boolean(target.closest('input, textarea, select, [contenteditable], .swiped, [data-hmz=graph], .xterm'))
  }
  const scrolledInside = (target) => {
    for (let el = target; el && el !== surface; el = el.parentElement) {
      if (el.scrollTop > 0) return true
    }
    const scrollEl = scroller && target ? target.closest(scroller) : null
    return Boolean(scrollEl && scrollEl.scrollTop > 0)
  }
  const clear = () => {
    surface.classList.remove('dragging')
    surface.style.removeProperty('transform')
  }
  const sizeOf = () => (axis === 'x' ? surface.offsetWidth || 300 : surface.offsetHeight || 400)
  const apply = (offset) => {
    surface.classList.add('dragging')
    surface.style.transform = axis === 'x' ? `translateX(${offset}px)` : `translateY(${offset}px)`
  }
  const onDown = (event) => {
    if (event.pointerType !== 'touch' || !event.isPrimary) return
    if (touch) clear()
    if (!active() || !allow() || ignore(event.target)) return
    const target = event.target instanceof Element ? event.target : null
    const inHandle = Boolean(handle && target?.closest(handle))
    if (axis === 'y' && dir > 0 && !inHandle && scrolledInside(target)) return
    touch = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      lastPos: axis === 'x' ? event.clientX : event.clientY,
      lastTime: event.timeStamp,
      velocity: 0,
      locked: false,
      offset: 0,
    }
  }
  const onMove = (event) => {
    if (!touch || event.pointerId !== touch.id) return
    const dx = event.clientX - touch.x
    const dy = event.clientY - touch.y
    const delta = axis === 'x' ? dx : dy
    if (!touch.locked) {
      const picked = axisOf(dx, dy)
      if (!picked) return
      // Wrong axis or wrong direction (e.g., left swipe on Ai-chan rows): leave the gesture alone.
      if (picked !== axis || delta * dir <= 0) {
        touch = null
        return
      }
      touch.locked = true
      listen.setPointerCapture(event.pointerId)
    }
    const at = event.timeStamp
    const pos = axis === 'x' ? event.clientX : event.clientY
    const dt = at - touch.lastTime
    // Ignore sub-frame bursts (<8ms) so jitter never fakes a flick.
    if (dt >= 8) {
      touch.velocity = (pos - touch.lastPos) / dt
      touch.lastPos = pos
      touch.lastTime = at
    }
    touch.offset = dismissOffset(delta, dir)
    apply(touch.offset)
  }
  const onEnd = (event) => {
    if (!touch || event.pointerId !== touch.id) return
    const current = touch
    touch = null
    if (!current.locked) return
    const velocity = event.timeStamp - current.lastTime > 100 ? 0 : current.velocity
    const close = event.type === 'pointerup' && dismissCloses(current.offset, sizeOf(), dir, velocity)
    clear()
    if (close) onClose()
  }
  const onLostCapture = (event) => {
    // Ignore bubbled lostpointercapture from children when `listen` acquires capture.
    if (event.target !== listen) return
    onEnd(event)
  }
  const onTouchMove = (event) => {
    if (touch?.locked && event.cancelable) event.preventDefault()
  }
  listen.addEventListener('pointerdown', onDown)
  listen.addEventListener('pointermove', onMove)
  listen.addEventListener('pointerup', onEnd)
  listen.addEventListener('pointercancel', onEnd)
  listen.addEventListener('lostpointercapture', onLostCapture)
  listen.addEventListener('touchmove', onTouchMove, { passive: false })
  return () => {
    listen.removeEventListener('pointerdown', onDown)
    listen.removeEventListener('pointermove', onMove)
    listen.removeEventListener('pointerup', onEnd)
    listen.removeEventListener('pointercancel', onEnd)
    listen.removeEventListener('lostpointercapture', onLostCapture)
    listen.removeEventListener('touchmove', onTouchMove)
    clear()
  }
}

/** The rows whose swipes and rests `swiped()` reads, so that no other hold reads them. */
const managed = new WeakSet()

/** Whether `el` is one of those rows, or inside one. */
export function manages(el) {
  for (let at = el; at; at = at.parentElement) if (managed.has(at)) return true
  return false
}

/** The row open now, as what shuts it, or null. */
let shown = null

/** Shuts the row a swipe left open, if any. */
export function unswiped() {
  shown?.()
}

/**
 * Lets a finger swipe a row to the left, bringing in what stands past its right edge, and open
 * its menu by resting on it. The row says how far it is drawn as its `--swipe`, which whatever
 * of it moves is moved by; `swiping` as a class while a finger drags it; and `swiped` while it
 * is open.
 *
 * @param {HTMLElement} row The row.
 * @param {HTMLElement} tray What stands past its right edge: inert until the row is open.
 * @param {{held?: () => void}} [how] `held`: what a finger resting on the row does.
 * @returns {{shut: () => void}}
 */
export function swiped(row, tray, { held = () => {} } = {}) {
  managed.add(row)
  let open = false
  /** The touch followed: where it began, which way it goes, and the timer of its rest. */
  let touch = null

  const put = (offset, moving) => {
    row.classList.toggle('swiping', moving)
    if (offset) row.style.setProperty('--swipe', `${offset}px`)
    else row.style.removeProperty('--swipe')
  }
  const settle = (to) => {
    open = to
    row.classList.toggle('swiped', open)
    tray.inert = !open
    put(open ? -tray.offsetWidth : 0, false)
    if (open) {
      if (shown && shown !== shut) shown()
      shown = shut
    } else if (shown === shut) shown = null
  }
  const shut = () => settle(false)
  /** What stops the click of a press that was a swipe or a rest, until the finger is lifted. */
  let stopper = null
  const unclicked = () => {
    if (stopper) return
    stopper = (event) => {
      event.preventDefault()
      event.stopPropagation()
    }
    row.addEventListener('click', stopper, { capture: true })
  }
  /** The finger lifted, the click it made, if any, has come: the next press is its own. */
  const lifted = () => {
    const was = stopper
    if (!was) return
    setTimeout(() => {
      row.removeEventListener('click', was, { capture: true })
      if (stopper === was) stopper = null
    }, 50)
  }
  const done = () => {
    if (!touch) return
    clearTimeout(touch.resting)
    touch = null
  }

  row.addEventListener('pointerdown', (event) => {
    if (event.pointerType !== 'touch' || !event.isPrimary) return
    done()
    touch = { id: event.pointerId, x: event.clientX, y: event.clientY, axis: '', offset: open ? -tray.offsetWidth : 0, resting: 0 }
    // On the row itself, never on what is under it: those are pressed, not rested on.
    if (!tray.contains(event.target))
      touch.resting = setTimeout(() => {
        if (!touch || touch.axis) return
        done()
        unclicked()
        held()
      }, HOLD)
  })
  row.addEventListener('pointermove', (event) => {
    if (!touch || event.pointerId !== touch.id) return
    const dx = event.clientX - touch.x
    if (!touch.axis) {
      touch.axis = axisOf(dx, event.clientY - touch.y)
      if (!touch.axis) return
      clearTimeout(touch.resting)
      if (touch.axis === 'x') {
        if (!open && dx > 0) {
          done()
          return
        }
        // Followed off the row, and never a press of it.
        try {
          row.setPointerCapture(event.pointerId)
        } catch {
          // A touch the browser no longer follows is followed while it stays on the row.
        }
        unclicked()
      }
    }
    if (touch.axis !== 'x') return
    touch.offset = offsetOf(dx, tray.offsetWidth, open)
    put(touch.offset, true)
  })
  const letGo = (event) => {
    if (event.type === 'lostpointercapture' && event.target !== row) return
    lifted()
    if (!touch || event.pointerId !== touch.id) return
    const { axis, offset } = touch
    done()
    if (axis === 'x') settle(event.type === 'pointerup' ? restsOpen(offset, tray.offsetWidth) : open)
  }
  row.addEventListener('pointerup', letGo)
  row.addEventListener('pointercancel', letGo)
  row.addEventListener('lostpointercapture', letGo)
  // The browser's own menu of a finger at rest, where it has one, is the row's: opened once.
  row.addEventListener('contextmenu', done)
  return { shut }
}

// A touch or a press anywhere but on the row open shuts it, as does its list scrolled.
if (typeof document !== 'undefined') {
  document.addEventListener(
    'pointerdown',
    (event) => {
      if (shown && !(event.target instanceof Element && event.target.closest('.swiped'))) shown()
    },
    { capture: true },
  )
  document.addEventListener(
    'scroll',
    (event) => {
      // Only what scrolls the row itself: the view beside the drawer scrolls as it is written in.
      const open = shown && document.querySelector('.swiped')
      if (open && event.target instanceof Node && event.target.contains(open)) shown()
    },
    { capture: true, passive: true },
  )
}
