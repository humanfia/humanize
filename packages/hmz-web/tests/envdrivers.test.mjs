// The env drivers as the settings list them: why one cannot be asked is read by starting it,
// which takes a while, and is said in the list as it stands by then -- never the list as it was
// when it was asked.

import './files.mjs'
import assert from 'node:assert/strict'
import { test } from 'node:test'

import { ends, sleep, until } from './helpers.mjs'
import { page } from './page.mjs'

const { body, el } = page()
document.getElementById = (id) => body.querySelector(`[id=${id}]`)

const { draw } = await import('../src/hmz/web/static/views/settings/envdrivers.js')

ends()

const docker = { id: 'docker', name: 'Docker', origin: 'builtin', at: '/hmz', pool: 'none', ready: true, env_mixins: [] }
const toy = { id: 'toy', name: 'Toy cloud', origin: 'user', at: '/toy', pool: 'none', ready: true, env_mixins: [] }

/** The page of the env drivers, over a daemon that starts them no sooner than `starts` is called, in turn. */
async function drawn() {
  const starts = []
  let drivers = [docker]
  const answers = {
    'envdrivers.list': () => ({ env_drivers: drivers }),
    'envdrivers.install': () => ({ said: 'Installed.', env_drivers: (drivers = [docker, toy]) }),
    'envdrivers.remove': () => ({ said: 'Removed.', env_drivers: (drivers = [docker]) }),
    'machines.drivers': () => new Promise((yes) => starts.push((errors = {}) => yes({ env_drivers: [docker, toy].map((one) => ({ id: one.id, error: errors[one.id] || '' })) }))),
  }
  const holder = el('div', {})
  body.replaceChildren(holder)
  draw(holder, new URLSearchParams(), [], { name: 'local', call: async (method) => answers[method]() })
  const listed = () => holder.querySelectorAll('[data-hmz=env-driver]').map((one) => one.dataset.id ?? one.getAttribute('data-id'))
  const pressed = (label, among = holder) => among.querySelectorAll('button').findLast((one) => one.textContent === label).click()
  await until(() => listed().length === 1 && holder.querySelector('[id=env-driver-source]'))
  const installs = async () => {
    holder.querySelector('[id=env-driver-source]').value = '/toy'
    pressed('Install')
    await until(() => listed().length === 2)
  }
  return { holder, starts, listed, pressed, installs, row: (id) => holder.querySelector(`[data-id=${id}]`) }
}

test('a driver installed while the others are started stays in the list', async () => {
  const { starts, listed, installs } = await drawn()
  await installs()
  starts[0]()
  await sleep(5)
  assert.deepEqual(listed(), ['docker', 'toy'])
})

test('a driver removed while it is started does not come back', async () => {
  const { starts, listed, pressed, installs, row } = await drawn()
  await installs()
  pressed('Remove', row('toy'))
  pressed('Remove', row('toy'))
  await until(() => listed().length === 1)
  await until(() => starts.length === 3)
  // What was asked while it was installed is answered last.
  for (const at of [2, 0, 1]) starts[at]()
  await sleep(5)
  assert.deepEqual(listed(), ['docker'])
})

test('a question asked in a row is still asked once the drivers were started', async () => {
  const { starts, listed, pressed, installs, row } = await drawn()
  await installs()
  pressed('Remove', row('toy'))
  assert.ok(row('toy').querySelector('[role=dialog]'))
  starts[1]()
  await sleep(5)
  assert.ok(row('toy').querySelector('[role=dialog]'))
  pressed('Remove', row('toy'))
  await until(() => listed().length === 1)
})

test('why a driver cannot be started is said in its row, by the last answer asked for', async () => {
  const { starts, installs, row } = await drawn()
  await installs()
  starts[1]({ toy: 'no such region' })
  await until(() => row('toy').querySelector('[data-hmz=env-driver-error]'))
  starts[0]()
  await sleep(5)
  assert.equal(row('toy')?.querySelector('[data-hmz=env-driver-error]')?.textContent, 'no such region')
})

test('the form installing one says what a package may run', async () => {
  const { holder } = await drawn()
  const form = holder.querySelector('[data-hmz=install-env-driver]')
  assert.equal(
    form.querySelector('[data-hmz=install-runs]')?.textContent,
    'A package may run a command of its own as it is installed or updated, with all your rights and outside the sandbox. Install only what you trust.',
  )
})
