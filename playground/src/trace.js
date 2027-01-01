// Describes an error that stopped a program, with the place in its source where
// the browser says enough to find it.

import { createMemoryHost, loadLibBytes } from '@twinkle-lang/twinkle/runtime.mjs'
import rendererUrl from 'twinkle-renderer.wasm?url'
import { isStackOverflow } from './compile.js'

const SOURCE_ROOT = '/input'

// The renderer reads stacks as V8 writes them. Firefox has the same facts in
// another form: `name@<url>:wasm-function[3]:0x1f`.
export function toV8Stack(stack) {
  if (/^\s*at .*wasm-function\[/m.test(stack)) return stack
  const lines = stack.split('\n').map((line) => {
    const m = /^(.*)@.*:wasm-function\[(\d+)\]:(0x[0-9a-f]+)$/.exec(line)
    return m ? `    at ${m[1]} (wasm://wasm/program:wasm-function[${m[2]}]:${m[3]})` : '    at host'
  })
  return ['Error', ...lines].join('\n')
}

// Safari only gives the names of functions, as the compiler wrote them.
export function functionNames(stack) {
  // `user__$<module>::<name>`, and then `.fn2` for a function without a name or `<Int>` for a copy.
  return [...stack.matchAll(/^user__\$\S*?::(\$?\w+)(\.fn\d+)?(?:[.<]\S*)?@/gm)]
    .map(([, name, unnamed]) => (unnamed ? '<closure>' : name === '$init' ? '<script>' : name))
    .filter((name) => name !== 'error')
}

let rendererBytes

function loadRenderer() {
  rendererBytes ??= fetch(rendererUrl).then(async (r) => {
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    return new Uint8Array(await r.arrayBuffer())
  })
  rendererBytes.catch(() => { rendererBytes = undefined })
  return rendererBytes
}

async function renderTrace(message, stack, code, wasm) {
  const host = createMemoryHost()
  host.writeBytes(`${SOURCE_ROOT}/main.tw`, new TextEncoder().encode(code))
  const silent = { write: () => true }
  const renderer = await loadLibBytes(await loadRenderer(), {
    programPath: 'renderer.wasm',
    guestArgs: [],
    cwd: '/',
    env: { NO_COLOR: '1' },
    stdout: silent,
    stderr: silent,
    host,
    imports: {},
  })
  return renderer.render_runtime_trace(wasm, toV8Stack(stack), message, SOURCE_ROOT)
}

/** @param {{ message: string, stack: string }} info */
export async function describeRuntimeError(info, code, wasm) {
  if (isStackOverflow(info)) return 'the program recursed too deeply for this browser'
  // Safari adds the JavaScript expression that was running to the message.
  const message = info.message.replace(/ \(evaluating '.*'\)$/s, '')
  if (/wasm-function\[\d+\]:0x/.test(info.stack)) {
    try {
      const trace = await renderTrace(message, info.stack, code, wasm)
      return trace.replace(/^error: /, '').trimEnd()
    } catch (e) {
      console.warn('no trace for this error:', e)
    }
  }
  return [message, ...functionNames(info.stack).map((name) => `  at ${name}`)].join('\n')
}
