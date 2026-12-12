// What an on-screen keyboard leaves of the window: read off `visualViewport` whenever it resizes
// or scrolls, and kept on the root as `--vv-top`, `--vv-bottom` and `--vv-height` so that the
// composer's dock, the side panel's sheet and dialogs rise above the keyboard rather than stand
// behind it. Imports nothing, so it is tested without a browser.

/** Least vertical shrinkage (in CSS pixels) treated as an open on-screen keyboard, above toolbar transitions. */
const KEYBOARD_MIN = 80

/**
 * How much of the layout viewport is cut off above and below the visual viewport by an on-screen
 * keyboard, in whole CSS pixels, and how tall the visual viewport stands.
 *
 * Pinch zoom shrinks `visualViewport.height` too (`scale !== 1`); zoomed viewports report zero
 * keyboard insets so the page does not pad itself or hide composer controls while zoomed.
 *
 * @param {number} innerHeight The layout viewport's height.
 * @param {{height?: number, offsetTop?: number, scale?: number} | null | undefined} visual `window.visualViewport`.
 * @returns {{top: number, bottom: number, height: number, open: boolean}}
 */
export function viewportInsets(innerHeight, visual) {
  if (!visual || !(visual.height > 0) || !(innerHeight > 0)) return { top: 0, bottom: 0, height: 0, open: false }
  const height = Math.round(visual.height)
  const scale = visual.scale > 0 ? visual.scale : 1
  if (Math.abs(scale - 1) > 0.01) return { top: 0, bottom: 0, height, open: false }
  const shrink = Math.round(innerHeight - visual.height)
  if (shrink < KEYBOARD_MIN) return { top: 0, bottom: 0, height, open: false }
  const top = Math.min(shrink, Math.max(0, Math.round(visual.offsetTop || 0)))
  const bottom = shrink - top
  return { top, bottom, height, open: true }
}

/**
 * The bounds of the visible window in layout-viewport coordinates, for placing menus and panels
 * clear of an on-screen keyboard.
 *
 * @param {{innerWidth?: number, innerHeight?: number, visualViewport?: {width?: number, height?: number, offsetLeft?: number, offsetTop?: number} | null}} [win]
 * @returns {{top: number, bottom: number, left: number, right: number, width: number, height: number}}
 */
export function visibleBox(win = typeof window === 'undefined' ? null : window) {
  if (!win) return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }
  const vv = win.visualViewport
  if (!vv || !(vv.width > 0) || !(vv.height > 0)) {
    const width = win.innerWidth ?? globalThis.innerWidth ?? 0
    const height = win.innerHeight ?? globalThis.innerHeight ?? 0
    return { top: 0, bottom: height, left: 0, right: width, width, height }
  }
  const top = Math.max(0, vv.offsetTop || 0)
  const left = Math.max(0, vv.offsetLeft || 0)
  return { top, bottom: top + vv.height, left, right: left + vv.width, width: vv.width, height: vv.height }
}

/**
 * Keeps the root's visual-viewport tokens in step with `window.visualViewport`, and keeps the
 * active field in sight when an on-screen keyboard opens.
 *
 * @param {Window} [win]
 * @param {Document} [doc]
 * @returns {() => void} Stops watching and clears what was set.
 */
export function watchViewport(win = window, doc = document) {
  const root = doc.documentElement
  const vv = win.visualViewport
  let wasOpen = false
  let settleTimer = null

  const sync = () => {
    const visual = win.visualViewport
    const scale = visual && visual.scale > 0 ? visual.scale : 1
    const zoomed = Math.abs(scale - 1) > 0.01
    const layoutHeight = Math.max(win.innerHeight, root.clientHeight || 0)
    const { top, bottom, height, open } = viewportInsets(layoutHeight, visual)
    if (top > 0) root.style.setProperty('--vv-top', `${top}px`)
    else root.style.removeProperty('--vv-top')
    if (bottom > 0) root.style.setProperty('--vv-bottom', `${bottom}px`)
    else root.style.removeProperty('--vv-bottom')
    if (open) root.style.setProperty('--vv-height', `${height}px`)
    else root.style.removeProperty('--vv-height')
    if (open) root.dataset.keyboard = 'open'
    else delete root.dataset.keyboard
    // iOS Safari can leave a stale root scroll offset after orientationchange or keyboard dismiss.
    if (!zoomed && typeof win.scrollTo === 'function' && (win.scrollX || (!open && win.scrollY))) {
      win.scrollTo(0, open ? win.scrollY || 0 : 0)
    }
    // Once the keyboard has opened, keep the field being typed into inside the shrunken pane.
    if (open && !wasOpen) {
      const active = doc.activeElement
      if (active && typeof active.matches === 'function' && active.matches('input, textarea, select, [contenteditable]') && typeof active.scrollIntoView === 'function') {
        active.scrollIntoView({ block: 'nearest' })
      }
    }
    wasOpen = open
  }

  // Third-party iOS keyboards can finish animating after focus without firing a final resize.
  const settle = () => {
    sync()
    if (settleTimer !== null) clearTimeout(settleTimer)
    settleTimer = setTimeout(() => {
      settleTimer = null
      sync()
    }, 250)
  }

  sync()
  win.addEventListener('resize', sync)
  win.addEventListener('orientationchange', settle)
  doc.addEventListener('focusin', settle)
  doc.addEventListener('focusout', settle)
  if (vv) {
    vv.addEventListener('resize', sync)
    vv.addEventListener('scroll', sync)
  }
  return () => {
    if (settleTimer !== null) clearTimeout(settleTimer)
    win.removeEventListener('resize', sync)
    win.removeEventListener('orientationchange', settle)
    doc.removeEventListener('focusin', settle)
    doc.removeEventListener('focusout', settle)
    if (vv) {
      vv.removeEventListener('resize', sync)
      vv.removeEventListener('scroll', sync)
    }
    root.style.removeProperty('--vv-top')
    root.style.removeProperty('--vv-bottom')
    root.style.removeProperty('--vv-height')
    delete root.dataset.keyboard
  }
}
