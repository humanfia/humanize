// What an on-screen keyboard leaves of the window: read off `visualViewport` whenever it resizes
// or scrolls, and kept on the root as `--vv-top`, `--vv-bottom` and `--vv-height` so that the
// composer's dock, the side panel's sheet and dialogs rise above the keyboard rather than stand
// behind it (Section 3.4.1.4.4 of protocol/web/web.md). Imports nothing, so it is tested without
// a browser.

/**
 * How much of the layout viewport is cut off above and below the visual viewport, in whole CSS
 * pixels, and how tall the visual viewport stands.
 *
 * @param {number} innerHeight The layout viewport's height.
 * @param {{height?: number, offsetTop?: number} | null | undefined} visual `window.visualViewport`.
 * @returns {{top: number, bottom: number, height: number, open: boolean}}
 */
export function viewportInsets(innerHeight, visual) {
  if (!visual || !(visual.height > 0) || !(innerHeight > 0)) return { top: 0, bottom: 0, height: 0, open: false }
  const top = Math.max(0, Math.round(visual.offsetTop || 0))
  const height = Math.round(visual.height)
  const bottom = Math.max(0, Math.round(innerHeight - visual.height - (visual.offsetTop || 0)))
  return { top, bottom, height, open: bottom > 0 }
}

/**
 * The bounds of the visible window in layout-viewport coordinates, for placing menus and panels
 * clear of an on-screen keyboard.
 *
 * @param {{innerWidth: number, innerHeight: number, visualViewport?: {width?: number, height?: number, offsetLeft?: number, offsetTop?: number} | null}} [win]
 * @returns {{top: number, bottom: number, left: number, right: number, width: number, height: number}}
 */
export function visibleBox(win = typeof window === 'undefined' ? null : window) {
  if (!win) return { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 }
  const vv = win.visualViewport
  if (!vv || !(vv.width > 0) || !(vv.height > 0)) {
    return { top: 0, bottom: win.innerHeight, left: 0, right: win.innerWidth, width: win.innerWidth, height: win.innerHeight }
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

  const sync = () => {
    const { top, bottom, height, open } = viewportInsets(win.innerHeight, win.visualViewport)
    if (top > 0) root.style.setProperty('--vv-top', `${top}px`)
    else root.style.removeProperty('--vv-top')
    if (bottom > 0) root.style.setProperty('--vv-bottom', `${bottom}px`)
    else root.style.removeProperty('--vv-bottom')
    if (open || top > 0) root.style.setProperty('--vv-height', `${height}px`)
    else root.style.removeProperty('--vv-height')
    if (open) root.dataset.keyboard = 'open'
    else delete root.dataset.keyboard
    // Once the keyboard has opened, keep the field being typed into inside the shrunken pane.
    if (open && !wasOpen) {
      const active = doc.activeElement
      if (active && typeof active.matches === 'function' && active.matches('input, textarea, select, [contenteditable]') && typeof active.scrollIntoView === 'function') {
        active.scrollIntoView({ block: 'nearest' })
      }
    }
    wasOpen = open
  }

  sync()
  win.addEventListener('resize', sync)
  if (vv) {
    vv.addEventListener('resize', sync)
    vv.addEventListener('scroll', sync)
  }
  return () => {
    win.removeEventListener('resize', sync)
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
