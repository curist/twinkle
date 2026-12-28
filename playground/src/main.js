import { CodeJar } from 'codejar'
import { Parser, Language, Query } from 'web-tree-sitter'
import highlightsScm from 'tree-sitter-twinkle/queries/highlights.scm?raw'
import treeSitterWasmUrl from 'web-tree-sitter/tree-sitter.wasm?url'
import grammarWasmUrl from 'tree-sitter-twinkle/tree-sitter-twinkle.wasm?url'
import { mapOffset } from './caret.js'

// __TWINKLE_COMPILER_VERSION__ is injected by vite.config (define); logging it on
// load lets you confirm which @twinkle-lang/twinkle the deployed site is running.
console.log(
  `%c✨ Twinkle%c playground %c@twinkle-lang/twinkle@${__TWINKLE_COMPILER_VERSION__} `,
  'color:#0d1117;background:#d2a8ff;padding:3px 8px;border-radius:6px 0 0 6px;font-weight:700',
  'color:#8b949e;background:#21262d;padding:3px 4px',
  'color:#56d364;background:#21262d;padding:3px 8px;border-radius:0 6px 6px 0;font-weight:600',
)

document.getElementById('compiler-version').textContent = `v${__TWINKLE_COMPILER_VERSION__}`

// ---------------------------------------------------------------------------
// Examples — bundled at build time from ./examples/<name>.tw
// ---------------------------------------------------------------------------
// import.meta.glob inlines every example's source into the bundle (eager +
// ?raw), so switching examples needs no network fetch. The `<select>` options
// are generated from EXAMPLES below rather than hand-written in index.html, so
// the list stays in one place.
const exampleSources = import.meta.glob('./examples/*.tw', {
  query: '?raw',
  import: 'default',
  eager: true,
})

// Key each source by bare name (fizzbuzz, http_fetch, …).
const exampleCode = new Map(
  Object.entries(exampleSources).map(([path, src]) => [
    path.slice(path.lastIndexOf('/') + 1, -'.tw'.length),
    src,
  ]),
)

// Curated order + display labels for the dropdown. Only names listed here are
// shown; any listed name must have a matching src/examples/<name>.tw file.
const EXAMPLES = [
  ['twinkle', 'Twinkle'],
  ['galaxy', 'Galaxy'],
  ['aurora', 'Aurora'],
  ['fizzbuzz', 'FizzBuzz'],
  ['primes', 'Primes'],
  ['closures', 'Closures'],
  ['word_count', 'Word Count'],
  ['todo', 'Todo List'],
  ['bst', 'Binary Search Tree'],
  ['caesar', 'Caesar Cipher'],
  ['extern_ffi', 'Extern FFI'],
  ['benchmark', 'Benchmark'],
  ['concurrency', 'Concurrency'],
  ['async_timer', 'Async Timer'],
  ['http_fetch', 'HTTP Fetch'],
]

function loadExample(name) {
  return exampleCode.get(name) ?? ''
}

// ---------------------------------------------------------------------------
// Syntax highlighting
// ---------------------------------------------------------------------------

// Maps tree-sitter capture names (no @) to CSS classes defined in index.html
const CAPTURE_CLASSES = {
  'keyword': 'hl-keyword',
  'keyword.function': 'hl-keyword',
  'keyword.type': 'hl-keyword',
  'keyword.control': 'hl-keyword',
  'keyword.return': 'hl-keyword',
  'keyword.modifier': 'hl-keyword',
  'keyword.import': 'hl-keyword',
  'keyword.operator': 'hl-keyword',
  'keyword.exception': 'hl-keyword',
  'operator': 'hl-operator',
  'string': 'hl-string',
  'string.escape': 'hl-str-esc',
  'character': 'hl-string',
  'comment': 'hl-comment',
  'number': 'hl-number',
  'number.float': 'hl-number',
  'boolean': 'hl-number',
  'type': 'hl-type',
  'type.builtin': 'hl-type',
  'type.definition': 'hl-type',
  'type.parameter': 'hl-param',
  'function': 'hl-function',
  'function.call': 'hl-function',
  'function.method.call': 'hl-function',
  'constructor': 'hl-ctor',
  'variable.parameter': 'hl-param',
  'property': 'hl-prop',
  'module': 'hl-module',
  'punctuation.bracket': 'hl-punct',
  'punctuation.delimiter': 'hl-punct',
  'punctuation.special': 'hl-punct-sp',
  'error': 'hl-error',
}

// Paint capture classes onto a character array, then build an HTML string.
// Captures are applied in document order; later captures override earlier ones
// (tree-sitter returns child nodes after parents, so specificity works out).
function buildHighlightedHTML(source, captures) {
  const classes = new Array(source.length).fill(null)
  for (const { name, node } of captures) {
    const cls = CAPTURE_CLASSES[name]
    if (!cls) continue
    for (let i = node.startIndex; i < node.endIndex && i < source.length; i++) {
      classes[i] = cls
    }
  }

  let html = ''
  let i = 0
  while (i < source.length) {
    const cls = classes[i]
    let j = i + 1
    while (j < source.length && classes[j] === cls) j++
    const chunk = source.slice(i, j)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
    html += cls ? `<span class="${cls}">${chunk}</span>` : chunk
    i = j
  }
  return html
}

// Stateful tree-sitter handles; null until async init completes
let tsParser = null
let tsQuery = null

function updateLineNumbers() {
  const count = (editorEl.textContent ?? '').split('\n').length
  lineNumbers.textContent = Array.from({ length: count }, (_, i) => i + 1).join('\n')
}

function highlight(el) {
  updateLineNumbers()
  if (!tsParser || !tsQuery) return
  const src = el.textContent ?? ''
  const tree = tsParser.parse(src)
  try {
    el.innerHTML = buildHighlightedHTML(src, tsQuery.captures(tree.rootNode))
  } finally {
    tree.delete() // wasm memory, which the garbage collector does not free
  }
}

async function initTreeSitter() {
  await Parser.init({ locateFile: () => treeSitterWasmUrl })
  const lang = await Language.load(grammarWasmUrl)
  tsParser = new Parser()
  tsParser.setLanguage(lang)
  tsQuery = new Query(lang, highlightsScm)
  // Re-highlight the content that's already in the editor
  replaceSource(jar.toString())
}

// ---------------------------------------------------------------------------
// UI
// ---------------------------------------------------------------------------
const editorEl = document.getElementById('editor')
const lineNumbers = document.getElementById('line-numbers')
const output = document.getElementById('output')
const runBtn = document.getElementById('run-btn')
const status = document.getElementById('status')
const examples = document.getElementById('examples')
const divider = document.getElementById('divider')

// CodeJar replaces the div with a contenteditable code editor.
// It calls highlight() after every change; Tab inserts two spaces.
const jar = CodeJar(editorEl, highlight, { tab: '  ' })

// CodeJar sets inline styles that wrap long lines. The line numbers count lines
// of source, so they only match an editor that scrolls sideways instead.
editorEl.style.whiteSpace = 'pre'
editorEl.style.overflowWrap = 'normal'

// Replace the source with another version of it, a formatted or a highlighted one, and keep
// the caret at the same piece of code.
function replaceSource(code) {
  const old = jar.toString()
  // Setting a selection would pull the focus back into the editor.
  const caret = document.activeElement === editorEl ? jar.save() : null
  jar.updateCode(code)
  if (caret) {
    jar.restore({
      ...caret,
      start: mapOffset(old, code, caret.start),
      end: mapOffset(old, code, caret.end),
    })
  }
}

function selectedExampleFromUrl() {
  const params = new URLSearchParams(window.location.search)
  const requested = params.get('example')
  if (!requested) return examples.value
  return [...examples.options].some(option => option.value === requested)
    ? requested
    : examples.value
}

function updateExampleUrl(name) {
  const url = new URL(window.location)
  url.searchParams.set('example', name)
  history.replaceState(null, '', url)
}

// Populate the dropdown from EXAMPLES (single source of truth for the list).
for (const [name, label] of EXAMPLES) {
  const option = document.createElement('option')
  option.value = name
  option.textContent = label
  examples.appendChild(option)
}

const initialExample = selectedExampleFromUrl()
examples.value = initialExample
jar.updateCode(loadExample(initialExample))

// Sync line number scroll with editor
editorEl.addEventListener('scroll', () => { lineNumbers.scrollTop = editorEl.scrollTop })

// iOS Safari: reset stuck scroll when keyboard dismisses, and format when the
// editor loses focus. Clicking Run skips this blur formatter because Run formats
// first and then executes the formatted source.
editorEl.addEventListener('blur', (e) => {
  window.scrollTo(0, 0)
  const nextFocus = e.relatedTarget
  setTimeout(() => {
    if (!running && document.activeElement !== runBtn && nextFocus !== runBtn) formatEditor()
  }, 0)
})

// Kick off tree-sitter load in the background; editor works without it
initTreeSitter().catch(e => console.warn('tree-sitter unavailable:', e.message))

examples.addEventListener('change', async () => {
  if (running) stop()
  clearOutput()
  status.textContent = 'Ready'
  updateExampleUrl(examples.value)
  const code = loadExample(examples.value)
  if (code) jar.updateCode(code)
})

// Text waits here until the next frame, so that a program which prints a lot
// causes one layout per frame and not one per line.
let pendingOutput = []
let outputFrame = 0

function appendOutput(cls, text) {
  const last = pendingOutput.at(-1)
  if (last?.cls === cls) last.texts.push(text)
  else pendingOutput.push({ cls, texts: [text] })
  if (!outputFrame) outputFrame = requestAnimationFrame(flushOutput)
}

function flushOutput() {
  outputFrame = 0
  const fragment = document.createDocumentFragment()
  for (const { cls, texts } of pendingOutput) {
    const span = document.createElement('span')
    span.className = cls
    span.textContent = texts.join('')
    fragment.appendChild(span)
  }
  pendingOutput = []
  output.appendChild(fragment)
  output.scrollTop = output.scrollHeight
}

function clearOutput() {
  cancelAnimationFrame(outputFrame)
  outputFrame = 0
  pendingOutput = []
  output.replaceChildren()
}

// These run before CodeJar's own key handling, which skips an event whose
// default is prevented. Otherwise it inserts a line break first.
let tabLeavesEditor = false
editorEl.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
    e.preventDefault()
    run()
    return
  }
  // Tab indents, so after Escape it moves the focus on, for use by keyboard.
  if (e.key === 'Tab' && tabLeavesEditor) e.stopImmediatePropagation()
  else if (e.key !== 'Shift') tabLeavesEditor = e.key === 'Escape'
}, { capture: true })
editorEl.addEventListener('focus', () => { tabLeavesEditor = false })

// ---------------------------------------------------------------------------
// Divider drag
// ---------------------------------------------------------------------------
let dragging = false
const isVertical = () => window.matchMedia('(max-width: 640px)').matches

function onDragStart(e) {
  dragging = true
  divider.classList.add('dragging')
  e.preventDefault()
}
function onDragMove(clientX, clientY) {
  if (!dragging) return
  const workspace = document.querySelector('.workspace')
  const rect = workspace.getBoundingClientRect()
  const editorPane = document.getElementById('editor-pane')
  const outputPane = document.getElementById('output-pane')
  if (isVertical()) {
    const ratio = (clientY - rect.top) / rect.height
    const pct = Math.min(Math.max(ratio * 100, 20), 80)
    editorPane.style.flex = 'none'
    editorPane.style.width = ''
    editorPane.style.height = pct + '%'
    outputPane.style.flex = '1'
  } else {
    const ratio = (clientX - rect.left) / rect.width
    const pct = Math.min(Math.max(ratio * 100, 20), 80)
    editorPane.style.flex = 'none'
    editorPane.style.height = ''
    editorPane.style.width = pct + '%'
    outputPane.style.flex = '1'
  }
}
function onDragEnd() {
  if (dragging) { dragging = false; divider.classList.remove('dragging') }
}

divider.addEventListener('mousedown', onDragStart)
document.addEventListener('mousemove', (e) => onDragMove(e.clientX, e.clientY))
document.addEventListener('mouseup', onDragEnd)

divider.addEventListener('touchstart', (e) => { onDragStart(e); }, { passive: false })
document.addEventListener('touchmove', (e) => {
  if (!dragging) return
  const t = e.touches[0]
  onDragMove(t.clientX, t.clientY)
}, { passive: true })
document.addEventListener('touchend', onDragEnd)

// ---------------------------------------------------------------------------
// Worker
// ---------------------------------------------------------------------------
let worker = null
let workerReady = null
let workerFailed = false
let running = false
let formatSeq = 0
let pendingFormat = null
let compileOnPage = false

function initWorker() {
  workerFailed = false
  worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' })
  let ready, failed
  workerReady = new Promise((resolve, reject) => { ready = resolve; failed = reject })
  workerReady.catch(() => {}) // whoever awaits it reports it

  worker.onmessage = (e) => {
    const { type, text, exitCode, message, id, code, stderr, stdout } = e.data
    switch (type) {
      case 'ready':
        ready()
        break
      case 'status':
        status.textContent = text
        break
      case 'stdout':
        appendOutput('out-stdout', text)
        break
      case 'stderr':
        appendOutput('out-stderr', text)
        break
      case 'notice':
        appendOutput('out-meta', text)
        break
      case 'done':
        finishRun(exitCode)
        break
      case 'compile_on_page':
        compileOnPage = true // it would run out of stack again next time
        compileOnPageAndExecute()
        break
      case 'formatted':
        if (pendingFormat?.id === id) {
          const pending = pendingFormat
          pendingFormat = null
          if (pending.apply && code !== pending.code && jar.toString() === pending.code) replaceSource(code)
          status.textContent = pending.quiet ? status.textContent : 'Formatted'
          pending.resolve({ ok: true, code: code ?? pending.code })
        }
        break
      case 'fmt_failed':
        if (pendingFormat?.id === id) {
          const pending = pendingFormat
          pendingFormat = null
          if (!pending.quiet) status.textContent = (stderr || stdout) ? 'Format failed' : 'Ready'
          pending.resolve({ ok: false, code: pending.code, stderr, stdout })
        }
        break
      case 'runtime_error':
        setRunning(false)
        appendOutput('out-error', `\nRuntime error: ${message}\n`)
        status.textContent = 'Runtime error'
        break
      case 'error':
        failRun(message)
        break
    }
  }

  worker.onerror = (e) => {
    const message = e.message || 'the playground could not be loaded'
    failed(new Error(message))
    failRun(message)
  }
}

initWorker()

function setRunning(r) {
  running = r
  runBtn.textContent = running ? '⏹ Stop' : '▶ Run'
}

function finishRun(exitCode) {
  setRunning(false)
  if (exitCode !== 0) appendOutput('out-meta', `\n[exit code ${exitCode}]`)
  status.textContent = `Done (exit ${exitCode})`
}

// The playground itself failed, for example because a download did. The worker
// keeps a failed download, so the next run starts a new one.
function failRun(message) {
  workerFailed = true
  const wasRunning = running
  setRunning(false)
  if (pendingFormat) pendingFormat.resolve({ ok: false, code: pendingFormat.code })
  pendingFormat = null
  // Without a run there is nobody to tell; the next one starts afresh.
  if (!wasRunning) {
    status.textContent = 'Ready'
    return
  }
  appendOutput('out-error', `\nThe playground failed: ${message}\nRun again to retry. If that does not help, reload the page.`)
  status.textContent = 'Error'
}

function restartWorker() {
  worker.onmessage = null // a message may still be on its way
  worker.onerror = null
  worker.terminate()
  initWorker()
}

function stop() {
  restartWorker()
  setRunning(false)
  if (pendingFormat) pendingFormat.resolve({ ok: false, code: pendingFormat.code })
  pendingFormat = null
  status.textContent = 'Stopped'
}

async function formatEditor({ apply = true, quiet = false } = {}) {
  if (workerFailed) restartWorker()
  try {
    await workerReady
  } catch {
    return { ok: false, code: jar.toString() }
  }
  const code = jar.toString()
  const id = ++formatSeq
  if (pendingFormat) pendingFormat.resolve({ ok: false, code: pendingFormat.code })
  const result = new Promise((resolve) => {
    pendingFormat = { id, code, apply, quiet, resolve }
  })
  worker.postMessage({ type: 'fmt', id, code })
  return result
}

// Set for the length of a run, so that a run which was stopped while it waited
// does not go on when another one has started.
let runSeq = 0

// A module with one empty struct type.
const hasWasmGc = globalThis.WebAssembly?.validate(
  new Uint8Array([0, 0x61, 0x73, 0x6d, 1, 0, 0, 0, 1, 3, 1, 0x5f, 0]),
) ?? false
let runningCode = ''

async function run() {
  if (running) { stop(); return }

  const seq = ++runSeq
  clearOutput()
  if (!hasWasmGc) {
    appendOutput('out-error', 'This browser cannot run Twinkle: it has no WebAssembly garbage collection. A current version of Chrome, Edge, Firefox or Safari does.')
    status.textContent = 'Not supported'
    return
  }
  setRunning(true)
  status.textContent = 'Formatting…'

  const formatted = await formatEditor({ apply: true, quiet: true })
  if (!running || seq !== runSeq) return
  runningCode = formatted.ok ? formatted.code : jar.toString()
  status.textContent = 'Starting…'

  const needsCanvas = /extern\s+\w+\s+type\s+\w*Canvas\w*|extern\s+canvas\b/.test(runningCode)
  const offscreenCanvas = needsCanvas ? addCanvas() : undefined

  if (compileOnPage) await compileOnPageAndExecute(offscreenCanvas)
  else worker.postMessage({ type: 'run', code: runningCode, offscreenCanvas }, offscreenCanvas ? [offscreenCanvas] : [])
}

function addCanvas() {
  const canvas = document.createElement('canvas')
  const dpr = window.devicePixelRatio || 1
  // Measure the content area of #output (excludes its own padding)
  const style = getComputedStyle(output)
  const w = output.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
  const h = output.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom)
  canvas.width = Math.round(w * dpr)
  canvas.height = Math.round(h * dpr)
  canvas.style.cssText = `display:block; width:${w}px; height:${h}px;`
  output.appendChild(canvas)
  return canvas.transferControlToOffscreen()
}

// The page has more stack than a worker in Safari, too little of which stops
// the compiler there. The page does not respond while it compiles, and the
// program itself still runs in the worker, where Stop can end it.
async function compileOnPageAndExecute(offscreenCanvas) {
  const seq = runSeq
  const stopped = () => !running || seq !== runSeq
  status.textContent = 'Compiling…'
  await new Promise((resolve) => setTimeout(resolve, 30)) // let the status appear
  if (stopped()) return

  let compiled
  try {
    const { compile } = await import('./compile.js')
    compiled = await compile(runningCode)
  } catch (e) {
    if (!stopped()) failRun(e?.message ?? String(e))
    return
  }
  if (stopped()) return
  if (compiled.stderr) appendOutput('out-stderr', compiled.stderr)
  if (compiled.exitCode !== 0) {
    finishRun(compiled.exitCode)
    return
  }
  worker.postMessage({ type: 'execute', code: runningCode, wasm: compiled.wasm, offscreenCanvas }, offscreenCanvas ? [offscreenCanvas] : [])
}

runBtn.addEventListener('click', run)
