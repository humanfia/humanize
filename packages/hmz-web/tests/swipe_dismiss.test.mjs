import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { page } from './page.mjs'

const { body, el } = page()
const { dismissCloses, dismissDrag, dismissOffset, swiped } = await import('../src/hmz/web/static/swipe.js')

/** Creates a PointerEvent-like Event carrying standard touch fields and `timeStamp`. */
function pointerEvent(type, { pointerType = 'touch', isPrimary = true, pointerId = 1, clientX = 0, clientY = 0, target = null, timeStamp = 0 } = {}) {
  const event = new Event(type, { bubbles: true, cancelable: true })
  Object.assign(event, { pointerType, isPrimary, pointerId, clientX, clientY })
  Object.defineProperty(event, 'target', { value: target })
  Object.defineProperty(event, 'timeStamp', { value: timeStamp })
  return event
}

test('dismissOffset clamps drag to the close direction only', () => {
  assert.equal(dismissOffset(-120, -1), -120)
  assert.equal(dismissOffset(40, -1), 0)
  assert.equal(dismissOffset(90, 1), 90)
  assert.equal(dismissOffset(-30, 1), 0)
})

test('dismissCloses uses distance threshold and flick velocity', () => {
  assert.equal(dismissCloses(-84, 300, -1, 0), true)
  assert.equal(dismissCloses(-40, 300, -1, 0), false)
  assert.equal(dismissCloses(-30, 300, -1, -0.6), true)
  assert.equal(dismissCloses(16, 300, 1, 0.9), false)
  assert.equal(dismissCloses(90, 400, 1, 0), true)
})

test('dismissDrag closes left-swipe drawer only on primary touch past threshold and cleans up', () => {
  const surface = el('aside', { class: 'sidebar' })
  surface.box = { left: 0, top: 0, width: 300, height: 600 }
  body.append(surface)
  let closed = 0
  let isActive = true
  const stop = dismissDrag(surface, {
    axis: 'x',
    dir: -1,
    active: () => isActive,
    onClose: () => closed++,
  })

  // Mouse pointer drag is ignored so desktop interactions stay untouched.
  surface.dispatchEvent(pointerEvent('pointerdown', { pointerType: 'mouse', clientX: 200, clientY: 100, target: surface, timeStamp: 0 }))
  surface.dispatchEvent(pointerEvent('pointermove', { pointerType: 'mouse', clientX: 40, clientY: 100, target: surface, timeStamp: 50 }))
  surface.dispatchEvent(pointerEvent('pointerup', { pointerType: 'mouse', clientX: 40, clientY: 100, target: surface, timeStamp: 60 }))
  assert.equal(closed, 0)

  // Vertical scrolling leaves drawer alone.
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 200, clientY: 100, target: surface, timeStamp: 0 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 196, clientY: 140, target: surface, timeStamp: 40 }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 196, clientY: 140, target: surface, timeStamp: 50 }))
  assert.equal(closed, 0)

  // Pull opposite the close direction cancels tracking.
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 100, target: surface, timeStamp: 0 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 140, clientY: 100, target: surface, timeStamp: 40 }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 140, clientY: 100, target: surface, timeStamp: 50 }))
  assert.equal(closed, 0)

  // Drag left past threshold closes and clears inline styles/class.
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 240, clientY: 100, target: surface, timeStamp: 0 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 220, clientY: 102, target: surface, timeStamp: 20 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 120, clientY: 102, target: surface, timeStamp: 80 }))
  assert.equal(surface.classList.contains('dragging'), true)
  assert.equal(surface.style.transform, 'translateX(-120px)')
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 120, clientY: 102, target: surface, timeStamp: 90 }))
  assert.equal(closed, 1)
  assert.equal(surface.classList.contains('dragging'), false)
  assert.equal(surface.style.transform, undefined)

  // Inactive state ignores touch drag.
  isActive = false
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 240, clientY: 100, target: surface, timeStamp: 0 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 100, target: surface, timeStamp: 60 }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 100, target: surface, timeStamp: 70 }))
  assert.equal(closed, 1)

  // Short fast flick closes by velocity.
  isActive = true
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 200, clientY: 100, target: surface, timeStamp: 0 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 185, clientY: 100, target: surface, timeStamp: 16 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 160, clientY: 100, target: surface, timeStamp: 36 }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 160, clientY: 100, target: surface, timeStamp: 40 }))
  assert.equal(closed, 2)

  // Cleanup stops further handling.
  stop()
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 240, clientY: 100, target: surface, timeStamp: 0 }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 100, target: surface, timeStamp: 60 }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 100, target: surface, timeStamp: 70 }))
  assert.equal(closed, 2)
  surface.remove()
})

test('dismissDrag respects scroller scrollTop, handle bypass, allow guard, and ignored controls', () => {
  const surface = el('aside', { class: 'inspector' })
  surface.box = { left: 0, top: 0, width: 390, height: 500 }
  const handle = el('div', { class: 'sheet-handle' })
  const scroller = el('div', { class: 'panel-pane' })
  const nestedScroller = el('div', { class: 'cm-scroller' })
  const nestedLeaf = el('div')
  const field = el('input')
  const xterm = el('div', { class: 'xterm' })
  nestedScroller.append(nestedLeaf)
  scroller.append(nestedScroller, field, xterm)
  surface.append(handle, scroller)
  body.append(surface)

  let closed = 0
  let allowed = true
  dismissDrag(surface, {
    axis: 'y',
    dir: 1,
    handle: '.sheet-handle',
    scroller: '.panel-pane',
    allow: () => allowed,
    onClose: () => closed++,
  })

  // Blocked when allow() is false (e.g., menu popover open).
  allowed = false
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 20, target: handle }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 150, target: handle }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 150, target: handle }))
  assert.equal(closed, 0)
  allowed = true

  // Ignored inside text inputs.
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 100, target: field }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 240, target: field }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 240, target: field }))
  assert.equal(closed, 0)

  // Blocked when scroller is scrolled down, unless started on handle.
  scroller.scrollTop = 48
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 100, target: scroller }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 240, target: scroller }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 240, target: scroller }))
  assert.equal(closed, 0)

  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 20, target: handle }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 150, target: handle }))
  assert.equal(surface.style.transform, 'translateY(130px)')
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 150, target: handle }))
  assert.equal(closed, 1)

  // Blocked when a nested scrollable ancestor is scrolled.
  scroller.scrollTop = 0
  nestedScroller.scrollTop = 32
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 100, target: nestedLeaf }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 240, target: nestedLeaf }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 240, target: nestedLeaf }))
  assert.equal(closed, 1)

  // Blocked inside .xterm terminal views.
  nestedScroller.scrollTop = 0
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 100, target: xterm }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 240, target: xterm }))
  surface.dispatchEvent(pointerEvent('pointerup', { clientX: 100, clientY: 240, target: xterm }))
  assert.equal(closed, 1)

  // Bubbled lostpointercapture from a child element must not cancel the active drag.
  surface.dispatchEvent(pointerEvent('pointerdown', { clientX: 100, clientY: 20, target: handle }))
  surface.dispatchEvent(pointerEvent('pointermove', { clientX: 100, clientY: 150, target: handle }))
  surface.dispatchEvent(pointerEvent('lostpointercapture', { clientX: 100, clientY: 150, target: handle }))
  assert.equal(surface.classList.contains('dragging'), true)
  surface.dispatchEvent(pointerEvent('lostpointercapture', { clientX: 100, clientY: 150, target: surface }))
  assert.equal(surface.classList.contains('dragging'), false)
  assert.equal(surface.style.transform, undefined)
  assert.equal(closed, 1)
  surface.remove()
})

test('swiped ignores bubbled lostpointercapture from a child button so left-swipe opens tray', () => {
  const row = el('li', { class: 'aichan-row' })
  row.box = { left: 0, top: 0, width: 320, height: 64 }
  const child = el('button', { class: 'aichan-pick' })
  child.box = { left: 0, top: 0, width: 320, height: 64 }
  const tray = el('div', { class: 'aichan-swipe' })
  tray.box = { left: 320, top: 0, width: 180, height: 64 }
  tray.inert = true
  row.append(child, tray)
  body.append(row)
  swiped(row, tray)

  row.dispatchEvent(pointerEvent('pointerdown', { clientX: 280, clientY: 32, target: child }))
  row.dispatchEvent(pointerEvent('pointermove', { clientX: 250, clientY: 32, target: child }))
  row.dispatchEvent(pointerEvent('lostpointercapture', { clientX: 240, clientY: 32, target: child }))
  assert.equal(row.classList.contains('swiping'), true)

  row.dispatchEvent(pointerEvent('pointermove', { clientX: 120, clientY: 32, target: child }))
  row.dispatchEvent(pointerEvent('pointerup', { clientX: 120, clientY: 32, target: child }))
  assert.equal(row.classList.contains('swiped'), true)
  assert.equal(tray.inert, false)
  row.remove()
})
