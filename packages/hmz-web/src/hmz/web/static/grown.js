// Boxes of text as tall as what is written in them.

/**
 * Makes a box of text as tall as what is written in it, up to `most` pixels.
 *
 * What holds it is held as tall as it is meanwhile: a text is measured in a box made short, and
 * what stands over that would be taller for the moment, which WebKit scrolls back by to where
 * its end then is.
 *
 * @param {HTMLTextAreaElement} area
 * @param {number} most
 * @param {number} [beside] What it is given beside its text, in pixels.
 */
export function grown(area, most, beside = 0) {
  const holder = area.parentElement
  if (holder) holder.style.minHeight = `${holder.offsetHeight}px`
  area.style.height = 'auto'
  area.style.height = `${Math.min(area.scrollHeight + beside, most)}px`
  if (holder) holder.style.minHeight = ''
}
