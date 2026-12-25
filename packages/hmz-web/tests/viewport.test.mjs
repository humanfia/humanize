import assert from 'node:assert/strict'
import { test } from 'node:test'

import { viewportInsets, visibleBox, watchViewport } from '../src/hmz/web/static/viewport.js'

test('viewportInsets reports zero insets when no keyboard occludes the viewport', () => {
  assert.deepEqual(viewportInsets(844, { height: 844, offsetTop: 0 }), {
    top: 0,
    bottom: 0,
    height: 844,
    open: false,
  })
  assert.deepEqual(viewportInsets(844, null), {
    top: 0,
    bottom: 0,
    height: 0,
    open: false,
  })
})

test('viewportInsets computes keyboard bottom inset and vertical offset', () => {
  assert.deepEqual(viewportInsets(844, { height: 520, offsetTop: 0, scale: 1 }), {
    top: 0,
    bottom: 324,
    height: 520,
    open: true,
  })
  assert.deepEqual(viewportInsets(844, { height: 500, offsetTop: 44, scale: 1 }), {
    top: 44,
    bottom: 300,
    height: 500,
    open: true,
  })
  // On iOS Safari the visual viewport can scroll all the way down to a focused composer while open.
  assert.deepEqual(viewportInsets(844, { height: 500, offsetTop: 344, scale: 1 }), {
    top: 344,
    bottom: 0,
    height: 500,
    open: true,
  })
})

test('viewportInsets does not treat pinch zoom as an open keyboard', () => {
  // 2x pinch zoom at the top of an 800px window shrinks visualViewport.height to 400.
  assert.deepEqual(viewportInsets(800, { height: 400, offsetTop: 0, scale: 2 }), {
    top: 0,
    bottom: 0,
    height: 400,
    open: false,
  })
  // Panned while zoomed in also stays clear of keyboard insets.
  assert.deepEqual(viewportInsets(800, { height: 400, offsetTop: 200, scale: 2 }), {
    top: 0,
    bottom: 0,
    height: 400,
    open: false,
  })
  // Opening the keyboard while zoomed shrinks visualViewport further; keyboard handling stays off
  // so the browser scrolls the focused field into view without extra page padding.
  assert.deepEqual(viewportInsets(800, { height: 220, offsetTop: 180, scale: 2 }), {
    top: 0,
    bottom: 0,
    height: 220,
    open: false,
  })
  // Moderate zoom (1.25x) and top rubber-band overscroll at 1x do not trigger keyboard state.
  assert.deepEqual(viewportInsets(800, { height: 640, offsetTop: 0, scale: 1.25 }), {
    top: 0,
    bottom: 0,
    height: 640,
    open: false,
  })
  assert.deepEqual(viewportInsets(844, { height: 844, offsetTop: -30, scale: 1 }), {
    top: 0,
    bottom: 0,
    height: 844,
    open: false,
  })
  // Small browser chrome / toolbar transitions (< 80px) are not an on-screen keyboard.
  assert.deepEqual(viewportInsets(844, { height: 804, offsetTop: 0, scale: 1 }), {
    top: 0,
    bottom: 0,
    height: 804,
    open: false,
  })
})

test('visibleBox falls back to layout viewport and uses visualViewport when available', () => {
  assert.deepEqual(visibleBox({ innerWidth: 390, innerHeight: 844 }), {
    top: 0,
    bottom: 844,
    left: 0,
    right: 390,
    width: 390,
    height: 844,
  })
  assert.deepEqual(
    visibleBox({
      innerWidth: 390,
      innerHeight: 844,
      visualViewport: { width: 390, height: 510, offsetLeft: 0, offsetTop: 24 },
    }),
    { top: 24, bottom: 534, left: 0, right: 390, width: 390, height: 510 },
  )
})

test('watchViewport updates root tokens on visualViewport resize and clears them on close and stop', () => {
  const props = new Map()
  const dataset = {}
  let scrolled = 0
  const active = {
    matches: (sel) => sel.includes('textarea'),
    scrollIntoView: () => {
      scrolled += 1
    },
  }
  const docListeners = new Map()
  const doc = {
    activeElement: active,
    addEventListener: (type, fn) => docListeners.set(type, fn),
    removeEventListener: (type) => docListeners.delete(type),
    documentElement: {
      dataset,
      style: {
        setProperty: (k, v) => props.set(k, v),
        removeProperty: (k) => props.delete(k),
      },
    },
  }
  const vvListeners = new Map()
  const winListeners = new Map()
  const vv = {
    width: 390,
    height: 844,
    offsetTop: 0,
    offsetLeft: 0,
    scale: 1,
    addEventListener: (type, fn) => vvListeners.set(type, fn),
    removeEventListener: (type) => vvListeners.delete(type),
  }
  const scrolledTo = []
  const win = {
    innerWidth: 390,
    innerHeight: 844,
    scrollX: 0,
    scrollY: 0,
    scrollTo: (x, y) => {
      scrolledTo.push([x, y])
      win.scrollX = x
      win.scrollY = y
    },
    visualViewport: vv,
    addEventListener: (type, fn) => winListeners.set(type, fn),
    removeEventListener: (type) => winListeners.delete(type),
  }

  const stop = watchViewport(win, doc)
  assert.equal(props.has('--vv-bottom'), false)
  assert.equal(dataset.keyboard, undefined)

  // Soft keyboard opens and shrinks visualViewport.
  vv.height = 500
  vv.offsetTop = 20
  vvListeners.get('resize')()
  assert.equal(props.get('--vv-top'), '20px')
  assert.equal(props.get('--vv-bottom'), '324px')
  assert.equal(props.get('--vv-height'), '500px')
  assert.equal(dataset.keyboard, 'open')
  assert.equal(scrolled, 1)

  // Soft keyboard closes.
  vv.height = 844
  vv.offsetTop = 0
  vvListeners.get('resize')()
  assert.equal(props.has('--vv-top'), false)
  assert.equal(props.has('--vv-bottom'), false)
  assert.equal(props.has('--vv-height'), false)
  assert.equal(dataset.keyboard, undefined)

  // Pinch zoom shrinks visualViewport.height without opening the keyboard or resetting scroll.
  vv.height = 422
  vv.offsetTop = 0
  vv.scale = 2
  win.scrollX = 120
  vvListeners.get('resize')()
  assert.equal(props.has('--vv-top'), false)
  assert.equal(props.has('--vv-bottom'), false)
  assert.equal(props.has('--vv-height'), false)
  assert.equal(dataset.keyboard, undefined)
  assert.deepEqual(scrolledTo, [])

  // Returning to 1x on orientationchange clears any stale root scroll offset.
  vv.scale = 1
  vv.height = 390
  win.innerHeight = 390
  win.scrollX = 240
  win.scrollY = 12
  winListeners.get('orientationchange')()
  assert.deepEqual(scrolledTo, [[0, 0]])
  assert.equal(win.scrollX, 0)
  assert.equal(win.scrollY, 0)

  // Cleanup removes listeners and tokens.
  win.innerHeight = 844
  vv.height = 480
  vvListeners.get('resize')()
  assert.equal(dataset.keyboard, 'open')
  stop()
  assert.equal(vvListeners.size, 0)
  assert.equal(winListeners.size, 0)
  assert.equal(docListeners.size, 0)
  assert.equal(props.size, 0)
  assert.equal(dataset.keyboard, undefined)
})

test('watchViewport uses clientHeight when larger than innerHeight and re-syncs after focus settle', (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const props = new Map()
  const dataset = {}
  const docListeners = new Map()
  const doc = {
    activeElement: null,
    addEventListener: (type, fn) => docListeners.set(type, fn),
    removeEventListener: (type) => docListeners.delete(type),
    documentElement: {
      clientHeight: 852,
      dataset,
      style: {
        setProperty: (k, v) => props.set(k, v),
        removeProperty: (k) => props.delete(k),
      },
    },
  }
  const vv = {
    width: 393,
    height: 852,
    offsetTop: 0,
    offsetLeft: 0,
    scale: 1,
    addEventListener: () => {},
    removeEventListener: () => {},
  }
  const win = {
    innerWidth: 393,
    innerHeight: 740,
    scrollX: 0,
    scrollY: 0,
    scrollTo: () => {},
    visualViewport: vv,
    addEventListener: () => {},
    removeEventListener: () => {},
  }

  const stop = watchViewport(win, doc)
  assert.equal(dataset.keyboard, undefined)

  // Focus fires before a third-party keyboard finishes resizing visualViewport.
  docListeners.get('focusin')()
  assert.equal(dataset.keyboard, undefined)

  // Keyboard finishes animating before the 250ms settle sync fires, even if innerHeight also shrank.
  win.innerHeight = 420
  vv.height = 420
  t.mock.timers.tick(250)
  assert.equal(dataset.keyboard, 'open')
  assert.equal(props.get('--vv-height'), '420px')
  assert.equal(props.get('--vv-bottom'), '432px')

  // Focus leaves and keyboard closes before settle completes.
  docListeners.get('focusout')()
  win.innerHeight = 740
  vv.height = 852
  t.mock.timers.tick(250)
  assert.equal(dataset.keyboard, undefined)
  assert.equal(props.size, 0)
  stop()
})
