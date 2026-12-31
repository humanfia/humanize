/**
 * What the desktop shell and the page it shows say to one another: the commands the page calls with
 * `invoke` of `window.__TAURI_INTERNALS__`, and the events it hears by `plugin:event|listen`. No
 * other page is granted them. A command that is refused rejects with a sentence, a string. Bytes
 * are in base64.
 */

/** The commands, by name: what each is given and what it answers. */
export interface Commands {
  /**
   * Opens a pipe to the daemon at the end of a route: `unix`, `wsl`, `ssh`, `tcp` or `p2p`, as the
   * machine has it. `secret` is that of a `tcp` or `p2p` route, which is refused without one. The
   * pipe is answered at once, and `pipe_state` tells of it from then on.
   */
  pipe_open(args: { route: string; secret: string | null }): Promise<{ pipe: string }>
  /** Sends bytes down a pipe that is `up`. */
  pipe_send(args: { pipe: string; data: string }): Promise<void>
  /** Answers a pipe that is `asking`: whether to put the programs of the app's release there. */
  pipe_answer(args: { pipe: string; install: boolean }): Promise<void>
  /** Closes a pipe; nothing where it is closed already. */
  pipe_close(args: { pipe: string }): Promise<void>
  /** Posts a notification of the system; `address` is the hash of the page a click on it opens. */
  notify(args: { title: string; body: string; address?: string | null }): Promise<void>
  /** Reads at most 1048576 bytes of a `.hmzepic` that was opened with the app, and of no other file. */
  file_read(args: { path: string; offset: number; length: number }): Promise<{ data: string; eof: boolean }>
}

/** The events, by name, with their payloads. */
export interface Events {
  /** How a pipe stands; `failed` is followed by `pipe_closed`. */
  pipe_state: { pipe: string; state: 'connecting' | 'installing' | 'asking' | 'up' | 'failed'; detail: string }
  /** Bytes from the daemon, in the order they came. */
  pipe_data: { pipe: string; data: string }
  /** The last of a pipe, with why it ended. */
  pipe_closed: { pipe: string; why: string }
}
