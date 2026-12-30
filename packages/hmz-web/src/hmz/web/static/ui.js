// What a desktop app does about the pointer that a page does not do by itself: a right click
// opens what can be done to the thing under it -- its own menu, never the browser's -- save in
// what is there to be read or written, where the browser's own menu copies and pastes; a tip
// says in full what is cut short, at once rather than when the browser gets round to it; and
// what is said for a moment -- a toast, a notice -- stands in one corner
// of the page, clear of what is typed.

import { h, icon } from './dom.js'
import { HOLD } from './hold.js'
import { t } from './i18n.js'
import { chain, closed, opened, tipping } from './layers.js'
import { EDGE, FLOOR, GAP, enter, place } from './shell.js'
import { manages } from './swipe.js'
import { visibleBox } from './viewport.js'

/** What each thing right-clicked offers, made as it is clicked. */
const menus = new WeakMap()

/**
 * Gives a thing a menu of its own, opened on a right click or the context menu key.
 *
 * @param {Element} el The thing.
 * @param {() => (Item|null|false|'-')[]} items What it offers, as `{label, glyph, act, href,
 *   danger, title}`, a `'-'` between groups, or a `{head}` saying what the menu is about, with
 *   `path: true` where that is a path.
 * @param {string} [kind] A class the menu is drawn with, where it is drawn another way.
 * @returns {Element} The thing.
 */
export function menuOn(el, items, kind = '') {
  menus.set(el, { items, kind })
  return el
}

/**
 * Makes a button the popup button of a thing's menu: pressed, it opens that menu under itself,
 * says it is open, shuts it where pressed again, and has the focus back once Escape shuts it or
 * a choice is made.
 *
 * @param {HTMLElement} button The button.
 * @param {Element} of The thing whose menu it opens, as `menuOn` gave it.
 * @returns {HTMLElement} The button.
 */
export function menuButton(button, of) {
  button.setAttribute('aria-haspopup', 'menu')
  button.setAttribute('aria-expanded', 'false')
  button.addEventListener('click', (event) => {
    if (shown?.anchor === button) return shown.close()
    const { items, kind } = menus.get(of)
    open(items, { kind, anchor: button, keyed: !event.detail })
  })
  return button
}

/** Copies text, saying so in a toast where it could and could not. */
export async function copy(text, what = t('Copied')) {
  try {
    await navigator.clipboard.writeText(text)
    toast(what)
  } catch {
    toast(t('Copy failed'))
  }
}

/**
 * Opens the menu a thing has, under it, as the menu key on it would: for a thing the keys move
 * to while the focus stays elsewhere.
 *
 * @param {Element} el The thing.
 * @param {HTMLElement|null} [back] What the focus goes back to as the menu closes.
 * @returns {boolean} Whether it has a menu.
 */
export function menuOf(el, back = null) {
  const menu = menus.get(el)
  if (!menu) return false
  return open(menu.items, { of: el, kind: menu.kind, back, keyed: true })
}

/** The one corner of the page where everything said for a moment stands, made as it is first used. */
let region = null
/** How many stand in it at most: the oldest goes as one more comes. */
const MOST = 3

/**
 * Says something for a moment in the corner of the page kept for it, over whatever was said
 * before: a toast, a notice that stays until what it is about answers.
 *
 * @param {HTMLElement} card What is said, drawn by whoever says it.
 * @param {number} [ms] How long it stays; 0, until what is given back is called.
 * @returns {() => void} What takes it away.
 */
export function posted(card, ms = 0) {
  if (!region) region = h('div', { class: 'toasts', 'data-hmz': 'toasts' })
  if (!region.isConnected) document.body.append(region)
  region.prepend(card)
  while (region.children.length > MOST) region.lastChild.remove()
  yielded()
  const away = () => card.remove()
  if (ms) setTimeout(away, ms)
  return away
}

/** Whether two boxes share any room. */
const meets = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom

/** Whether a box shares any room with something that floats, other than what holds `el`. */
function floated(box, el = null) {
  return chain().some((one) => !one.node.contains(el) && meets(one.node.getBoundingClientRect(), box))
}

/** What is said for a moment gives way to a menu opened where it stands, and is back once that closed. */
function yielded() {
  if (!region) return
  region.style.visibility = [...region.children].some((card) => floated(card.getBoundingClientRect())) ? 'hidden' : ''
}

addEventListener('hmz:layers', yielded)

let toasting = null

/** Says one short thing in that corner, for a moment -- or for as long as is asked -- in place of the last. */
export function toast(said, ms = 1600) {
  toasting?.remove()
  toasting = h('div', { class: 'toast', role: 'status' }, said)
  posted(toasting, ms)
}

/** The menu open, of those opened here: its layer, with what closes it. */
let shown = null

/** Where the browser's own menu is the right one: what is there to be read, copied or written. */
function readable(target) {
  return Boolean(target.closest('input, textarea, select, [contenteditable], .selectable, .thread, .prose, pre, code, dd, .said, .error, .note, .bar-sub .mono'))
}

/**
 * Opens a menu of what a thing offers: under the button that opens it; with its corner at the
 * pointer that asked for it; or, asked for by a key, under the thing itself. Whether there was
 * anything to offer.
 *
 * @param {() => (Item|null|false|'-')[]} items
 * @param {{x?: number, y?: number, kind?: string, anchor?: HTMLElement|null, of?: Element|null, back?: HTMLElement|null, keyed?: boolean}} where
 *   `anchor`, the button; `of`, the thing whose menu it is; `x` and `y`, where the pointer
 *   was; `keyed`, whether a key asked for it.
 */
function open(items, { x = 0, y = 0, kind = '', anchor = null, of = null, back = null, keyed = false, keep = null }) {
  const made = items().filter((one) => one !== null && one !== false && one !== undefined)
  if (!made.length) return false
  const menu = h('div', { class: ['popover context', kind], role: 'menu' })
  // The focus goes back, as it closes, to whatever held it as it opened.
  const held = document.activeElement instanceof HTMLElement && document.activeElement !== document.body ? document.activeElement : null
  const layer = { node: menu, anchor, over: of, back: back ?? (anchor ? null : held), close, keep }
  function close() {
    if (shown !== layer) return
    const within = menu.contains(document.activeElement)
    closed(layer)
    shown = null
    menu.remove()
    anchor?.setAttribute('aria-expanded', 'false')
    // Opened from a box that keeps the focus while the keys move elsewhere, and closed by a
    // press that put the focus nowhere: the box is typed into still.
    if (within && back && document.activeElement === document.body) back.focus({ preventScroll: true })
  }
  for (const one of made) {
    if (one === '-') {
      if (menu.lastChild && menu.lastChild.tagName !== 'HR') menu.append(h('hr'))
      continue
    }
    if (one.head) {
      menu.append(h('div', { class: ['popover-head context-head selectable', one.path && 'path'], title: one.head }, one.head))
      continue
    }
    const kids = [h('span', { class: 'choice-mark', 'aria-hidden': 'true' }, one.glyph ? icon(one.glyph) : null), h('span', { class: 'choice-text' }, h('span', { class: 'choice-label' }, one.label))]
    const item = one.href ? h('a', { class: ['choice', one.danger && 'danger'], role: 'menuitem', href: one.href, title: one.title || null }, kids) : h('button', { class: ['choice', one.danger && 'danger'], type: 'button', role: 'menuitem', disabled: one.disabled, title: one.title || null }, kids)
    item.addEventListener('click', () => {
      close()
      if (one.act) one.act()
    })
    menu.append(item)
  }
  if (menu.lastChild && menu.lastChild.tagName === 'HR') menu.lastChild.remove()
  document.body.append(menu)
  opened(layer)
  shown = layer
  if (anchor) {
    // Under the button or over it, whichever has the room, and never on it: pressed again,
    // the button shuts it.
    place(menu, anchor)
    anchor.setAttribute('aria-expanded', 'true')
  } else if (keyed) {
    // No pointer says where: under the thing, as under a button, and never on it.
    place(menu, of)
  } else {
    // Its corner where the pointer is, as a desktop app's menu: moved in from an edge it would
    // cross, never thrown across the pointer, and no taller than the window, where it scrolls.
    const vp = visibleBox()
    menu.style.setProperty('--room', `${Math.max(FLOOR, vp.height - 2 * EDGE)}px`)
    const { width, height } = menu.getBoundingClientRect()
    menu.style.left = `${Math.max(vp.left + EDGE, Math.min(x, vp.right - width - EDGE))}px`
    menu.style.top = `${Math.max(vp.top + EDGE, Math.min(y, vp.bottom - height - EDGE))}px`
  }
  enter(menu, keyed)
  return true
}

/** Opens what is offered at `target`, where it has a menu of its own. */
function offer(target, x, y, keyed = false) {
  // The thing nearest the pointer that has a menu of its own.
  let at = target
  while (at && !menus.has(at)) at = at.parentElement
  if (!at || (readable(target) && String(getSelection()))) return false
  const box = at.getBoundingClientRect()
  const { items, kind } = menus.get(at)
  return open(items, { x: x || box.left + 8, y: y || box.bottom, kind, of: at, keyed })
}

document.addEventListener('contextmenu', (event) => {
  const target = event.target instanceof Element ? event.target : null
  if (!target) return
  // Inside what floats, or on the button whose menu is open: that one's, and nothing opens
  // behind it.
  if (chain().some((one) => one.node.contains(target) || one.anchor?.contains(target))) {
    if (!readable(target)) event.preventDefault()
    return
  }
  // A hold opens the menu itself, and a phone may raise this event for the same hold:
  // it must not open the menu a second time. One from the holding pointer that comes before
  // the timer completes the hold; one from any other pointer, as the menu key on what has
  // the focus, gives the hold up and answers for its own thing.
  if (holding) {
    if (event.pointerId === holding.pointerId) {
      event.preventDefault()
      openHeld()
      return
    }
    release()
  }
  // The contextmenu the held pointer itself raises is the hold's; another pointer's is its own.
  if (swallow && event.pointerId === swallow.pointerId) {
    event.preventDefault()
    return
  }
  if (offer(target, event.clientX, event.clientY, byKey)) {
    event.preventDefault()
    return
  }
  // Nothing to offer here, and nothing to read or write: the browser's menu is no app's.
  if (!readable(target)) event.preventDefault()
})

// -------------------------------------------------------- a finger held still

// A phone has no right click. A finger held still on a thing opens what a right click
// opens; moving, scrolling or lifting first gives up, so that scrolling and selecting
// keep working, and the browser's own menu stays where there is text to read or write.
const SLOP = 10
let holding = null
let swallow = null

function release() {
  if (!holding) return
  clearTimeout(holding.timer)
  holding = null
}

function liftSettled() {
  swallow = null
}

function openHeld() {
  if (!holding) return
  const { x, y, pointerId, timer } = holding
  clearTimeout(timer)
  holding = null
  // The press point's thing, as it is now: a list update may have drawn its row anew.
  let at = document.elementFromPoint(x, y)
  while (at && !menus.has(at)) at = at.parentElement
  if (!at) return
  const { items, kind } = menus.get(at)
  const made = open(items, { x, y, kind, of: at, keyed: false, keep: (target) => {
    if (!swallow || !(target instanceof Node)) return false
    const under = document.elementsFromPoint(x, y).find((one) => !one.closest('.popover.context'))
    return Boolean(under && (under === target || under.contains(target) || target.contains(under)))
  } })
  // The menu opens under the finger: the click its lift makes must not choose an item,
  // where the browser makes one, and only that click. It is armed while that finger is
  // down; the first press after it lifts is a new gesture, whose click is the user's own.
  if (made) swallow = { pointerId, lifted: false }
}

document.addEventListener('pointerdown', (event) => {
  release()
  // A press after the held finger lifted is a new gesture: the lift made its click or none,
  // and this press's click is the user's own.
  if (swallow?.lifted) liftSettled()
  if (!['touch', 'pen'].includes(event.pointerType) || event.button !== 0) return
  const target = event.target instanceof Element ? event.target : null
  if (!target || readable(target)) return
  let at = target
  while (at && !menus.has(at)) at = at.parentElement
  if (!at || manages(at)) return
  holding = { x: event.clientX, y: event.clientY, pointerId: event.pointerId, began: event.timeStamp,
    timer: setTimeout(openHeld, HOLD) }
}, true)

document.addEventListener('pointermove', (event) => {
  if (holding?.pointerId !== event.pointerId) return
  if (Math.hypot(event.clientX - holding.x, event.clientY - holding.y) > SLOP) release()
}, true)

document.addEventListener('pointerup', (event) => {
  if (holding?.pointerId === event.pointerId) {
    // Held long enough, though the page was too busy to hear so before the finger lifted.
    if (event.timeStamp - holding.began >= HOLD) openHeld()
    else release()
  }
  // A little after that finger lifts, its click -- where the browser made one -- is past,
  // and a tap of the user's own must not be eaten.
  if (swallow?.pointerId === event.pointerId) {
    swallow.lifted = true
    setTimeout(liftSettled, 150)
  }
}, true)

document.addEventListener('pointercancel', (event) => {
  release()
  if (swallow?.pointerId === event.pointerId) liftSettled()
}, true)
document.addEventListener('scroll', (event) => {
  // A scroll of what is under the finger gives the hold up; a list scrolling elsewhere, as
  // the thread follows an answer, is not the finger's. The swallow is the lift's to settle.
  if (holding && event.target instanceof Node && event.target.contains(document.elementFromPoint(holding.x, holding.y))) release()
}, true)
window.addEventListener('blur', () => {
  release()
  liftSettled()
})

document.addEventListener('click', (event) => {
  // Only the click the lifting finger makes is eaten; a click while the finger still rests
  // is the user's own.
  if (!swallow?.lifted) return
  liftSettled()
  event.stopPropagation()
  event.preventDefault()
}, true)
document.addEventListener('keydown', () => {
  // A key pressed after the finger lifted settles the guard: the click a key makes is the user's.
  if (swallow?.lifted) liftSettled()
}, true)

// ------------------------------------------------------------------ tips

let tip = null
let waiting = 0
let over = null
/** Where the pointer last was, and whether what is under it there was used since: a press or a key. */
let px = 0
let py = 0
let used = false
/** Whether the last thing done was a key pressed, not a pointer: what asks for a menu next. */
let byKey = false

/** What a thing says of itself on hover: what it was given, or its own text where cut short. */
function said(el) {
  if (el.dataset.tip) return el.dataset.tip
  if (el.hasAttribute('title')) {
    // Taken over, so that the browser's own slow tip never shows beside this one.
    el.dataset.tip = el.getAttribute('title')
    el.removeAttribute('title')
    return el.dataset.tip
  }
  return ''
}

function cut(el) {
  return el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1
}

/** What a thing reads as: its text, without what is drawn in it for the eye alone. */
function read(el) {
  const copy = el.cloneNode(true)
  for (const one of copy.querySelectorAll('[aria-hidden=true]')) one.remove()
  return copy.textContent.trim()
}

/**
 * Whether a tip has no place by a thing: it is, or is in, a button whose own menu is open --
 * the menu says more than a tip would, and stands where it would -- or a menu is open that it
 * is not in, which is all that is pointed at while it is.
 */
function busy(el) {
  const top = chain().at(-1)
  return Boolean(el.closest('[aria-haspopup][aria-expanded="true"]') || (top && top.kind !== 'panel' && !top.node.contains(el)))
}

/** Whether what a tip says is a path, which is said in the face a path is written in. */
const PATH = /^(?:~|\.{1,2})?\/\S|^[A-Za-z]:\\/

/** How far from the pointer a tip that stands by it starts, across and down: clear of the pointer's own arrow. */
const BY = [12, 18]

/**
 * Shows the tip of a thing where it covers nothing the thing is read with: under it, or over
 * it where there is no room, as a menu is placed -- so over the whole box typed into, by a
 * control of it, though by its button on a bar and not under the bar's line; beside the menu
 * a choice is in, or the sidebar a row or a folder's head is in, whose next rows it would lie
 * on; and by the pointer on a thing wider than it is, a row whose start is far from where the
 * pointer rests -- under the pointer, or over the thing. Never on anything else that floats.
 */
function show(el, text) {
  tip?.remove()
  tip = h('div', { class: ['tip', PATH.test(text) && !text.includes('\n') ? 'mono' : ''], role: 'tooltip' }, text)
  document.body.append(tip)
  const box = el.getBoundingClientRect()
  const { width, height } = tip.getBoundingClientRect()
  const put = (left, top) => {
    tip.style.left = `${Math.max(EDGE, Math.min(left, innerWidth - width - EDGE))}px`
    tip.style.top = `${Math.max(EDGE, Math.min(top, innerHeight - height - EDGE))}px`
  }
  const by = (chain().findLast((one) => one.node.contains(el))?.node ?? (el.closest('.sidebar a, .side-scroll') ? el.closest('.sidebar') : null))?.getBoundingClientRect()
  const beside = by && [by.right + GAP, by.left - GAP - width].find((left) => left >= EDGE && left + width + EDGE <= innerWidth)
  // A mark that asks to be said by itself is, just at its right and level with its middle --
  // wherever on it the pointer is -- or at its left where the window has no room at its right.
  if (el.dataset.tipAt === 'mark') put(box.right + GAP + width + EDGE <= innerWidth ? box.right + GAP : box.left - GAP - width, box.top + box.height / 2 - height / 2)
  else if (beside) put(beside, box.top)
  else if (box.width > width && !el.closest('.composer-desk')) put(px + BY[0], py + BY[1] + height + EDGE <= innerHeight ? py + BY[1] : Math.min(py, box.top) - GAP - height)
  else {
    // Over the whole box typed into, by a control of it or a chip of the row under it: a menu
    // opened from a chip stands by its chip, a tip nobody opened never on what is typed. On its
    // other side where something floats on the first.
    const by = el.closest('.composer-desk')?.querySelector('.composer-box') ?? null
    const up = Boolean(by)
    place(tip, el, { up, by, clear: false })
    if (floated(tip.getBoundingClientRect(), el)) place(tip, el, { up: !up, by, clear: false })
  }
  if (floated(tip.getBoundingClientRect(), el)) lower()
}

function hide() {
  lower()
  over = null
}

/** Takes the tip down and keeps it down for what the pointer is over, until the pointer leaves that. */
function lower() {
  clearTimeout(waiting)
  tip?.remove()
  tip = null
}

// The weakest thing on the page: down at every press, key and scroll of what it is about, and
// whenever anything that floats opens or closes.
tipping((event) => {
  // A scroll elsewhere moves nothing it says anything of.
  if (event?.type === 'scroll' && !(over && event.target instanceof Node && event.target.contains(over))) return
  if (event?.type === 'pointerdown' || event?.type === 'keydown') {
    used = true
    byKey = event.type === 'keydown'
  }
  lower()
})

document.addEventListener(
  'pointermove',
  (event) => {
    px = event.clientX
    py = event.clientY
  },
  { capture: true, passive: true },
)

document.addEventListener('pointerover', (event) => {
  const target = event.target instanceof Element ? event.target : null
  // Never from a finger, which rests on nothing; nor for what was drawn again under a pointer
  // that has not moved since it pressed.
  if (!target || event.pointerType === 'touch' || (used && event.clientX === px && event.clientY === py)) return
  used = false
  // Where it is now, though it never moved here: under one at rest as the page was drawn.
  px = event.clientX
  py = event.clientY
  // The nearest thing with something to say: given, or cut short and so not said in full.
  let at = target
  let text = ''
  while (at && at !== document.body) {
    text = said(at)
    if (text) break
    // The words on the picker of a flow take no pointer: what is pointed at is the picker.
    const words = at.matches('[data-hmz=flow]') ? at.querySelector('[data-part=flow]') : at
    if (words?.matches('.side-label, .bar-title h1, [data-part=flow], .result-task, .card-about, .node-spec, .chip, .crumbs, .side-folder-name, .path, .path-entry span, .choice-about, .ask-closed-asked, .ask-block-title, .ask-block-sum') && cut(words)) {
      // A row of the sidebar says one thing wherever on it the pointer is: what the row was
      // given to say, which says what is cut short as well.
      const row = at.closest('.sidebar a')
      text = (row && said(row)) || words.textContent.trim()
      at = row ?? at
      break
    }
    at = at.parentElement
  }
  if (at === over) return
  hide()
  // Nothing is said twice: what it reads in full already is all it would say.
  if (!text || !at || busy(at) || (text === read(at) && ![at, ...at.querySelectorAll('*')].some(cut))) return
  over = at
  waiting = setTimeout(() => at.isConnected && !busy(at) && show(at, text), 250)
})
document.addEventListener('pointerout', (event) => {
  if (over && !over.contains(event.relatedTarget)) hide()
})
