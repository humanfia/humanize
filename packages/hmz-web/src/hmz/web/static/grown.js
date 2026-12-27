// Boxes of text as tall as what is written in them.

/**
 * Makes a box of text as tall as what is written in it, up to `most` pixels.
 *
 * What holds it is held as tall as it is meanwhile: a text is measured in a box made short, and
 * what stands over that would be taller for the moment, which WebKit scrolls back by to where
 * its end then is. Its rows stay as tall as what is in them: a grid stretches them over the
 * height it is held at, and the box would be measured as tall as its row.
 *
 * @param {HTMLTextAreaElement} area
 * @param {number} most
 * @param {number} [beside] What it is given beside its text, in pixels.
 */
export function grown(area, most, beside = 0) {
  const holder = area.parentElement
  if (holder) Object.assign(holder.style, { minHeight: `${holder.offsetHeight}px`, alignContent: 'start' })
  area.style.height = 'auto'
  area.style.height = `${Math.min(area.scrollHeight + beside, most)}px`
  if (holder) Object.assign(holder.style, { minHeight: '', alignContent: '' })
}
