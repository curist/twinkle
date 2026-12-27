// Web Worker — runs Twinkle in the browser via the published compiler's
// browser entry (@twinkle-lang/twinkle/web). The package self-loads its wasm
// and provides the in-memory filesystem, so this worker only deals with what is
// genuinely playground-specific: the canvas/http/timer externs and piping
// stdout/stderr back to the UI.
//
// Externs are passed through the runtime's `imports` option (module → fn, or
// `{ fn, args }` when an arg needs an explicit marshal hint). No globalThis.
//
// Receives: { type: 'fmt', id, code }
//           { type: 'run', code, offscreenCanvas? }  compile, then execute
//           { type: 'execute', wasm, offscreenCanvas? }  a program the page compiled; without a
//             canvas it draws on the one of the 'run' that led to 'compile_on_page'
// Posts:    { type: 'ready' | 'status' | 'stdout' | 'stderr' | 'notice' | 'done' | 'formatted' | 'fmt_failed', ... }
//           { type: 'compile_on_page' }  the compiler ran out of stack here
//           { type: 'runtime_error', message }  the program failed
//           { type: 'error', message }  the playground failed; this worker may not be usable any more

import { command, load } from '@twinkle-lang/twinkle/web'
import { createMemoryHost, runWasmBytesAsync } from '@twinkle-lang/twinkle/runtime.mjs'
import { compile, isStackOverflow } from './compile.js'

// ---------------------------------------------------------------------------
// Externs
// ---------------------------------------------------------------------------

const timer = {
  // ms arrives as a BigInt (Twinkle Int is i64); setTimeout needs a Number.
  sleep_ms: (ms) => new Promise((resolve) => setTimeout(resolve, Number(ms) > 0 ? Number(ms) : 0)),
}

const http = {
  fetch: async (url) => {
    const r = await fetch(url)
    if (!r.ok) throw new Error(`HTTP ${r.status}: ${r.statusText}`)
    return r.text()
  },
  fetch_bytes: async (url) => {
    const r = await fetch(url)
    if (!r.ok) throw new Error(`HTTP ${r.status}: ${r.statusText}`)
    return new Uint8Array(await r.arrayBuffer())
  },
}

// Plain functions — the compiler-emitted twinkle.externs section tells the
// runtime which args are the 2D-context externref (passed through raw) vs
// strings vs numbers, so no per-arg marshal spec is needed here.
function canvasImports(offscreen) {
  const ctx = offscreen.getContext('2d')
  return {
    get_context: () => ctx ?? null,
    get_width: () => offscreen.width,
    get_height: () => offscreen.height,
    set_fill_style: (c, color) => { c.fillStyle = color },
    fill_rect: (c, x, y, w, h) => c.fillRect(x, y, w, h),
    clear_rect: (c, x, y, w, h) => c.clearRect(x, y, w, h),
    set_stroke_style: (c, color) => { c.strokeStyle = color },
    stroke_rect: (c, x, y, w, h) => c.strokeRect(x, y, w, h),
    begin_path: (c) => c.beginPath(),
    close_path: (c) => c.closePath(),
    move_to: (c, x, y) => c.moveTo(x, y),
    line_to: (c, x, y) => c.lineTo(x, y),
    arc: (c, x, y, r, s, e) => c.arc(x, y, r, s, e),
    fill: (c) => c.fill(),
    stroke: (c) => c.stroke(),
    set_line_width: (c, w) => { c.lineWidth = w },
    set_global_alpha: (c, a) => { c.globalAlpha = a },
    set_font: (c, font) => { c.font = font },
    fill_text: (c, text, x, y) => c.fillText(text, x, y),
  }
}

// ---------------------------------------------------------------------------
// stdout / stderr streams over postMessage
// ---------------------------------------------------------------------------

// A program that prints in an endless loop never lets this thread rest, so the
// page can only keep up if the amount per run is limited. Output is posted at
// once, never held back: a program may print something and then loop silently.
const MAX_CHARS = 500_000
const MAX_WRITES = 20_000

function makeOutput() {
  let chars = 0
  let writes = 0
  let truncated = false
  let lastStderr = ''

  function post(type, text) {
    if (truncated || !text) return
    chars += text.length
    writes += 1
    if (chars > MAX_CHARS || writes > MAX_WRITES) {
      truncated = true
      self.postMessage({ type: 'notice', text: '\n[output truncated: the program printed too much]\n' })
      return
    }
    self.postMessage({ type, text })
  }

  function stream(type) {
    // Stream-decode so a multi-byte UTF-8 sequence split across byte writes is
    // not corrupted. String chunks (print/println) pass through directly.
    const dec = new TextDecoder()
    return {
      write(chunk) {
        const text = typeof chunk === 'string' ? chunk : dec.decode(chunk, { stream: true })
        if (type === 'stderr') lastStderr = text
        post(type, text)
        return true
      },
    }
  }

  return {
    stdout: stream('stdout'),
    stderr: stream('stderr'),
    // The runtime prints the message of `error(...)` before it stops the program.
    alreadyPrinted: (message) => !truncated && lastStderr === message + '\n',
  }
}

// ---------------------------------------------------------------------------
// Message handler
// ---------------------------------------------------------------------------

self.postMessage({ type: 'ready' })
// Warm the compiler wasm cache so the first run is snappy. A failure shows up
// again, and is reported, when something needs the compiler.
load().catch(() => {})

async function format(id, code) {
  self.postMessage({ type: 'status', text: 'Formatting…' })
  const result = await command(['fmt', '/input/main.tw'], {
    source: code,
    env: { NO_COLOR: '1' },
  })
  if (result.exitCode === 0) {
    self.postMessage({ type: 'formatted', id, code: result.text('/input/main.tw') ?? code })
  } else {
    self.postMessage({ type: 'fmt_failed', id, stderr: result.stderr, stdout: result.stdout })
  }
}

// Kept here and not sent back to the page: a canvas should change hands once.
let waitingCanvas

async function compileAndExecute(code, offscreenCanvas) {
  self.postMessage({ type: 'status', text: 'Compiling…' })
  let compiled
  try {
    compiled = await compile(code)
  } catch (e) {
    if (!isStackOverflow(e)) throw e
    waitingCanvas = offscreenCanvas
    self.postMessage({ type: 'compile_on_page' })
    return
  }
  if (compiled.stderr) self.postMessage({ type: 'stderr', text: compiled.stderr })
  if (compiled.exitCode !== 0) {
    self.postMessage({ type: 'done', exitCode: compiled.exitCode })
    return
  }
  await execute(compiled.wasm, offscreenCanvas)
}

async function execute(wasm, offscreenCanvas) {
  const imports = { timer, http }
  if (offscreenCanvas) imports.canvas = canvasImports(offscreenCanvas)
  const { stdout, stderr, alreadyPrinted } = makeOutput()

  self.postMessage({ type: 'status', text: 'Running…' })
  try {
    const exitCode = await runWasmBytesAsync(wasm, {
      programPath: '/input/main.wasm',
      guestArgs: [],
      cwd: '/',
      env: { NO_COLOR: '1' },
      stdout,
      stderr,
      host: createMemoryHost(),
      imports,
    })
    self.postMessage({ type: 'done', exitCode })
  } catch (e) {
    // Safari adds the JavaScript expression that was running to the message.
    const message = e?.twinkleMessage ?? (e?.message ?? String(e)).replace(/ \(evaluating '.*'\)$/s, '')
    if (isStackOverflow(e)) {
      self.postMessage({ type: 'runtime_error', message: 'the program recursed too deeply for this browser' })
    } else {
      self.postMessage({ type: 'runtime_error', message: alreadyPrinted(message) ? '' : message })
    }
  }
}

self.onmessage = async (event) => {
  const { type, code, id, wasm, offscreenCanvas } = event.data
  try {
    if (type === 'fmt') await format(id, code)
    else if (type === 'run') await compileAndExecute(code, offscreenCanvas)
    else if (type === 'execute') {
      const canvas = offscreenCanvas ?? waitingCanvas
      waitingCanvas = undefined
      await execute(wasm, canvas)
    }
  } catch (e) {
    self.postMessage({ type: 'error', message: e?.message ?? String(e) })
  }
}
