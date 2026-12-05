// The flow a new epic runs, on a picker under its box, picked from a menu over it (Section 3.8.4
// of protocol/web/web.md).

import { chipNamed } from './desk.js'
import { fill, h, icon } from './dom.js'
import { pieces, t } from './i18n.js'
import { enter, menu } from './shell.js'

/**
 * @param {object} made
 * @param {(close: () => void) => Node[]} made.rows What its menu holds, made as it opens.
 * @param {boolean} [made.up] Whether its menu opens over it, as under a box.
 * @returns {{node: HTMLElement, button: HTMLButtonElement, set: (flow: string) => void, again: () => void}}
 *   `set` names the flow picked, '' for none; `again` makes its menu anew where it is open, once
 *   what it offers has been read.
 */
export function flowPicker({ rows, up = true }) {
  // Says what it picks as well as what is picked, `Flow: goal`, so that it is read as the choice of a
  // flow: `Flow` in every language, as the picker is named in Chinese too.
  const said = h('b', { 'data-part': 'flow' })
  const value = h('span', { class: 'chip-value' })
  fill(value, pieces('{what}: {value}', { what: h('span', { class: 'chip-part', 'data-part': 'what' }, t('Flow@@picker')), value: said }))
  const button = h('button', { class: 'chip-btn desk-chip flow-picker-btn', type: 'button', 'data-hmz': 'flow' }, icon('epic'), value, icon('down'))
  const node = h('div', { class: 'menu-holder' }, button)
  const close = menu(button, rows, { up, label: t('Flow@@picker') })
  const set = (flow) => {
    said.textContent = flow || t('None')
    button.dataset.flow = flow
    button.setAttribute('aria-label', chipNamed(t('Flow@@picker'), flow || t('None')))
  }
  set('')
  /** Makes the menu open anew, in its place, the focus kept in it where it was there. */
  function again() {
    const open = node.querySelector('[role=menu]')
    if (!open) return
    const inside = open.contains(document.activeElement)
    fill(open, rows(close))
    if (inside) enter(open, true)
  }
  return { node, button, set, again }
}
