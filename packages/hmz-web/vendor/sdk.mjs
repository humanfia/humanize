// Copies the modules of `@humanfia/hmz-sdk`, which the page reaches its daemons through, into
// ../src/hmz/web/static/hmz-sdk as they are, a browser loading them so. They are beside
// static/vendor and not in it, as the server lets the frame of a flow's face import what is
// there. build.mjs does this with the rest; `node vendor/sdk.mjs` does it alone, and needs
// nothing installed.

import { cpSync, rmSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const from = fileURLToPath(new URL('../../hmz-sdk-javascript/src/', import.meta.url));
const to = fileURLToPath(new URL('../src/hmz/web/static/hmz-sdk/', import.meta.url));

rmSync(to, { recursive: true, force: true });
cpSync(from, to, { recursive: true });
console.log('hmz-sdk: copied');
