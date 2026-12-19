// hmz's own harness drivers, as the daemon says them in `harnessdrivers.list`: each its `id`,
// `name` and `aliases`, read off the `hmz.toml` of each under hmz/src/hmz/harnessdrivers/builtin/,
// which is where the page learns a harness's product name from. Imported by a test that draws a
// harness by name, so that it names them as a page that has heard from its daemon does.

import { existsSync, readdirSync, readFileSync } from 'node:fs'

import { learnHarnesses } from '../static/names.js'

const BUILTIN = [
  new URL('../../hmz-daemon/src/hmz/harnessdrivers/builtin/', import.meta.url),
  new URL('../../hmz-core/src/hmz/harnessdrivers/builtin/', import.meta.url),
  new URL('../../../hmz/src/hmz/harnessdrivers/builtin/', import.meta.url),
].find((url) => existsSync(url))

/** One string a line of an `hmz.toml` sets at the top of its table, as `key = "value"`. */
const said = (toml, key) => toml.match(new RegExp(`^${key} = "([^"]*)"`, 'm'))?.[1] ?? ''

/** What `harnessdrivers.list` answers of each of hmz's own: its id, the product and its aliases. */
export const BUILTIN_DRIVERS = readdirSync(BUILTIN, { withFileTypes: true })
  .filter((one) => one.isDirectory() && !one.name.startsWith('_'))
  .map((one) => readFileSync(new URL(`${one.name}/hmz.toml`, BUILTIN), 'utf8'))
  .map((toml) => ({
    id: said(toml, 'id'),
    name: said(toml, 'name'),
    aliases: [...(toml.match(/^aliases = \[([^\]]*)\]/m)?.[1] ?? '').matchAll(/"([^"]+)"/g)].map((m) => m[1]),
  }))

learnHarnesses(BUILTIN_DRIVERS)
