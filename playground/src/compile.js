// Compiles a program to wasm. The worker does this normally; the page does it
// where a worker's stack is too small for the compiler (Safari).

import { command } from '@twinkle-lang/twinkle/web'

const SOURCE = '/input/main.tw'
const OUTPUT = '/input/main.wasm'

/** @returns {Promise<{ exitCode: number, stderr: string, wasm?: Uint8Array }>} */
export async function compile(source) {
  const result = await command(['build', SOURCE, '-o', OUTPUT], {
    source,
    env: { NO_COLOR: '1' },
  })
  return { exitCode: result.exitCode, stderr: result.stderr, wasm: result.bytes(OUTPUT) }
}

/** Whether an error means that the stack ran out. Each engine words it differently. */
export function isStackOverflow(e) {
  return /call stack|too much recursion|stack overflow/i.test(e?.message ?? '')
}
