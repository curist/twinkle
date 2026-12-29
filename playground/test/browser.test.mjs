// Runs the built playground (dist/) in real browsers. A browser that starts to
// lack stack for the compiler, as Safari did, fails here and not on the live site.

import { after, before, describe, test } from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import * as playwright from 'playwright'
import { preview } from 'vite'

const root = fileURLToPath(new URL('..', import.meta.url))
const browsers = (process.env.BROWSERS ?? 'chromium,firefox,webkit').split(',')
const TIMEOUT = 30_000

// The animations do not end on their own.
const animations = ['twinkle', 'galaxy', 'aurora']
const examples = readdirSync(`${root}/src/examples`)
  .map((file) => file.replace(/\.tw$/, ''))
  .filter((name) => ![...animations, 'http_fetch'].includes(name)) // needs the network

let server, url
before(async () => {
  server = await preview({ root, logLevel: 'error', preview: { port: 0, host: '127.0.0.1' } })
  url = `http://127.0.0.1:${server.httpServer.address().port}/`
})
after(() => server?.close())

for (const name of browsers) {
  describe(name, { concurrency: 3 }, () => {
    let browser
    before(async () => { browser = await playwright[name].launch() })
    after(() => browser?.close())

    async function withPage(query, body, prepare) {
      const context = await browser.newContext()
      try {
        const page = await context.newPage()
        page.setDefaultTimeout(TIMEOUT)
        const errors = []
        page.on('pageerror', (e) => errors.push(e.message))
        await prepare?.(page)
        await page.goto(url + query)
        await body(page)
        assert.deepEqual(errors, [])
      } finally {
        await context.close()
      }
    }

    const text = (page, id) => page.evaluate((id) => document.getElementById(id).textContent, id)
    const setSource = (page, code) =>
      page.evaluate((code) => { document.getElementById('editor').textContent = code }, code)
    // The source is one text node or, once it is highlighted, several.
    const placeCaret = (page, offset) => page.evaluate((offset) => {
      const editor = document.getElementById('editor')
      editor.focus()
      const texts = document.createTreeWalker(editor, NodeFilter.SHOW_TEXT)
      let text = texts.nextNode()
      while (offset > text.length) {
        offset -= text.length
        text = texts.nextNode()
      }
      getSelection().setBaseAndExtent(text, offset, text, offset)
    }, offset)

    async function finished(page) {
      await page.waitForFunction(() => /^(Done|Error|Runtime error)/.test(document.getElementById('status').textContent))
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      return { status: await text(page, 'status'), output: await text(page, 'output') }
    }
    async function run(page, code) {
      if (code !== undefined) await setSource(page, code)
      await page.evaluate(() => { document.getElementById('status').textContent = '' })
      await page.click('#run-btn')
      return finished(page)
    }

    for (const example of examples) {
      test(`example ${example}`, () => withPage(`?example=${example}`, async (page) => {
        const { status, output } = await run(page)
        assert.equal(status, 'Done (exit 0)', output)
        assert.notEqual(output.trim(), '')
      }))
    }

    test('code is highlighted', () => withPage('', async (page) => {
      await page.waitForFunction(() => document.querySelector('.hl-keyword') && document.querySelector('.hl-string'))
    }))

    for (const animation of animations) {
      test(`${animation} moves until it is stopped`, () => withPage(`?example=${animation}`, async (page) => {
        const picture = async () => (await page.locator('#output canvas').screenshot()).toString('base64')
        await page.click('#run-btn')
        await page.waitForFunction(() => document.getElementById('status').textContent === 'Running…')
        // A slow machine draws the first frame late. The second change shows that more follow.
        let last = await picture()
        for (const change of ['first', 'second']) {
          const deadline = Date.now() + TIMEOUT
          let next = last
          while (next === last) {
            assert.ok(Date.now() < deadline, `no ${change} change of the picture`)
            await page.waitForTimeout(100)
            next = await picture()
          }
          last = next
        }
        assert.equal(await text(page, 'status'), 'Running…')
        await page.click('#run-btn')
        assert.equal(await text(page, 'status'), 'Stopped')
      }))
    }

    test('the page opens on the first example without running it', () => withPage('', async (page) => {
      assert.equal(await page.inputValue('#examples'), 'twinkle')
      assert.match(await text(page, 'editor'), /swirl together into a word/)
      assert.equal(await page.locator('#output canvas').count(), 0)
    }))

    test('endless output is cut off and can be stopped', () => withPage('', async (page) => {
      await setSource(page, 'for true {\n  println("again and again")\n}\n')
      await page.click('#run-btn')
      await page.waitForFunction(() => document.getElementById('output').textContent.includes('[output truncated'))
      await page.click('#run-btn')
      assert.equal(await text(page, 'status'), 'Stopped')
      assert.equal((await run(page, 'println("next")\n')).output, 'next\n')
    }))

    test('output before a silent endless loop appears', () => withPage('', async (page) => {
      await setSource(page, 'println("one")\nprintln("two")\nx := 0\nfor true {\n  x = x + 1\n}\n')
      await page.click('#run-btn')
      await page.waitForFunction(() => document.getElementById('output').textContent === 'one\ntwo\n')
      await page.click('#run-btn')
    }))

    test('errors say what went wrong, once', () => withPage('', async (page) => {
      const program = 'xs := [1]\n\nfn get(i: Int) Int {\n  xs[i]\n}\n\nprintln("${get(5)}")\n'
      const stopped = await run(page, program)
      assert.equal(stopped.status, 'Runtime error')
      assert.equal(stopped.output.split('out of bounds').length, 2, stopped.output)
      // WebKit does not say where in a function it stopped.
      assert.match(stopped.output, name === 'webkit' ? /at get\n/ : /main\.tw:4:3[^]*at get/)

      const rejected = await run(page, 'x: Int = "a"\n')
      assert.match(rejected.output, /expected Int, found String[^]*\[exit code 1\]/)

      const deep = await run(page, 'fn f(n: Int) Int {\n  if n == 0 { 0 } else { 1 + f(n - 1) }\n}\n\nprintln("${f(3000000)}")\n')
      assert.match(deep.output, /recursed too deeply/)
    }))

    test('the shortcut runs the program and leaves source and caret alone', () => withPage('', async (page) => {
      const program = 'a := "xy"\nprintln(a)\n'
      await setSource(page, program)
      await placeCaret(page, program.indexOf('y'))
      await page.keyboard.press('Control+Enter')
      assert.equal((await finished(page)).output, 'xy\n')
      assert.equal(await text(page, 'editor'), program)

      const untidy = 'a   :=   12\nprintln(a)\n'
      await setSource(page, untidy)
      await placeCaret(page, untidy.indexOf('2'))
      await page.evaluate(() => { document.getElementById('status').textContent = '' })
      await page.keyboard.press('Control+Enter')
      await finished(page)
      await page.keyboard.type('9')
      assert.equal(await text(page, 'editor'), 'a := 192\nprintln(a)\n')
    }))

    test('the caret stays where it is when the highlighter arrives', () => {
      let arrives
      const wait = new Promise((resolve) => { arrives = resolve })
      return withPage('', async (page) => {
        const program = 'a := "xy"\nprintln(a)\n'
        await setSource(page, program)
        await placeCaret(page, program.indexOf('y'))
        arrives()
        await page.waitForFunction(() => document.querySelector('#editor span'))
        await page.keyboard.type('9')
        assert.equal(await text(page, 'editor'), 'a := "x9y"\nprintln(a)\n')
      }, (page) => page.route('**/tree-sitter-twinkle-*.wasm', (route) => wait.then(() => route.continue())))
    })

    test('every line of source is as high as its number', () => withPage('?example=twinkle', async (page) => {
      const { source, numbers } = await page.evaluate(() => {
        const height = (id) => {
          const range = document.createRange()
          range.selectNodeContents(document.getElementById(id))
          return range.getBoundingClientRect().height
        }
        return { source: height('editor'), numbers: height('line-numbers') }
      })
      assert.ok(Math.abs(source - numbers) < 30, `source ${source}px, numbers ${numbers}px`)
    }))

    for (const [what, pattern] of [['compiler', '**/boot-*.wasm'], ['worker', '**/worker-*.js']]) {
      test(`running again recovers from a failed download of the ${what}`, () => {
        let offline = true
        return withPage('', async (page) => {
          assert.match((await run(page, 'println("hi")\n')).output, /The playground failed/)
          offline = false
          assert.equal((await run(page, 'println("hi")\n')).output, 'hi\n')
        }, (page) => page.route(pattern, (route) => (offline ? route.abort() : route.continue())))
      })
    }
  })
}
