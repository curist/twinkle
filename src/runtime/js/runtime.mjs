// Shared Wasm GC runtime library for the Twinkle JavaScript host.
//
// Provides the "host" imports that Twinkle's compiler emits, using a small
// bridge Wasm module to create/read Wasm GC values (since JS cannot directly
// construct or inspect Wasm GC arrays/structs).
//
// Host-agnostic: all filesystem and stdin host imports are routed through an
// injected `host` adapter (see src/runtime/js/node_host.mjs for Node,
// or the playground's browser adapter). This module contains no `node:`
// imports, so it loads unchanged in a browser/worker.
//
// Used by:
//   - src/runtime/js/node_main.mjs  (Node CLI, host: nodeHost)
//   - src/runtime/js/index.mjs      (embeddable library, host: nodeHost)

// The bridge module is embedded (base64) rather than loaded from disk/network,
// so every entry point gets it with the runtime. See tools/build/generate_bridge_bytes.mjs.
import { bridgeBytes } from "./bridge_bytes.mjs";
import { openHttp } from "./http_client.mjs";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const RESULT_TYPE_ID = 1; // matches src/types/ty.rs RESULT_TYPE_ID
const RESULT_OK = 0;
const RESULT_ERR = 1;

// ---------------------------------------------------------------------------
// The end of a program
// ---------------------------------------------------------------------------

/** What `proc.exit` throws, to leave the code that called it. */
export class HostExit extends Error {
  constructor(code) {
    super(`host.exit(${code})`);
    this.name = "HostExit";
    this.code = code;
  }
}

/** The number of a test that stands for the whole program, with all that it does by itself. */
const WHOLE_PROGRAM = -1;

/**
 * What `proc.exit` throws in a test where that is a failure to show with its place, and no HostExit. A test block has to reach its
 * end, whatever the code is. A test program can say with a code that it has failed. Only at its end it has run all of its
 * tests, so no code can say that all is well.
 */
class EndOfTest extends Error {
  constructor(code, test) {
    super(test === WHOLE_PROGRAM
      ? `proc.exit(${code}) ended the test program, which skips the tests that are left. ` +
        "When all tests are done, let the program run to its end instead"
      : `proc.exit(${code}) ended the program before the end of the test`);
    this.name = "EndOfTest";
  }
}

/**
 * The end of one program, which comes once: with `proc.exit`, or when its result is known. This process may go
 * on after it, but nothing of the program does. Its tasks get no turn any more, and what they wait for is given up, as
 * that would keep the process from ending.
 */
class ProgramEnd {
  reached = false;
  exit = null; // what `proc.exit` threw, if the program ended with it: a HostExit, or an EndOfTest
  // What a `try` outside of functions met. The program goes on only for its `defer`s, and whatever they do, this is why it ends.
  failedTry = null;
  #waits = new Set();

  /** Calls `giveUp` at the end, unless the function that this returns is called before. */
  onEnd(giveUp) {
    if (this.reached) giveUp();
    else this.#waits.add(giveUp);
    return () => this.#waits.delete(giveUp);
  }

  reach(exit = null) {
    if (this.reached) return;
    this.reached = true;
    this.exit = this.failedTry ?? exit;
    for (const giveUp of this.#waits) giveUp();
    this.#waits.clear();
  }

  /** Why the program ended, if `thrown` came out of it. */
  reason(thrown) {
    return this.failedTry ?? this.exit ?? thrown;
  }

  /** For code that can still be called from outside, or goes on after a call of the host. */
  check() {
    if (this.exit) throw this.exit;
  }
}

// ---------------------------------------------------------------------------
// String / array marshaling
// ---------------------------------------------------------------------------

const textDecoder = new TextDecoder();
// Rejects invalid UTF-8 by throwing; used to validate file bytes in read_file_string.
const strictUtf8Decoder = new TextDecoder("utf-8", { fatal: true });
const textEncoder = new TextEncoder();

const PAGE_SIZE = 65536;

// Ensure the bridge's linear memory can hold at least `needed` bytes.
// Returns a Uint8Array view of the memory (may be invalidated by future grows).
function ensureMemory(b, needed) {
  const buf = b.memory.buffer;
  if (buf.byteLength >= needed) return new Uint8Array(buf);
  const pages = Math.ceil((needed - buf.byteLength) / PAGE_SIZE);
  b.memory.grow(pages);
  return new Uint8Array(b.memory.buffer);
}

function decodeString(b, ref) {
  if (!ref) return "";
  const len = b.string_len(ref);
  if (len === 0) return "";
  ensureMemory(b, len);
  b.bulk_string_read(ref);
  const view = new Uint8Array(b.memory.buffer, 0, len);
  return textDecoder.decode(view);
}

function encodeString(b, str) {
  const bytes = textEncoder.encode(str);
  const mem = ensureMemory(b, bytes.length);
  mem.set(bytes);
  return b.bulk_string_new(bytes.length);
}

function makeResultOk(b, value) {
  const payload = b.array_new(1);
  b.array_set(payload, 0, value);
  return b.variant_new(RESULT_TYPE_ID, RESULT_OK, payload);
}

function makeResultErr(b, value) {
  const payload = b.array_new(1);
  b.array_set(payload, 0, value);
  return b.variant_new(RESULT_TYPE_ID, RESULT_ERR, payload);
}

// The fixed word for an error that the library has a case for.
function wordFor(e) {
  if (e?.code === "ENOENT") return "not-found";
  if (e?.code === "EACCES" || e?.code === "EPERM") return "permission-denied";
}

// What @std.fs gets for a failed file operation: such a word, or the reason. The library knows the path, so of
// "ENOTDIR: not a directory, open 'a/b'" only the middle is left.
function fsFailure(e) {
  const message = e?.message || String(e);
  return wordFor(e) ?? /^[A-Z0-9]+: ([^,]*)/.exec(message)?.[1] ?? message;
}

// The same for a program that did not start, with the whole message.
const spawnFailure = (e) => wordFor(e) ?? (e?.message || String(e));

// An operation that not every host has.
function fsOperation(host, name) {
  if (!host[name]) throw new Error(`files here do not have the operation "${name}"`);
  return host[name].bind(host);
}

// Runs a file operation that has no result. "" means that it went well.
function fsStatus(b, operation) {
  try {
    operation();
    return encodeString(b, "");
  } catch (e) {
    return encodeString(b, fsFailure(e));
  }
}

function makeStringArray(b, strings) {
  const arr = b.array_new(strings.length);
  for (let i = 0; i < strings.length; i++) {
    b.array_set(arr, i, encodeString(b, strings[i]));
  }
  return arr;
}

// A Vector<Byte> crosses as the packed array of its bytes, of exactly its length. The
// guest keeps an array that it is given, so each one is made for a single call.
function makeByteArray(b, bytes) {
  const mem = ensureMemory(b, bytes.length);
  mem.set(bytes);
  return b.bulk_bytes_new(bytes.length);
}

function decodeStringArray(b, arrRef) {
  const len = b.array_len(arrRef);
  const out = new Array(len);
  for (let i = 0; i < len; i++) {
    out[i] = decodeString(b, b.array_get(arrRef, i));
  }
  return out;
}

function decodeByteArray(b, arrRef) {
  const len = b.bytes_len(arrRef);
  if (len === 0) return new Uint8Array(0);
  ensureMemory(b, len);
  b.bulk_bytes_read(arrRef);
  // ArrayBuffer.slice copies, so the returned view owns its bytes.
  return new Uint8Array(b.memory.buffer.slice(0, len));
}

// ---------------------------------------------------------------------------
// Extern auto-bridging
// ---------------------------------------------------------------------------

/**
 * Resolve each wasm extern import to a JS function (and its optional arg spec).
 *
 * A scoped `imports[module][name]` entry is either:
 *   - a function — the implementation, with default arg marshaling, or
 *   - `{ fn?, args? }` — `fn` is the implementation (omit it to fall back to
 *     `globals[module][name]`), and `args` is the per-arg marshal spec, an array
 *     of `"raw" | "string"` keyed by position.
 *
 * Resolution order per import: scoped `imports[module][name]`, then
 * `globals[module][name]`. Imports already satisfied by `hostImports`, or that
 * are not functions, are skipped. Returns the resolved bindings (each with
 * `fn`, `recv`, and `args`) plus a list of unresolved "module.name" strings.
 */
export function resolveExternImports(importList, hostImports, imports = {}, globals = globalThis) {
  const found = [];
  const missing = [];
  for (const imp of importList) {
    if (hostImports[imp.module]?.[imp.name] !== undefined) continue;
    if (imp.kind !== "function") continue;

    const scoped = imports[imp.module]?.[imp.name];
    let fn;
    let recv;
    let args;
    let sync = false;

    if (typeof scoped === "function") {
      fn = scoped;
      recv = imports[imp.module];
    } else if (scoped && typeof scoped === "object") {
      args = scoped.args;
      sync = scoped.sync === true;
      if (typeof scoped.fn === "function") {
        fn = scoped.fn;
        recv = imports[imp.module];
      } else {
        fn = globals[imp.module]?.[imp.name];
        recv = globals[imp.module];
      }
    } else {
      fn = globals[imp.module]?.[imp.name];
      recv = globals[imp.module];
    }

    if (typeof fn === "function") {
      found.push({ module: imp.module, name: imp.name, fn, recv, args, sync });
    } else {
      missing.push(`${imp.module}.${imp.name}`);
    }
  }
  return { found, missing };
}

/**
 * Auto-bridge extern imports by resolving each to `imports[module][name]` (a
 * scoped per-run object) or `globalThis[module][name]`, wrapping with type
 * conversions for Twinkle's extern-safe types:
 *   - String params (GC refs) are decoded via bridge
 *   - String returns from JS are encoded via bridge
 *   - Int (bigint), Float (number), Bool (i32) pass through
 * Throws a single aggregated error if any extern import is unsatisfied.
 */
/**
 * Read the compiler-emitted `twinkle.externs` custom section into a
 * `module → name → [{ args, ret }]` map. Modules of a program may declare a host function with
 * different types. Each declaration is an import of its own, and the list has them in the order of
 * the imports. Best-effort: `customSections` may throw
 * on GC modules in some engines (same risk class as `Module.imports`), and the
 * section is absent for non-Twinkle wasm — either way we return `{}` and the
 * manual override / string-default path takes over.
 */
function readExternMeta(wasmModule) {
  let sections;
  try {
    sections = WebAssembly.Module.customSections(wasmModule, "twinkle.externs");
  } catch {
    return {};
  }
  if (!sections || sections.length === 0) return {};
  try {
    const list = JSON.parse(new TextDecoder().decode(new Uint8Array(sections[0])));
    const map = {};
    for (const e of list) {
      ((map[e.module] ??= {})[e.name] ??= []).push({ args: e.args, ret: e.ret });
    }
    return map;
  } catch {
    return {};
  }
}

function readExportMeta(wasmModule) {
  let sections;
  try {
    sections = WebAssembly.Module.customSections(wasmModule, "twinkle.exports");
  } catch {
    return [];
  }
  if (!sections || sections.length === 0) return [];
  try {
    const list = JSON.parse(new TextDecoder().decode(new Uint8Array(sections[0])));
    return Array.isArray(list) ? list : [];
  } catch {
    return [];
  }
}

// The compiler counts this up (host_ABI in src/compiler/codegen/codegen.tw) when values
// start to cross in another form. A program for a later form fails in bridgeExternImports,
// because this runtime has no import of that name.
const HOST_ABI = "abi_2";

// Refuses a program from before this form. Without a list of imports there is no telling.
function checkHostAbi(wasmModule, externMeta) {
  let importList;
  try {
    importList = WebAssembly.Module.imports(wasmModule);
  } catch {
    return;
  }
  const ofRuntime = importList.filter((i) => i.module === "twinkle_runtime").map((i) => i.name);
  if (ofRuntime.some((name) => name.startsWith("abi_"))) return;
  if (ofRuntime.length > 0 || Object.keys(externMeta).length > 0 ||
      WebAssembly.Module.exports(wasmModule).some((e) => e.name.startsWith("__lib_"))) {
    throw new Error(
      "An older version of the compiler made this program, which exchanges values with this " +
      "Twinkle runtime in another form: build the program again.",
    );
  }
}

function importListFromExternMeta(externMeta) {
  const list = [];
  for (const [module, entries] of Object.entries(externMeta)) {
    for (const [name, declarations] of Object.entries(entries)) {
      for (const _ of declarations) list.push({ module, name, kind: "function" });
    }
  }
  return list;
}

// ---------------------------------------------------------------------------
// Host functions of a library
// ---------------------------------------------------------------------------

/**
 * Top-level code of a library, and its tasks, run on stacks that can be suspended, and wait for
 * a host function that returns a Promise. An export gives its result directly, so it runs on
 * the stack of its caller, where a Suspending import traps before the host function is called.
 *
 * So an import of a library that may suspend is a small Wasm function that calls either the
 * Suspending import or a plain one, which throws if it would have to wait. It must be Wasm:
 * with a JS function in between, the stack could not be suspended. `inExport` decides. It is
 * set for exactly as long as an export runs, which nothing can interrupt but calls that the
 * host makes itself. While other code of the library is suspended it is not set for that code.
 */
function makeLibraryCalls(wasmBytes, end) {
  const { flag, set_flag } = new WebAssembly.Instance(new WebAssembly.Module(exportFlagBytes)).exports;
  let layout;
  return {
    end,
    inExport: false,
    callsHost: false, // whether the library has externs, or other imports that may suspend
    scheduler: null, // of its tasks, if it has any
    mayExit: false, // whether it has `proc.exit`
    // Gives the cells that are being updated, and puts others in their place. Only libraries with `Cell.update` have it.
    swapUpdates: null,

    // The same function for calls from outside.
    asExport(fn) {
      const { scheduler, swapUpdates } = this;
      if (!this.callsHost && !scheduler && !swapUpdates && !this.mayExit) return fn;
      // An error leaves the cells that the export was updating, and the host may go on after it.
      const runExport = swapUpdates
        ? (f, args) => {
          const before = swapUpdates(null);
          swapUpdates(before);
          try {
            return f(...args);
          } catch (e) {
            swapUpdates(before);
            throw e;
          }
        }
        : (f, args) => f(...args);
      return (...args) => {
        end.check();
        // The host calls an export while another one waits for it.
        if (this.inExport) return runExport(fn, args);
        // In this order the two stay in step if there is no stack left to set the flag.
        set_flag(1);
        this.inExport = true;
        try {
          return runExport(fn, args);
        } finally {
          set_flag(0);
          this.inExport = false;
          // Tasks that the export started or woke run when the host has finished its own work.
          scheduler?.schedule();
        }
      };
    },

    cannotWait(what) {
      return new Error(`${what} has to wait, but ${CALLED_THROUGH_EXPORT}`);
    },

    // Sets each import `{ module, name, bindings }` that the program has. A binding is
    // `{ plain, suspending }`, or a function that needs no choice. There is one for each time that
    // the program imports the name, or one for all.
    addExterns(externs, hostImports) {
      if (externs.length === 0) return;
      layout ??= readTypesAndImports(new Uint8Array(wasmBytes));
      const wanted = [];
      const switched = [];
      for (const { module, name, bindings } of externs) {
        const types = layout.imports.filter((i) => i.module === module && i.name === name).map((i) => i.type);
        if (types.length === 0) continue;
        const values = types.map((_, i) => bindings[i] ?? bindings[0]);
        types.forEach((type, i) => {
          if (values[i].suspending) wanted.push({ type, binding: values[i], values, at: i });
        });
        switched.push({ module, name, values });
      }
      if (switched.length === 0) return;
      this.callsHost = true;
      makeSwitches(layout.types, flag, wanted).forEach((fn, i) => { wanted[i].values[wanted[i].at] = fn; });
      for (const { module, name, values } of switched) setImport(hostImports, module, name, values);
    },
  };
}

const CALLED_THROUGH_EXPORT =
  "it was called through an export of a library, which returns its own result directly " +
  "and so cannot wait. Only top-level code and tasks can.";

// `inExport` as a global that Wasm code can read. Setting it through a Wasm function is much
// faster than through WebAssembly.Global.
//   (module
//     (global (export "flag") (mut i32) (i32.const 0))
//     (func (export "set_flag") (param i32) (global.set 0 (local.get 0))))
const exportFlagBytes = Uint8Array.from([
  0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00,
  0x01, 0x05, 0x01, 0x60, 0x01, 0x7f, 0x00,
  0x03, 0x02, 0x01, 0x00,
  0x06, 0x06, 0x01, 0x7f, 0x01, 0x41, 0x00, 0x0b,
  0x07, 0x13, 0x02,
  0x04, 0x66, 0x6c, 0x61, 0x67, 0x03, 0x00,
  0x08, 0x73, 0x65, 0x74, 0x5f, 0x66, 0x6c, 0x61, 0x67, 0x00, 0x00,
  0x0a, 0x08, 0x01, 0x06, 0x00, 0x20, 0x00, 0x24, 0x00, 0x0b,
]);

// The content of the type section, and the functions that the module imports. The compiler
// makes no other imports.
function readTypesAndImports(bytes) {
  let at = 8;
  const u32 = () => {
    let value = 0;
    for (let shift = 0; ; shift += 7) {
      const byte = bytes[at++];
      value |= (byte & 0x7f) << shift;
      if (byte < 0x80) return value >>> 0;
    }
  };
  const name = () => {
    const length = u32();
    at += length;
    return textDecoder.decode(bytes.subarray(at - length, at));
  };
  let types = new Uint8Array(0);
  const imports = [];
  while (at < bytes.length) {
    const id = bytes[at++];
    const size = u32();
    const end = at + size;
    if (id === 1) types = bytes.subarray(at, end);
    if (id === 2) {
      for (let count = u32(); count > 0; count--) {
        const entry = { module: name(), name: name() };
        if (bytes[at++] !== 0) throw new Error(`The library imports ${entry.module}.${entry.name}, which is not a function.`);
        imports.push({ ...entry, type: u32() });
      }
      break;
    }
    at = end;
  }
  return { types, imports };
}

// A Wasm function for each `{ binding, type }`, which calls `binding.plain` while `flag` is set
// and `binding.suspending` otherwise. A program links only with functions of the very types
// that it declares, so the module takes over the type section of the program.
function makeSwitches(types, flag, wanted) {
  const leb = (n) => (n < 0x80 ? [n] : [(n & 0x7f) | 0x80, ...leb(n >>> 7)]);
  const list = (items) => [...leb(items.length), ...items.flat()];
  const section = (id, content) => [id, ...leb(content.length), ...content];
  const text = (s) => list([...textEncoder.encode(s)]);
  const instantiate = (imports, bodies, importObject) => {
    const imported = imports.filter(([, , kind]) => kind === 0).length;
    const bytes = Uint8Array.from([
      0x00, 0x61, 0x73, 0x6d, 0x01, 0x00, 0x00, 0x00,
      ...section(1, types),
      ...section(2, list(imports.map(([module, name, ...desc]) => [...text(module), ...text(name), ...desc]))),
      ...section(3, list(wanted.map(({ type }) => leb(type)))),
      ...section(7, list(wanted.map((_, i) => [...text(`${i}`), 0, ...leb(imported + i)]))),
      ...section(10, list(bodies.map((body) => list([0, ...body, 0x0b])))),
    ]);
    const { exports } = new WebAssembly.Instance(new WebAssembly.Module(bytes), importObject);
    return wanted.map((_, i) => exports[i]);
  };

  // The `length` of a Wasm function is the number of its parameters.
  const unreachable = instantiate([], wanted.map(() => [0x00]), {});
  const bodies = unreachable.map(({ length }, i) => {
    const args = Array.from({ length }, (_, k) => [0x20, ...leb(k)]).flat(); // local.get
    const call = (index) => [...args, 0x10, ...leb(index)];
    // global.get 0, if, call plain, return, end, call suspending
    return [0x23, 0, 0x04, 0x40, ...call(i), 0x0f, 0x0b, ...call(wanted.length + i)];
  });
  return instantiate(
    [
      ...wanted.map(({ type }, i) => ["plain", `${i}`, 0, ...leb(type)]),
      ...wanted.map(({ type }, i) => ["suspending", `${i}`, 0, ...leb(type)]),
      ["library", "flag", 3, 0x7f, 1], // a mutable i32
    ],
    bodies,
    {
      plain: wanted.map(({ binding }) => binding.plain),
      suspending: wanted.map(({ binding }) => binding.suspending),
      library: { flag },
    },
  );
}

// The values of a name that the program imports several times.
class ImportSequence {
  constructor(values) {
    this.values = values;
  }
}

function setImport(hostImports, module, name, values) {
  (hostImports[module] ??= {})[name] = values.length === 1 ? values[0] : new ImportSequence(values);
}

// What an instance is made with. An engine reads the imports one by one, in the order in which the
// module has them, so a name can give another value each time.
function importObject(hostImports) {
  const modules = {};
  for (const [module, entries] of Object.entries(hostImports)) {
    modules[module] = { ...entries };
    for (const [name, value] of Object.entries(entries)) {
      if (!(value instanceof ImportSequence)) continue;
      let next = 0;
      Object.defineProperty(modules[module], name, { get: () => value.values[next++] });
    }
  }
  return modules;
}

function bridgeExternImports(importList, hostImports, b, jspi = false, imports = {}, externMeta = {}, scheduler = null, library = null) {
  const { found, missing } = resolveExternImports(importList, hostImports, imports);

  const notHere = missing.filter((name) => name.startsWith("twinkle_runtime."));
  if (notHere.length > 0) {
    throw new Error(
      `This Twinkle runtime does not have ${notHere.join(", ")}, which the program needs. ` +
      (notHere.includes("twinkle_runtime.random_i64") && !globalThis.crypto?.getRandomValues
        ? "It comes from globalThis.crypto.getRandomValues, which is missing here."
        : "A newer version of the compiler made the program: update the @twinkle-lang/twinkle package."),
    );
  }

  if (missing.length > 0) {
    const [m0, f0] = missing[0].split(".");
    throw new Error(
      `Missing host import(s): ${missing.join(", ")}\n` +
      `Provide them via the run() "imports" option ` +
      `(e.g. { imports: { ${m0}: { ${f0}: fn } } }) or define them on globalThis.`,
    );
  }

  // Per-import arg marshaling honors a per-position kind spec. Two vocabularies
  // are accepted and treated identically: the compiler-emitted twinkle.externs
  // kinds ("str" | "ref" | "i64" | "f64" | "i32") and the manual override's
  // ("raw" | "string"). Numeric values pass through, except i32/bool-like
  // BigInts are downcast when explicitly requested. "ref" / "raw" pass the
  // value untouched — essential for externref args (e.g. a canvas 2D context),
  // since decodeString on an opaque host object recurses until a stack overflow
  // in some engines (notably Safari). Anything else (incl. no entry) is assumed
  // to be a Wasm GC string and decoded.
  const makeMarshalArgs = (spec) => (args) => args.map((arg, i) => {
    const k = spec?.[i];
    if (typeof arg === "bigint") return k === "i32" ? Number(arg) : arg;
    if (typeof arg === "number") return arg;
    if (k === "ref" || k === "raw") return arg;
    if (k === "bytes") return decodeByteArray(b, arg);
    if (k === "strvec") return decodeStringArray(b, arg);
    return decodeString(b, arg);
  });

  // Return marshaling uses the compiler-emitted `ret` kind when available, so
  // we never guess from the JS value's type. Falls back to a generic guess when
  // there is no section (manual-only callers).
  const marshalReturn = (result, ret) => {
    // `undefined` is a reference like any other for Wasm. Only null is `.None` of an optional
    // extern type, and is refused for one that is not optional.
    if (result === undefined || result === null) return ret === "ref" ? null : undefined;
    switch (ret) {
      case "ref": return result;
      case "str": return typeof result === "string" ? encodeString(b, result) : result;
      case "i64": return typeof result === "number" ? BigInt(result) : result;
      case "f64": case "i32": return result;
      case "void": return undefined;
      case "bytes": return makeByteArray(b, result);
      case "strvec": return makeStringArray(b, result);
    }
    if (typeof result === "string") return encodeString(b, result);
    if (typeof result === "number") return result;
    if (typeof result === "bigint") return result;
    return result;
  };

  // Also for externs marked `sync`: the error for a Promise depends on who called.
  if (library && found.length > 0) library.callsHost = true;
  // One entry for each name, with a binding for each time that the program imports it.
  const externs = new Map();
  for (const { module, name } of found) {
    const key = JSON.stringify([module, name]);
    if (!externs.has(key)) externs.set(key, { module, name, times: 0, bindings: [] });
    externs.get(key).times++;
  }
  for (const { module, name, fn, recv, args, sync } of found) {
    const { times, bindings } = externs.get(JSON.stringify([module, name]));
    // Compilers up to 0.22.0 may list a declaration that the program does not import. Then there
    // is no telling which is which.
    const declarations = externMeta[module]?.[name] ?? [];
    const meta = declarations.length === times ? declarations[bindings.length] : declarations.at(-1);
    // Precedence: a manual `args` override wins over the section's kinds.
    const marshalArgs = makeMarshalArgs(args ?? meta?.args);
    const ret = meta?.ret;
    // A direct call, much cheaper than one that may suspend. It cannot wait for a Promise.
    const refusePromise = (promise) => {
      // Nobody else will look at how it ends.
      Promise.resolve(promise).catch(() => {});
      throw new Error(
        `Extern ${module}.${name} returned a Promise, but ` + (library?.inExport
          ? CALLED_THROUGH_EXPORT
          : sync
          ? `the host declared it with "sync: true". Leave that out for a function that returns a Promise.`
          : `JSPI is not available. ` +
            `Promise-returning externs require a runtime with WebAssembly.Suspending/promising support.`),
      );
    };
    let plain = (...args) => {
      const result = fn.apply(recv, marshalArgs(args));
      library?.end.check();
      if (result instanceof Promise) refusePromise(result);
      return marshalReturn(result, ret);
    };
    if (library && !sync) {
      // It stands in for a call that may suspend, which waits for any object with `then`.
      plain = (...args) => {
        const result = fn.apply(recv, marshalArgs(args));
        library.end.check();
        if (typeof result === "object" && typeof result?.then === "function") refusePromise(result);
        return marshalReturn(result, ret);
      };
    }
    if (recv === Math && meta?.ret === "f64" && meta.args.every((kind) => kind === "f64")) {
      // No function of Math returns a Promise, and floats need no conversion.
      // `Float.sin` and the like come this way, and engines know these functions
      // when they are imported as they are.
      bindings.push(fn);
    } else if (jspi && !sync) {
      // JSPI mode: async wrapper so Promise-returning JS functions suspend
      // Wasm. In task-enabled programs, route the suspension through the
      // cooperative scheduler so other runnable tasks can make progress while
      // this host Promise is pending.
      const asyncWrapper = async (...args) =>
        marshalReturn(await fn.apply(recv, marshalArgs(args)), ret);
      const suspending = suspendingWith(scheduler)(asyncWrapper);
      bindings.push(library ? { plain, suspending } : suspending);
    } else {
      // The host marked the extern `sync`, or this engine has no JSPI.
      bindings.push(plain);
    }
  }
  const choosing = [];
  for (const extern of externs.values()) {
    if (library && extern.bindings.some((binding) => binding.suspending)) choosing.push(extern);
    else setImport(hostImports, extern.module, extern.name, extern.bindings);
  }
  library?.addExterns(choosing, hostImports);
}

function autoBridgeExternImports(wasmModule, hostImports, b, jspi = false, imports = {}, externMeta = {}, scheduler = null, library = null) {
  let importList;
  try {
    importList = WebAssembly.Module.imports(wasmModule);
  } catch {
    // Some browsers (notably Safari on Wasm GC modules) can instantiate a module
    // but reject import introspection. Twinkle modules carry their extern ABI in
    // a custom section, so use that as the browser fallback instead of leaving
    // extern modules absent from the import object.
    importList = importListFromExternMeta(externMeta);
  }
  bridgeExternImports(importList, hostImports, b, jspi, imports, externMeta, scheduler, library);
}

function missingImportFromError(e) {
  const msg = e?.message ?? "";
  const match = msg.match(/import\s+([^\s:]+):([^\s]+)\s+must be an object/)
    ?? msg.match(/Import #[0-9]+ module="([^"]+)" function="([^"]+)"/)
    ?? msg.match(/Import #[0-9]+ "([^"]+)" "([^"]+)"/);
  if (match) return { module: match[1], name: match[2], kind: "function" };
  const moduleOnly = msg.match(/Import #[0-9]+ "([^"]+)": module is not an object or function/);
  if (moduleOnly) return { module: moduleOnly[1], name: null, kind: "function" };
  return null;
}

function instantiateWithExternRetry(mainModule, hostImports, b, jspi, imports, externMeta, scheduler = null, library = null) {
  // Last-ditch Safari fallback: if both Module.imports() and customSections()
  // are unavailable for a GC module, instantiate once, read the missing import
  // from the LinkError text, bridge it, and retry. This preserves globalThis
  // fallback for common browser globals such as performance/Math.
  for (let i = 0; i < 64; i++) {
    try {
      return new WebAssembly.Instance(mainModule, importObject(hostImports));
    } catch (e) {
      const imp = missingImportFromError(e);
      if (!imp) throw e;
      if (imp.name === null) {
        hostImports[imp.module] = {};
      } else {
        bridgeExternImports([imp], hostImports, b, jspi, imports, externMeta, scheduler, library);
      }
    }
  }
  throw new Error("too many missing WebAssembly imports while instantiating");
}

// ---------------------------------------------------------------------------
// Host imports
// ---------------------------------------------------------------------------
//
// Internal import namespaces are *not* user externs. They must be installed in
// `hostImports` before autoBridgeExternImports() and instantiateWithExternRetry()
// run, because Safari may reject WebAssembly.Module.imports/exports/customSections
// on Wasm-GC modules and the retry path then learns imports one LinkError at a
// time. If an internal namespace is missing at that point, it will be reported
// as a misleading "Missing host import(s)" user-extern error.
//
// Current internal namespaces:
//   - twinkle_runtime.*  core runtime, stdlib host surface, async run_wasm/sleep
//   - task.*             JSPI cooperative scheduler intrinsics, or non-JSPI
//                        fail-on-use stubs so unused task imports still link
//   - twinkle.lib.cb_*   generated callback shims for build --lib exports
//
// If the compiler gains another runtime-owned import namespace, pre-populate it
// here (or immediately before auto-bridging) and add a Safari-metadata regression
// test in web.test.mjs.

function write(stream, text) {
  stream.write(text);
}

/** Ends the program if a `try` outside of functions has failed. */
function endAfterTry(runtime) {
  const failure = runtime.end.failedTry;
  if (!failure) return;
  if (!runtime.suppressErrorPrint) write(runtime.stderr, `${failure.message}\n`);
  runtime.end.reach(failure);
  throw failure;
}

function makeHostImports(b, runtime) {
  const ensureHostBuffer = (needed = 0) => {
    const state = runtime.hostBuffer ??= { bytes: new Uint8Array(1024 * 1024), next: 8 };
    if (needed <= state.bytes.length) return state;
    let cap = state.bytes.length;
    while (cap < needed) cap *= 2;
    const bytes = new Uint8Array(cap);
    bytes.set(state.bytes);
    state.bytes = bytes;
    return state;
  };
  const hostBufOffset = (ptr, off) => Number(ptr) + Number(off);

  // The path of what the host has made in the folder `aboveRef`.
  const newTemporary = (operation, aboveRef) => {
    const above = runtime.host.resolvePath(runtime.cwd, decodeString(b, aboveRef));
    try {
      return makeResultOk(b, encodeString(b, fsOperation(runtime.host, operation)(above)));
    } catch (e) {
      return makeResultErr(b, encodeString(b, fsFailure(e)));
    }
  };

  // Every host capability lives under a single import namespace,
  // "twinkle_runtime": the compiler-emitted core builtins (console I/O,
  // f64_to_string, numeric parsing, the stage0 linear-memory buffer shim) and
  // the OS / process / filesystem / stdin surface declared in stdlib via
  // `extern twinkle_runtime { … }`. See docs/internals/host-abi.md.
  const twinkle_runtime = {
    // The form in which values cross. Programs import it and never call it; see
    // checkHostAbi.
    [HOST_ABI]: () => {},
    // A library imports this if an export has a record with one field, see heldDesc.
    one_field_records: () => {},

    // --- Console I/O ---
    print: (s) => write(runtime.stdout, decodeString(b, s)),
    println: (s) => write(runtime.stdout, decodeString(b, s) + "\n"),
    error: (s) => {
      const msg = decodeString(b, s);
      // A child-trap renderer is the sole printer on the `twk run` path. A
      // spawned task also defers reporting to its await/unawaited-failure
      // boundary: try_await may recover it, while unrecovered failures still
      // reject the enclosing run. Top-level direct-runtime errors retain the
      // existing write-then-throw behavior.
      const inSpawnedTask = runtime.scheduler?.isInSpawnedTask();
      if (!runtime.suppressErrorPrint && !inSpawnedTask) write(runtime.stderr, msg + "\n");
      const err = new Error("host.error: " + msg);
      err.twinkleMessage = msg; // raw message for the trap renderer
      throw err;
    },
    eprint: (s) => write(runtime.stderr, decodeString(b, s)),
    eprintln: (s) => write(runtime.stderr, decodeString(b, s) + "\n"),

    // --- String conversion ---
    f64_to_string: (n) => encodeString(b, n.toString()),

    // --- Numeric parsing ---
    parse_int: (sRef) => {
      const s = decodeString(b, sRef);
      const n = parseInt(s, 10);
      return isNaN(n) ? 0n : BigInt(n);
    },
    parse_float: (sRef) => {
      const s = decodeString(b, sRef).trim();
      const fullFloat = /^[+-]?(?:Infinity|(?:(?:\d+(?:\.\d*)?)|(?:\.\d+))(?:[eE][+-]?\d+)?)$/;
      if (!fullFloat.test(s)) return [0.0, 0];
      const f = Number(s);
      return isNaN(f) ? [0.0, 0] : [f, 1];
    },

    // --- Linear-memory buffer shim (stage0 only; used when the guest exports
    //     no memory of its own). ---
    buf_alloc: (nbytes) => {
      const n = Number(nbytes);
      if (n < 0) throw new Error("host.buf_alloc: negative size");
      const size = (n + 7) & ~7;
      const state = ensureHostBuffer();
      const ptr = state.next;
      state.next += size;
      ensureHostBuffer(state.next);
      return BigInt(ptr);
    },
    buf_free: (_ptr) => {},
    buf_load_u8: (ptr, off) => BigInt(ensureHostBuffer(hostBufOffset(ptr, off) + 1).bytes[hostBufOffset(ptr, off)]),
    buf_store_u8: (ptr, off, v) => {
      ensureHostBuffer(hostBufOffset(ptr, off) + 1).bytes[hostBufOffset(ptr, off)] = Number(v) & 0xff;
    },
    buf_load_u32: (ptr, off) => BigInt(new DataView(ensureHostBuffer(hostBufOffset(ptr, off) + 4).bytes.buffer).getUint32(hostBufOffset(ptr, off), true)),
    buf_store_u32: (ptr, off, v) => {
      new DataView(ensureHostBuffer(hostBufOffset(ptr, off) + 4).bytes.buffer).setUint32(hostBufOffset(ptr, off), Number(v), true);
    },
    buf_load_i64: (ptr, off) => new DataView(ensureHostBuffer(hostBufOffset(ptr, off) + 8).bytes.buffer).getBigInt64(hostBufOffset(ptr, off), true),
    buf_store_i64: (ptr, off, v) => {
      new DataView(ensureHostBuffer(hostBufOffset(ptr, off) + 8).bytes.buffer).setBigInt64(hostBufOffset(ptr, off), BigInt(v), true);
    },
    buf_load_f64: (ptr, off) => new DataView(ensureHostBuffer(hostBufOffset(ptr, off) + 8).bytes.buffer).getFloat64(hostBufOffset(ptr, off), true),
    buf_store_f64: (ptr, off, v) => {
      new DataView(ensureHostBuffer(hostBufOffset(ptr, off) + 8).bytes.buffer).setFloat64(hostBufOffset(ptr, off), v, true);
    },
    buf_load_bytes: (ptr, len) => {
      const start = Number(ptr);
      const end = start + Number(len);
      return makeByteArray(b, ensureHostBuffer(end).bytes.subarray(start, end));
    },
    buf_store_bytes: (bytesRef, ptr) => {
      const bytes = decodeByteArray(b, bytesRef);
      ensureHostBuffer(Number(ptr) + bytes.length).bytes.set(bytes, Number(ptr));
    },

    // --- Process ---
    args: () => makeStringArray(b, runtime.programArgs),
    env: (keyRef) => {
      const key = decodeString(b, keyRef);
      const val = runtime.env[key];
      return val === undefined ? makeStringArray(b, []) : makeStringArray(b, [val]);
    },
    cwd: () => encodeString(b, runtime.cwd),
    is_terminal: (fd) => runtime.host.isTerminal?.(Number(fd), runtime) ? 1 : 0,
    exit: (code) => {
      // The system keeps only the lowest byte of the code.
      const isSuccess = BigInt.asUintN(8, code) === 0n;
      const test = runtime.testRun?.test;
      const isFailure = test !== undefined && (test !== WHOLE_PROGRAM || isSuccess);
      const exit = isFailure ? new EndOfTest(code, test) : new HostExit(Number(code));
      endAfterTry(runtime);
      runtime.end.reach(exit);
      throw exit;
    },
    // --- `try` outside of functions, where nobody receives the error ---
    // The place of the `try` is only known now. The program ends when its `defer`s have run.
    try_failed: (messageRef) => {
      const message = decodeString(b, messageRef);
      runtime.end.failedTry = Object.assign(new Error(message), { twinkleMessage: message });
    },
    end_after_try: () => endAfterTry(runtime),
    now: () => performance.now(),
    unix_ms: () => BigInt(Date.now()),

    // --- Random numbers ---
    // The secrets of the hash of dict keys. Without a source of good random numbers there is
    // no such function, and a module that needs it does not load. `globalThis.crypto` is not
    // even looked at if the host has a source, since that can take a while in Node.
    ...(runtime.host.randomI64
      ? { random_i64: () => runtime.host.randomI64() }
      : globalThis.crypto?.getRandomValues && {
        random_i64: () => crypto.getRandomValues(new BigInt64Array(1))[0],
      }),
    // sleep / stdin reads / run_wasm get re-pointed at suspending versions in
    // the JSPI block (runWasmBytesAsync); these are the synchronous fallbacks.
    sleep: (_ms) => {
      throw new Error("twinkle_runtime.sleep requires the async JSPI runtime");
    },
    run_process: () => {
      throw new Error("proc.run needs a runtime where a program can wait (JSPI), and does not work in a library");
    },
    runs_wasm: () => 1,
    // For the native `twk test`, whose programs split into a process for each test.
    start_tests: () => {
      throw new Error("only a native program can start native tests");
    },
    start_tests_from_memory: () => {
      throw new Error("only a native program can start native tests");
    },
    next_result: () => {
      throw new Error("only a native program can start native tests");
    },
    // For the native `twk run`.
    become_program: () => {
      throw new Error("only a native program can hand over to another one");
    },
    start_image: () => {
      throw new Error("only a native program can start one from memory");
    },
    run_image: () => {
      throw new Error("only a native program can start one from memory");
    },
    write_program: () => { throw new Error("native compiler required"); },
    runs_images: () => 0,
    linux_images: () => 0,
    x64_images: () => 0,
    run_wasm: (...refs) => {
      const [bytes, opts] = childProgram(b, runtime, refs);
      return BigInt(runWasmBytes(bytes, opts));
    },

    // --- Tests ---
    // For `twk test`: makes a program ready for any number of runs, and gives its number.
    test_program: (bytesRef, argvRef, srcRootRef) => {
      const [programPath, ...guestArgs] = decodeStringArray(b, argvRef);
      const program = { programPath, guestArgs, cwd: runtime.cwd, env: runtime.env, sourceRoot: decodeString(b, srcRootRef) };
      runtime.testPrograms.push([decodeByteArray(b, bytesRef), program]);
      return BigInt(runtime.testPrograms.length - 1);
    },
    run_test: () => {
      throw new Error("tests run in a process of their own, which cannot be started here");
    },
    // For a program that runs as a test: which of its tests it should run.
    chosen_test: () => BigInt(runtime.testRun?.test ?? WHOLE_PROGRAM),
    // For the end of all suites. Whether somebody else tells the user. `times` is a text for `twk test`, see src/stdlib/testing/long_tests.tw.
    tests_ran: (passed, failed, leftOut, times) => {
      if (runtime.testRun?.test !== WHOLE_PROGRAM) return 0;
      runtime.testRun.times = decodeString(b, times);
      runtime.testRun.counts = `${passed} ${failed} ${leftOut}`;
      return 1;
    },

    // --- File system (routed through the injected host adapter) ---
    read_file: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      try {
        const bytes = runtime.host.readFile(filePath);
        return makeResultOk(b, makeByteArray(b, bytes));
      } catch (e) {
        return makeResultErr(b, encodeString(b, fsFailure(e)));
      }
    },
    // Read a file straight to a GC String (Result<String, String>). Validates UTF-8
    // here; on invalid bytes the Err payload is the fixed "invalid-utf8" token so
    // the sole caller (fs.read_text) can map it back to FsError.InvalidUtf8.
    read_file_string: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      let bytes;
      try {
        bytes = runtime.host.readFile(filePath);
      } catch (e) {
        return makeResultErr(b, encodeString(b, fsFailure(e)));
      }
      try {
        strictUtf8Decoder.decode(bytes); // validation only; result discarded
      } catch {
        return makeResultErr(b, encodeString(b, "invalid-utf8"));
      }
      ensureMemory(b, bytes.length).set(bytes);
      return makeResultOk(b, b.bulk_string_new(bytes.length));
    },
    write_file: (pathRef, contentRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      const content = decodeString(b, contentRef);
      return fsStatus(b, () => runtime.host.writeFile(filePath, content));
    },
    write_bytes: (pathRef, bytesRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      const bytes = decodeByteArray(b, bytesRef);
      return fsStatus(b, () => runtime.host.writeBytes(filePath, bytes));
    },
    mkdirp: (pathRef) => {
      const dirPath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      return fsStatus(b, () => runtime.host.mkdirp(dirPath));
    },
    // The status of the operation, then each entry as its kind and its name: "f" for
    // a file, "d" for a directory, "o" for anything else.
    read_dir: (pathRef) => {
      const host = runtime.host;
      const dirPath = host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      try {
        const entries = host.listDir(dirPath).map(
          (name) => (host.entryKind?.(host.resolvePath(dirPath, name)) ?? "o") + name,
        );
        return makeStringArray(b, ["", ...entries]);
      } catch (e) {
        return makeStringArray(b, [fsFailure(e)]);
      }
    },
    rename: (fromRef, toRef) => {
      const [from, to] = [fromRef, toRef].map((ref) => runtime.host.resolvePath(runtime.cwd, decodeString(b, ref)));
      return fsStatus(b, () => fsOperation(runtime.host, "rename")(from, to));
    },
    remove: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      return fsStatus(b, () => fsOperation(runtime.host, "remove")(filePath));
    },
    // The status, and the entry that it is about, as a path from the given one on. "" for that one itself.
    remove_all: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      try {
        fsOperation(runtime.host, "removeAll")(filePath);
        return makeStringArray(b, ["", ""]);
      } catch (e) {
        return makeStringArray(b, [fsFailure(e), e.entry ?? ""]);
      }
    },
    make_temp_dir: (aboveRef) => newTemporary("makeTempDir", aboveRef),
    make_temp_file: (aboveRef) => newTemporary("makeTempFile", aboveRef),
    touch: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      return fsStatus(b, () => fsOperation(runtime.host, "touch")(filePath));
    },
    // The status, the kind as in read_dir, the size in bytes, and the last change in seconds since 1970.
    file_info: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      try {
        const { kind, size, modified } = fsOperation(runtime.host, "info")(filePath);
        return makeStringArray(b, ["", kind, `${size}`, `${modified}`]);
      } catch (e) {
        return makeStringArray(b, [fsFailure(e)]);
      }
    },
    exists: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      return runtime.host.exists(filePath) ? 1 : 0;
    },

    // --- Buffer (linear-memory) file I/O ---
    // read_buffer_open reads the file and gives its length, or a negative number for a
    // failure. read_buffer_take puts the content where the program made room for it. The
    // program calls them one right after the other.
    read_buffer_open: (pathRef) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      try {
        runtime.openFile = runtime.host.readFile(filePath);
        return BigInt(runtime.openFile.length);
      } catch (e) {
        const failure = fsFailure(e);
        return failure === "not-found" ? -1n : failure === "permission-denied" ? -2n : -3n;
      }
    },
    read_buffer_take: (ptr) => {
      const bytes = runtime.openFile;
      runtime.openFile = undefined;
      const start = Number(ptr);
      const memory = runtime.instance?.exports?.memory;
      if (memory) {
        new Uint8Array(memory.buffer, start, bytes.length).set(bytes);
      } else {
        ensureHostBuffer(start + bytes.length).bytes.set(bytes, start);
      }
    },
    write_buffer_raw: (pathRef, ptr, len) => {
      const filePath = runtime.host.resolvePath(runtime.cwd, decodeString(b, pathRef));
      const start = Number(ptr);
      const size = Number(len);
      const memory = runtime.instance?.exports?.memory;
      const bytes = memory
        ? new Uint8Array(memory.buffer, start, size).slice()
        : ensureHostBuffer(start + size).bytes.slice(start, start + size);
      return fsStatus(b, () => runtime.host.writeBytes(filePath, bytes));
    },

    // --- Stdin / stdout (byte streams) ---
    stdin_read_chunk: (maxBytes) => makeByteArray(b, runtime.host.readStdin(maxBytes, 2147483647, runtime)),
    stdin_read_timeout: (maxBytes, timeoutMs) => makeByteArray(b, runtime.host.readStdin(maxBytes, timeoutMs, runtime)),
    stdin_eof: () => runtime.stdinEof ? 1 : 0,
    stdout_write_bytes: (bytesRef) => {
      // Streams accept a Uint8Array chunk; each adapter's write() handles the
      // platform write (fd write on Node, postMessage in a worker), so no Buffer/fd handling is needed here.
      runtime.stdout.write(decodeByteArray(b, bytesRef));
    },
    stderr_write_bytes: (bytesRef) => {
      runtime.stderr.write(decodeByteArray(b, bytesRef));
    },

    // --- TCP connections (@std.net) ---
    // Those that may wait are replaced where programs can: see netWaits.
    net_listen: () => makeResultErr(b, encodeString(b, noNet(runtime))),
    net_connect: () => makeResultErr(b, encodeString(b, noNet(runtime))),
    net_accept: () => 0n,
    net_read: () => makeResultErr(b, encodeString(b, "closed")),
    net_write: () => encodeString(b, "closed"),
    net_port: (id) => BigInt(runtime.net?.port(Number(id)) ?? 0),
    net_stop: (id) => { runtime.net?.close(Number(id)); },
    net_close: (id) => { runtime.net?.close(Number(id)); },

    // --- Calls to other servers (@std.http.client) ---
    // The first two are replaced where programs can wait: see httpWaits.
    http_open: () => makeStringArray(b, ["failed", "HTTP calls need WebAssembly JSPI, which this engine does not have; Node.js 26 has it"]),
    http_read: () => makeResultErr(b, encodeString(b, "the reply is closed")),
    http_close: (id) => { runtime.http?.close(Number(id)); },
  };

  return { twinkle_runtime };
}

// Why a program gets no connection.
const noNet = (runtime) => runtime.host.openNet
  ? "TCP connections need WebAssembly JSPI, which this engine does not have; Node.js 26 has it"
  : "there are no TCP connections here: browsers do not let programs have any";

// The functions of @std.net that return a Promise. The host adapter does the work (node_net.mjs).
function netWaits(b, runtime) {
  if (!runtime.host.openNet) return {};
  let opening; // one for the program, also if two tasks need it at the same time
  const net = async () => {
    opening ??= runtime.host.openNet().then((opened) => {
      runtime.net = opened;
      runtime.end.onEnd(() => opened.end());
    });
    await opening;
    if (runtime.end.reached) await new Promise(() => {});
    return runtime.net;
  };
  const opened = (result) => result.failure === undefined
    ? makeResultOk(b, encodeString(b, String(result)))
    : makeResultErr(b, encodeString(b, result.failure));
  return {
    async net_listen(host, port) {
      const name = decodeString(b, host);
      return opened(await (await net()).listen(name, Number(port)));
    },
    async net_connect(host, port, ms) {
      const name = decodeString(b, host);
      return opened(await (await net()).connect(name, Number(port), Number(ms)));
    },
    async net_accept(id) {
      return BigInt(await (await net()).accept(Number(id)));
    },
    async net_read(id, max, ms) {
      const result = await (await net()).read(Number(id), Number(max), Number(ms));
      return typeof result === "string"
        ? makeResultErr(b, encodeString(b, result))
        : makeResultOk(b, makeByteArray(b, result));
    },
    async net_write(id, bytes, ms) {
      const copy = decodeByteArray(b, bytes);
      return encodeString(b, await (await net()).write(Number(id), copy, Number(ms)));
    },
  };
}

// The functions of @std.http.client that return a Promise. Every host has `fetch`, so none has to do anything for them.
function httpWaits(b, runtime) {
  return {
    async http_open(method, url, headers, body, ms) {
      if (!runtime.http) {
        const opened = runtime.http = openHttp();
        runtime.end.onEnd(() => opened.end());
      }
      const said = await runtime.http.open(
        decodeString(b, method), decodeString(b, url), decodeStringArray(b, headers), decodeByteArray(b, body), Number(ms),
      );
      return makeStringArray(b, said);
    },
    async http_read(id, ms) {
      const result = await runtime.http.read(Number(id), Number(ms));
      return typeof result === "string"
        ? makeResultErr(b, encodeString(b, result))
        : makeResultOk(b, makeByteArray(b, result));
    },
  };
}

// ---------------------------------------------------------------------------
// In-memory host adapter
// ---------------------------------------------------------------------------

/**
 * A host adapter backed by an in-memory file map — the default for browsers and
 * other environments without a real filesystem. Reads/writes a `Map<string,
 * Uint8Array>`; stdin is always EOF. Pure JS (no `node:` deps), so it is safe to
 * load anywhere.
 *
 * @param {Map<string,Uint8Array> | Iterable<[string,Uint8Array]>} [initialFiles]
 */
export function createMemoryHost(initialFiles) {
  const files = initialFiles instanceof Map ? initialFiles : new Map(initialFiles ?? []);
  const norm = (p) => (p.startsWith("/") ? p : "/" + p).replace(/\/+/g, "/");
  // When each content was first asked about, in seconds. `files` is open to everybody, so a write is not the only way to
  // change a file. Whoever changes one has to give it a new array.
  const times = new WeakMap();
  const modified = (data) => {
    if (!times.has(data)) times.set(data, Math.floor(Date.now() / 1000));
    return times.get(data);
  };
  return {
    files,
    resolvePath(cwd, p) {
      if (p.startsWith("/")) return norm(p);
      return norm((cwd.endsWith("/") ? cwd : cwd + "/") + p);
    },
    readFile(path) {
      const data = files.get(norm(path));
      if (data === undefined) {
        throw Object.assign(new Error(`file not found: ${path}`), { code: "ENOENT" });
      }
      return data;
    },
    writeFile(path, text) { files.set(norm(path), textEncoder.encode(text)); },
    writeBytes(path, bytes) { files.set(norm(path), bytes); },
    exists(path) {
      const np = norm(path);
      if (files.has(np)) return true;
      const prefix = np.endsWith("/") ? np : np + "/";
      for (const k of files.keys()) if (k.startsWith(prefix)) return true;
      return false;
    },
    listDir(path) {
      const prefix = norm(path).replace(/\/?$/, "/");
      const names = new Set();
      for (const k of files.keys()) {
        if (k.startsWith(prefix)) {
          const name = k.slice(prefix.length).split("/")[0];
          if (name) names.add(name);
        }
      }
      if (names.size === 0 && prefix !== "/") {
        throw Object.assign(new Error(`directory not found: ${path}`), { code: "ENOENT" });
      }
      return [...names].sort();
    },
    entryKind(path) { return files.has(norm(path)) ? "f" : "d"; },
    info(path) {
      const data = files.get(norm(path));
      if (data !== undefined) return { kind: "f", size: data.length, modified: modified(data) };
      if (this.exists(path)) return { kind: "d", size: 0, modified: 0 };
      throw Object.assign(new Error(`file not found: ${path}`), { code: "ENOENT" });
    },
    mkdirp() { /* virtual dirs are implicit */ },
    readStdin(_maxBytes, _timeoutMs, runtime) {
      runtime.stdinEof = true;
      return new Uint8Array(0);
    },
    readStdinAsync(_maxBytes, _timeoutMs, runtime) {
      runtime.stdinEof = true;
      return Promise.resolve(new Uint8Array(0));
    },
    isTerminal() { return false; },
  };
}

// ---------------------------------------------------------------------------
// Bridge instantiation
// ---------------------------------------------------------------------------

// The bridge is stateless except for its staging memory, which is reset per
// run; instantiate a fresh one each call so concurrent runs don't share it.
export function instantiateBridge() {
  const bridgeModule = new WebAssembly.Module(bridgeBytes);
  const bridgeInstance = new WebAssembly.Instance(bridgeModule);
  return bridgeInstance.exports;
}

// ---------------------------------------------------------------------------
// JSPI feature detection
// ---------------------------------------------------------------------------

export const hasJspi =
  typeof WebAssembly.Suspending === "function" &&
  typeof WebAssembly.promising === "function";

function makeTaskUnavailableImports() {
  const unavailable = () => {
    const e = new Error(
      "Task concurrency requires a JSPI-capable runtime " +
      "(WebAssembly.Suspending/promising). This engine does not provide it.",
    );
    e.code = "TWINKLE_NO_JSPI";
    throw e;
  };
  return {
    task_create: unavailable,
    suspend_await: unavailable,
    suspend_try_await: unavailable,
    try_await_is_ok: unavailable,
    try_await_ok_value: unavailable,
    try_await_err_message: unavailable,
    suspend_yield: unavailable,
    channel_new: unavailable,
    channel_bounded: unavailable,
    channel_send: unavailable,
    channel_recv: unavailable,
    channel_recv_is_value: unavailable,
    channel_recv_value: unavailable,
    channel_close: unavailable,
    is_same_host_object: unavailable,
  };
}

// ---------------------------------------------------------------------------
// Cooperative task scheduler (JSPI binding of the abstract suspension intrinsics)
// ---------------------------------------------------------------------------

/**
 * What a `Task` or `Channel` of the program holds, in a field that only it refers to. The engine has
 * one collector for the objects of Wasm and JavaScript, so when the program cannot reach a
 * task or channel any more, its state is freed with all that is in it.
 */
class State {
  // Older compilers wrote programs that hold a number instead, and the engine asks for it here.
  [Symbol.toPrimitive]() {
    throw new Error(
      "this program was compiled by an older version of Twinkle, whose tasks and channels this " +
      "runtime does not know. Compile it again",
    );
  }
}

class TaskState extends State {
  constructor(number, closure) {
    super();
    this.number = number; // in the order in which the tasks were started
    this.closure = closure; // until it runs
    this.state = "new"; // then "running", "done" or "failed"
    this.result = undefined;
    this.error = null;
    this.waiters = [];
    this.awaited = false;
    this.updates = null; // the cells that it is updating, while others have the turn
  }
}

class ChannelState extends State {
  constructor(capacity) {
    super();
    this.capacity = capacity;
    this.buffer = [];
    this.sendQ = [];
    this.recvQ = [];
    this.closed = false;
  }
}

/**
 * What the scheduler needs of the event loop: a clock in milliseconds that only goes forward, and a call when the loop has had a turn, in
 * which timers and input get their chance. A timer is the slower way for the second, since hosts make each one wait for a millisecond or
 * more.
 */
const hostEventLoop = {
  now: () => performance.now(),
  afterTurn: globalThis.setImmediate ? (f) => setImmediate(f) : (f) => setTimeout(f, 0),
};

/**
 * The JS host side of Twinkle's stackful Task<T> model. The compiler lowers
 * task composition operations to operation-named intrinsics
 * (task_create / suspend_await / suspend_yield) imported from the "task"
 * module; this scheduler implements them and can also route suspending host
 * imports back through the scheduler.
 *
 * Each task body runs on its own JSPI stack via promising(__task_run). A body
 * suspends by calling a Suspending import that returns a Promise the scheduler
 * controls; resuming = resolving that Promise. All host imports take and give
 * the TaskState or ChannelState — JS never inspects a Task<T> GC struct.
 *
 * Concurrency invariant: at most one task has the turn, and scheduler.current is
 * its state. runOne gives the turn by resolving exactly one parked Promise (or
 * starting one body); the task keeps it until it parks, completes or fails.
 *
 * Wasm code is not always on the stack during a turn: a Suspending import that
 * has its answer at once (a send into free buffer space, an await of a finished
 * task) still suspends the Wasm stack for a few microtasks, and a finished body
 * reports through a Promise. Anything that calls schedule() in such a gap must
 * neither start another task nor conclude that no task has work left, so
 * schedule() does nothing while a turn is held.
 */
function createTaskScheduler(bridge, end, library = null, eventLoop = hostEventLoop) {
  // Top-level is a pseudo-task so it can be parked as an await-waiter. It is
  // "awaited" by definition (its failure is the program's failure).
  const top = new TaskState(0, null);
  top.state = "running";
  top.awaited = true;
  // How long tasks may run on before the event loop has a turn. One task resumes the next through a microtask, which is cheap, but timers and
  // input wait until there are no more of these. Tasks that yield, exchange values or call a host that answers at once would never let them.
  const LONGEST_RUN_MS = 4;
  const s = {
    started: 0, // how many tasks were
    current: top,
    turnHeld: true, // a task is executing; top-level has the first turn
    // The failed tasks that nobody has awaited. One that the program cannot reach any more stays
    // here, since JavaScript does not say so, and its failure may have to be reported.
    failures: new Set(),
    runnable: [], // entries: {kind:'start', task} | {kind:'resume', task, fire}
    pendingHost: 0, // in-flight timers / stdin reads
    blockedOnTask: 0, // tasks parked awaiting another task
    blockedOnChannel: 0, // tasks parked sending/receiving on a channel
    pumping: false,
    promisingTaskRun: null,
    // Gives the cells that the running task is updating, and puts others in their place. Only programs with
    // `Cell.update` have it.
    swapUpdates: null,
    settled: false,
    topLevelDone: false,
    loaded: false, // the library is loaded, and its exports may start and wake tasks
    doneResolve: null,
    doneReject: null,
    runningSince: null, // when the first task ran since the event loop had a turn, or null
    turnIsDue: false, // the next task runs only after that turn
  };
  s.done = new Promise((res, rej) => {
    s.doneResolve = res;
    s.doneReject = rej;
  });
  s.done.catch(() => {}); // An exit can come before anybody waits for the end.
  end.onEnd(() => {
    if (end.exit) settleDone(() => s.doneReject(end.exit));
  });

  const asError = (e) => (e instanceof Error ? e : new Error(String(e)));

  // try_await converts ANY task failure into an Err-shaped discriminant. The
  // message is extracted exactly as the trap renderer does it: `error(...)` and
  // the OOB panic tag the throw with `twinkleMessage`; native wasm traps carry
  // only V8's `.message`.
  const tryFailResult = (err) => ({
    kind: "err",
    message: messageOfFailure(err),
  });

  function settleDone(fn) {
    if (s.settled) return;
    s.settled = true;
    fn();
  }

  // In the order in which the tasks were started.
  const unawaitedFailures = () => [...s.failures].sort((a, b) => a.number - b.number);

  function checkQuiescence() {
    if (s.pumping || s.runnable.length > 0 || s.pendingHost > 0) return;
    if (s.loaded) {
      // Tasks that are blocked are no deadlock, because an export may still wake them. A failure
      // that would end a program has nobody to go to but the host as a whole.
      for (const t of unawaitedFailures()) Promise.reject(asError(t.error));
      s.failures.clear();
      return;
    }
    // Nothing runnable and no task-host work outstanding. A top-level pseudo-task
    // parked on a channel is counted here too, so `ch.recv()` with no possible
    // sender reports a deadlock instead of hanging behind the top-level special
    // case below.
    if (s.blockedOnTask > 0 || s.blockedOnChannel > 0) {
      const msg = s.blockedOnChannel > 0
        ? "task deadlock: remaining tasks are all blocked on channels/awaits"
        : "task deadlock: remaining tasks are all blocked awaiting each other";
      settleDone(() => s.doneReject(new Error(msg)));
      return;
    }
    // An empty task scheduler does not mean the program is done while the
    // top-level pseudo-task is still suspended. Wait for explicit completion.
    if (!s.topLevelDone) return;
    // A spawned task that failed and was never awaited surfaces as the program's
    // failure rather than being swallowed.
    const [first] = unawaitedFailures();
    if (first) {
      settleDone(() => s.doneReject(asError(first.error)));
      return;
    }
    settleDone(() => s.doneResolve());
  }

  function schedule() {
    if (s.turnHeld || s.pumping) return;
    if (s.runnable.length === 0) {
      checkQuiescence();
      return;
    }
    s.pumping = true;
    // Whoever is next has to wait for the turn, so no task loses its place by it. Until then `pumping` keeps others from running a task, and
    // from taking the pause for the end or a deadlock.
    if (s.runningSince === null) {
      s.runningSince = eventLoop.now();
      eventLoop.afterTurn(hadTurn);
    } else if (eventLoop.now() - s.runningSince >= LONGEST_RUN_MS) {
      s.turnIsDue = true;
      return;
    }
    queueMicrotask(runOne);
  }

  // This is asked for once when tasks begin to run, and not when it is due, since the loop often has a turn without that.
  function hadTurn() {
    s.runningSince = null;
    if (!s.turnIsDue) return;
    s.turnIsDue = false;
    s.pumping = false;
    schedule();
  }

  function endTurn() {
    if (s.swapUpdates) s.current.updates = s.swapUpdates(null);
    s.turnHeld = false;
  }

  // The task that has the turn parked, completed or failed: let another one run.
  function yieldTurn() {
    endTurn();
    schedule();
  }

  function runOne() {
    s.pumping = false;
    if (end.reached) return;
    const entry = s.runnable.shift();
    if (!entry) {
      checkQuiescence();
      return;
    }
    s.turnHeld = true;
    const rec = entry.task;
    s.current = rec;
    if (rec.updates) {
      s.swapUpdates(rec.updates);
      rec.updates = null;
    }
    if (entry.kind === "start") {
      rec.state = "running";
      let p;
      try {
        p = s.promisingTaskRun(rec.closure);
        rec.closure = null;
      } catch (e) {
        onFail(rec, e);
        return;
      }
      p.then((r) => onComplete(rec, r), (e) => onFail(rec, e));
    } else {
      // resume: deliver a parked value/rejection with current set to the owner.
      entry.fire();
    }
  }

  function wakeWaiters(rec) {
    const ws = rec.waiters;
    rec.waiters = [];
    for (const w of ws) {
      s.blockedOnTask--;
      if (rec.state === "failed") {
        // A try_await waiter never rejects: it observes the failure as an
        // Err-shaped discriminant so the awaiter can recover it as a Result.
        if (w.tryMode) {
          const result = tryFailResult(rec.error);
          s.runnable.push({ kind: "resume", task: w.task, fire: () => w.resolve(result) });
        } else {
          const err = asError(rec.error);
          s.runnable.push({ kind: "resume", task: w.task, fire: () => w.reject(err) });
        }
      } else {
        const result = w.tryMode ? { kind: "ok", value: rec.result } : rec.result;
        s.runnable.push({ kind: "resume", task: w.task, fire: () => w.resolve(result) });
      }
    }
  }

  function onComplete(rec, result) {
    rec.state = "done";
    rec.result = result;
    wakeWaiters(rec);
    if (rec === top) {
      // Top-level finished; drain spawned-but-unawaited tasks before exit.
      s.topLevelDone = true;
    }
    yieldTurn();
  }

  function onFail(rec, err) {
    if (end.reached) {
      // Nobody of a library that is loaded waits for its end, so it is told to the host as a whole.
      if (s.loaded && err === end.exit) Promise.reject(err);
      return;
    }
    rec.state = "failed";
    rec.error = err;
    if (rec === top) {
      // A top-level trap/exit is the program's outcome; do not drain.
      settleDone(() => s.doneReject(asError(err)));
      return;
    }
    if (!rec.awaited) s.failures.add(rec);
    wakeWaiters(rec);
    yieldTurn();
  }

  // --- abstract suspension intrinsics (host import implementations) ---

  // task_create(closure) -> state : eager-enqueue, do NOT run the body now.
  function taskCreate(closure) {
    const task = new TaskState(++s.started, closure);
    s.runnable.push({ kind: "start", task });
    // The task that has the turn keeps it until it parks/completes, at which
    // point yieldTurn() starts this body. No synchronous start here.
    return task;
  }

  // Whether the task has ended. Whoever asks gets to know its failure, if there is one.
  function hasEnded(task) {
    if (task.state === "failed") s.failures.delete(task);
    return task.state === "failed" || task.state === "done";
  }

  function resultOf(ended) {
    if (ended.state === "failed") throw asError(ended.error);
    return ended.result;
  }

  const tryResultOf = (ended) =>
    ended.state === "failed" ? tryFailResult(ended.error) : { kind: "ok", value: ended.result };

  // suspend_await(target) -> anyref
  async function suspendAwait(target) {
    if (hasEnded(target)) return resultOf(target);
    target.awaited = true;
    const caller = s.current;
    s.blockedOnTask++;
    const p = new Promise((resolve, reject) => {
      target.waiters.push({ task: caller, resolve, reject });
    });
    yieldTurn();
    return p;
  }

  // suspend_try_await(target) -> anyref : like suspend_await, but a task
  // failure is returned as an Err-shaped discriminant object instead of
  // re-thrown. The caller parks until the target settles, then inspects the
  // result with try_await_is_ok / try_await_ok_value / try_await_err_message.
  // Marking the target `awaited` suppresses the unawaited-failure drain so a
  // recovered task is not also surfaced as the program's failure.
  async function suspendTryAwait(target) {
    if (hasEnded(target)) return tryResultOf(target);
    target.awaited = true;
    const caller = s.current;
    s.blockedOnTask++;
    const p = new Promise((resolve, reject) => {
      target.waiters.push({ task: caller, resolve, reject, tryMode: true });
    });
    yieldTurn();
    return p;
  }

  function tryAwaitIsOk(result) {
    return result?.kind === "ok" ? 1 : 0;
  }

  function tryAwaitOkValue(result) {
    if (result?.kind !== "ok") throw new Error("Task.try_await: failed result has no value");
    return result.value;
  }

  function tryAwaitErrMessage(result) {
    if (result?.kind !== "err") throw new Error("Task.try_await: ok result has no error message");
    return encodeString(bridge, result.message);
  }

  // suspend_yield() -> void : re-enqueue at the back of the runnable queue.
  function suspendYield() {
    const caller = s.current;
    return new Promise((resolve) => {
      enqueueResume(caller, resolve);
      yieldTurn();
    });
  }

  function schedulerAwareHost(caller, op) {
    s.pendingHost++;
    const p = new Promise((resolve, reject) => {
      Promise.resolve()
        .then(op)
        .then(
          (value) => {
            s.pendingHost--;
            s.runnable.push({ kind: "resume", task: caller, fire: () => resolve(value) });
            schedule();
          },
          (err) => {
            s.pendingHost--;
            s.runnable.push({ kind: "resume", task: caller, fire: () => reject(asError(err)) });
            schedule();
          },
        );
    });
    yieldTurn();
    return p;
  }

  function wrapHostSuspending(op) {
    return (...args) => {
      const caller = s.current;
      return schedulerAwareHost(caller, () => op(...args));
    };
  }

  function enqueueResume(task, resolve, value) {
    s.runnable.push({ kind: "resume", task, fire: () => resolve(value) });
  }

  function wakeChannelWaiter(waiter, value) {
    s.blockedOnChannel--;
    enqueueResume(waiter.task, waiter.resolve, value);
  }

  const channelNew = () => new ChannelState(0);

  function channelBounded(capacity) {
    const cap = Number(capacity);
    if (!Number.isInteger(cap) || cap < 1) {
      throw new Error("Channel.bounded: capacity must be >= 1");
    }
    return new ChannelState(cap);
  }

  // The answer to a send that need not wait, otherwise undefined.
  function sendAtOnce(ch, value) {
    if (ch.closed) return false;

    const receiver = ch.recvQ.shift();
    if (receiver) {
      wakeChannelWaiter(receiver, { kind: "value", value });
      return true;
    }

    if (ch.capacity > 0 && ch.buffer.length < ch.capacity) {
      ch.buffer.push(value);
      return true;
    }
    return undefined;
  }

  function channelSend(ch, value) {
    const sent = sendAtOnce(ch, value);
    if (sent !== undefined) return sent;

    const caller = s.current;
    s.blockedOnChannel++;
    const p = new Promise((resolve) => {
      ch.sendQ.push({ task: caller, value, resolve });
    });
    yieldTurn();
    return p;
  }

  // The answer to a receive that need not wait, otherwise undefined.
  function recvAtOnce(ch) {
    if (ch.buffer.length > 0) {
      const value = ch.buffer.shift();
      const sender = ch.sendQ.shift();
      if (sender) {
        if (ch.closed) {
          wakeChannelWaiter(sender, false);
        } else {
          ch.buffer.push(sender.value);
          wakeChannelWaiter(sender, true);
        }
      }
      return { kind: "value", value };
    }

    const sender = ch.sendQ.shift();
    if (sender) {
      wakeChannelWaiter(sender, true);
      return { kind: "value", value: sender.value };
    }

    if (ch.closed) return { kind: "closed" };
    return undefined;
  }

  function channelRecv(ch) {
    const received = recvAtOnce(ch);
    if (received !== undefined) return received;

    const caller = s.current;
    s.blockedOnChannel++;
    const p = new Promise((resolve) => {
      ch.recvQ.push({ task: caller, resolve });
    });
    yieldTurn();
    return p;
  }

  function channelClose(ch) {
    if (ch.closed) return;
    ch.closed = true;

    for (;;) {
      const receiver = ch.recvQ.shift();
      if (!receiver) break;
      wakeChannelWaiter(receiver, { kind: "closed" });
    }
    for (;;) {
      const sender = ch.sendQ.shift();
      if (!sender) break;
      wakeChannelWaiter(sender, false);
    }
  }

  function channelRecvIsValue(result) {
    return result?.kind === "value" ? 1 : 0;
  }

  function channelRecvValue(result) {
    if (result?.kind !== "value") throw new Error("Channel.recv: closed result has no value");
    return result.value;
  }

  // The operations that may suspend, for an export of a library, which cannot.
  s.plainImports = {
    suspend_await(task) {
      if (hasEnded(task)) return resultOf(task);
      throw library.cannotWait("Task.await");
    },
    suspend_try_await(task) {
      if (hasEnded(task)) return tryResultOf(task);
      throw library.cannotWait("Task.try_await");
    },
    suspend_yield() {
      throw library.cannotWait("Task.yield");
    },
    channel_send(ch, value) {
      const sent = sendAtOnce(ch, value);
      if (sent !== undefined) return sent;
      throw library.cannotWait("Channel.send");
    },
    channel_recv(ch) {
      const received = recvAtOnce(ch);
      if (received !== undefined) return received;
      throw library.cannotWait("Channel.recv");
    },
  };

  s.imports = {
    task_create: taskCreate,
    suspend_await: new WebAssembly.Suspending(suspendAwait),
    suspend_try_await: new WebAssembly.Suspending(suspendTryAwait),
    try_await_is_ok: tryAwaitIsOk,
    try_await_ok_value: tryAwaitOkValue,
    try_await_err_message: tryAwaitErrMessage,
    suspend_yield: new WebAssembly.Suspending(suspendYield),
    channel_new: channelNew,
    channel_bounded: channelBounded,
    channel_send: new WebAssembly.Suspending(channelSend),
    channel_recv: new WebAssembly.Suspending(channelRecv),
    channel_recv_is_value: channelRecvIsValue,
    channel_recv_value: channelRecvValue,
    channel_close: channelClose,
    is_same_host_object: Object.is,
  };

  s.wrapHostSuspending = (op) => new WebAssembly.Suspending(wrapHostSuspending(op));

  s.schedule = schedule;
  s.runTopLevel = () => { s.current = top; };
  s.isInSpawnedTask = () => s.current !== top;
  s.onTopLevelComplete = () => onComplete(top, undefined);
  s.onTopLevelFail = (e) => onFail(top, e);
  return s;
}

/** True if the module imports any operation from the "task" module. */
function moduleNeedsTasks(wasmModule) {
  try {
    return WebAssembly.Module.imports(wasmModule).some((imp) => imp.module === "task");
  } catch {
    // Import introspection unavailable (e.g. Safari on GC modules). Fall back to
    // the export side: the compiler emits the `__task_run` export iff the module
    // uses task operations, so it's an equivalent signal that survives when
    // `Module.imports` does not. If exports are unavailable too, report
    // "unknown" so the JSPI async path can provision the internal task imports
    // before the Safari LinkError retry path mistakes them for user externs.
    try {
      return WebAssembly.Module.exports(wasmModule).some((e) => e.name === "__task_run");
    } catch {
      return null;
    }
  }
}

// ---------------------------------------------------------------------------
// Wasm preparation (shared by sync and async paths)
// ---------------------------------------------------------------------------

function prepareWasm(wasmBytes, opts, end, { jspi = false, library = null } = {}) {
  const {
    programPath = "<memory>.wasm",
    guestArgs = [],
    cwd = "/",
    env = {},
    stdout,
    stderr,
    host,
    imports = {},
    rendererWasm,
    childTrapHandler,
    module,
    testRun = null,
    ownCommand,
  } = opts;

  if (!host) {
    throw new Error("runWasmBytes: host adapter is required (see node_host.mjs)");
  }

  const b = instantiateBridge();
  const runtime = {
    end,
    programArgs: [programPath, ...guestArgs],
    cwd,
    env,
    stdout,
    stderr,
    stdinEof: false,
    host,
    imports,
    // Renderer bytes let this instance's run_wasm import render a child trap
    // (set by the CLI main for the boot instance).
    rendererWasm,
    // True for a child launched with a trap handler: its `error` import must not
    // pre-print, leaving the boundary handler as the sole printer.
    suppressErrorPrint: !!childTrapHandler,
    // What is known of the test that this run is, see runTest. A program that it starts itself is an ordinary one again.
    testRun,
    // How `twk` is started, which `twk test` does for the runs of its programs.
    ownCommand,
    testPrograms: [],
  };

  const hostImports = makeHostImports(b, runtime);
  const mainModule = module ?? new WebAssembly.Module(wasmBytes);
  const externMeta = readExternMeta(mainModule);

  // Install task imports before auto-bridging so the internal task namespace is
  // recognized as host-provided rather than treated as unresolved user externs.
  // JSPI runtimes get the cooperative scheduler. Non-JSPI runtimes get stubs
  // that throw only if Task/Channel operations are actually called; this lets
  // src/compiler modules that merely import task symbols still run synchronous
  // commands in browsers without WebAssembly.Suspending/promising.
  const taskNeed = moduleNeedsTasks(mainModule);
  const taskNeedUnknown = taskNeed === null;
  const needsTasks = taskNeed === true;
  let scheduler = null;
  if (needsTasks || taskNeedUnknown) {
    if (jspi) {
      scheduler = createTaskScheduler(b, end, library, opts.eventLoop);
      runtime.scheduler = scheduler;
      hostImports.task = scheduler.imports;
    } else {
      hostImports.task = makeTaskUnavailableImports();
    }
  }

  // Provide host-callback imports (twinkle.lib.cb_*) before auto-bridging so
  // fn-typed lib-export params are recognized as host-provided. Inert unless the
  // module is a lib build with callback params.
  const exportMeta = readExportMeta(mainModule);
  const callbackRegistry = makeCallbackRegistry();
  provideCallbackImports(hostImports, exportMeta, b, callbackRegistry, end);
  if (library) library.mayExit = !!externMeta.twinkle_runtime?.exit;

  autoBridgeExternImports(mainModule, hostImports, b, jspi, imports, externMeta, scheduler, library);
  checkHostAbi(mainModule, externMeta);
  if (library) provideLibraryWaits(library, hostImports, jspi, scheduler, b, runtime);

  return {
    mainModule,
    hostImports,
    b,
    runtime,
    imports,
    externMeta,
    exportMeta,
    callbackRegistry,
    jspi,
    needsTasks,
    scheduler,
  };
}

function joinBytes(parts) {
  const all = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
  let at = 0;
  for (const part of parts) {
    all.set(part, at);
    at += part.length;
  }
  return all;
}

// What a program wrote, which can be anything.
const processText = (bytes) => new TextDecoder("utf-8", { ignoreBOM: true }).decode(bytes);

const sleepFor = (end) => (ms) => new Promise((resolve) => {
  const timer = setTimeout(() => {
    isOver();
    resolve();
  }, Number(ms) > 0 ? Number(ms) : 0);
  const isOver = end.onEnd(() => clearTimeout(timer));
});

// How an import that may suspend is made from a function that returns a Promise. With tasks,
// others run in the meantime.
const suspendingWith = (scheduler) => (op) =>
  scheduler ? scheduler.wrapHostSuspending(op) : new WebAssembly.Suspending(op);

// The operations of the runtime itself that wait: in a library, exports use them too.
function provideLibraryWaits(library, hostImports, jspi, scheduler, b, runtime) {
  const rt = hostImports.twinkle_runtime;
  const unavailable = rt.sleep;
  rt.sleep = (ms) => {
    if (library.inExport) throw library.cannotWait("sleep");
    return unavailable(ms);
  };
  if (!jspi) {
    library.callsHost = true;
    return;
  }
  const waits = [
    {
      module: "twinkle_runtime",
      name: "sleep",
      bindings: [{ plain: rt.sleep, suspending: suspendingWith(scheduler)(sleepFor(runtime.end)) }],
    },
  ];
  for (const [name, op] of Object.entries({ ...netWaits(b, runtime), ...httpWaits(b, runtime) })) {
    const plain = () => { throw library.cannotWait(name.replace("_", ".")); };
    waits.push({ module: "twinkle_runtime", name, bindings: [{ plain, suspending: suspendingWith(scheduler)(op) }] });
  }
  if (scheduler) {
    library.scheduler = scheduler;
    for (const [name, plain] of Object.entries(scheduler.plainImports)) {
      waits.push({ module: "task", name, bindings: [{ plain, suspending: scheduler.imports[name] }] });
    }
  }
  library.addExterns(waits, hostImports);
}

// ---------------------------------------------------------------------------
// Public API — synchronous
// ---------------------------------------------------------------------------

// What an error says to the program, or to who runs it. Engines have their own words for a full stack and for a quotient that is too
// large, and a program is the same on all of them, and as a native one.
function messageOfFailure(e) {
  if (e && e.twinkleMessage === undefined) {
    const said = e.message ?? "";
    if (/^(Maximum call stack size exceeded|too much recursion)/.test(said)) return "stack overflow";
    // There is only one such division.
    if (/^(divide result unrepresentable|integer overflow)/i.test(said)) return "-9223372036854775808 / -1 does not fit an `Int`";
  }
  return (e && (e.twinkleMessage ?? e.message)) ?? "runtime error";
}

// Normalize a caught child error into the renderer's trap-info shape. The host
// `error` import tags its throw with the raw `twinkleMessage`; native wasm traps
// (div0, OOB, unreachable) only carry V8's `.message`. A missing `.stack` is a
// normal input the renderer degrades on, not an error.
function trapInfoFromError(e) {
  return {
    stack: (e && e.stack) ?? "",
    message: messageOfFailure(e),
  };
}

// The renderer library is pure and instance-independent, so one lazily-loaded
// instance serves every child trap in a process.
let cachedRendererLib = null;

// Synchronous, non-task library loader — a sync core of `loadLibBytes` for the
// renderer, which runs no tasks and suspends on nothing. Instantiation and
// `__twinkle_start` are already synchronous; this just skips the JSPI/task
// awaiting the async loader needs.
function loadLibSync(wasmBytes, opts = {}) {
  const end = new ProgramEnd();
  const library = makeLibraryCalls(wasmBytes, end);
  const { mainModule, hostImports, b, runtime, imports, externMeta, exportMeta, callbackRegistry, jspi, scheduler } = prepareWasm(wasmBytes, opts, end, { library });
  const instance = instantiateWithExternRetry(mainModule, hostImports, b, jspi, imports, externMeta, scheduler, library);
  runtime.instance = instance;
  if (instance.exports.__twinkle_start) {
    instance.exports.__twinkle_start();
  }

  return libraryExports(instance, exportMeta, b, callbackRegistry, library);
}

// Render a child trap through the renderer library, loaded lazily from the
// bytes the CLI main handed the boot instance.
function renderChildTrace(runtime, childBytes, stack, message, sourceRoot) {
  if (!cachedRendererLib) {
    cachedRendererLib = loadLibSync(runtime.rendererWasm, {
      programPath: "<renderer>.wasm",
      guestArgs: [],
      cwd: runtime.cwd,
      env: runtime.env,
      stdout: runtime.stdout,
      stderr: runtime.stderr,
      host: runtime.host,
      imports: {},
    });
  }
  return cachedRendererLib.render_runtime_trace(childBytes, stack, message, sourceRoot);
}

// V8 keeps ten frames by itself, and most of them can be those of the prelude. The renderer decides how many to show, and
// knows this number (src/lib/debug/trace.tw).
function keepWholeStacks() {
  Error.stackTraceLimit = 1000;
}

// Opt-in child-trap handler installed by the `run_wasm` import when a renderer
// is available. It renders the trace, prints it once to stderr, and yields a
// nonzero exit code. Without a renderer it returns undefined, so the runner
// re-throws exactly as before (embeddable/web unaffected).
function makeChildTrapHandler(runtime, sourceRoot) {
  if (!runtime.rendererWasm) return undefined;
  keepWholeStacks();
  return (trapInfo, childBytes) => {
    let out;
    try {
      out = renderChildTrace(runtime, childBytes, trapInfo.stack, trapInfo.message, sourceRoot);
    } catch (_) {
      // Best-effort boundary: if rendering itself fails, fall back to the raw
      // message rather than losing the failure entirely.
      write(runtime.stderr, (trapInfo.message || "runtime error") + "\n");
      return 1;
    }
    write(runtime.stderr, out + "\n");
    return 1;
  };
}

/** The bytes and the options for a program that this one starts, from the arguments of `run_wasm`. */
function childProgram(b, runtime, [bytesRef, argvRef, srcRootRef]) {
  const [programPath, ...guestArgs] = decodeStringArray(b, argvRef);
  const sourceRoot = srcRootRef === undefined ? "" : decodeString(b, srcRootRef);
  return [decodeByteArray(b, bytesRef), {
    programPath: programPath ?? "<memory>.wasm",
    guestArgs,
    cwd: runtime.cwd,
    env: runtime.env,
    stdout: runtime.stdout,
    stderr: runtime.stderr,
    imports: runtime.imports,
    host: runtime.host,
    // Forward the renderer so a further-nested run_wasm renders its own
    // child against the right module (each level scopes its own handler).
    rendererWasm: runtime.rendererWasm,
    childTrapHandler: makeChildTrapHandler(runtime, sourceRoot),
  }];
}

/** The exit code of a program that did not reach its end. Throws the failure if nobody is there to show it. */
function codeAfterFailure(failure, wasmBytes, opts) {
  if (failure instanceof HostExit) return failure.code;
  if (opts.childTrapHandler) return opts.childTrapHandler(trapInfoFromError(failure), wasmBytes);
  throw failure;
}

export function runWasmBytes(wasmBytes, opts = {}) {
  const end = new ProgramEnd();
  const { mainModule, hostImports, b, runtime, imports, externMeta, jspi, scheduler } = prepareWasm(wasmBytes, opts, end);
  try {
    const instance = instantiateWithExternRetry(mainModule, hostImports, b, jspi, imports, externMeta, scheduler);
    runtime.instance = instance;
    // Boot-compiled modules export __twinkle_start instead of using a Wasm
    // start section. Stage0-compiled modules still use the start section and
    // run during instantiation above.
    if (instance.exports.__twinkle_start) {
      instance.exports.__twinkle_start();
    }
    return 0;
  } catch (e) {
    return codeAfterFailure(end.reason(e), wasmBytes, opts);
  }
}

// ---------------------------------------------------------------------------
// Public API — async (JSPI-aware)
// ---------------------------------------------------------------------------

// `int` is i64 at the wasm boundary, which crosses to JS as BigInt. Accept
// either a Number or a BigInt as an argument (coercing to BigInt for the call),
// but return the BigInt unchanged so no precision is lost — the host downcasts
// to Number itself when it knows the value fits.
// Native ABI tag for a lib marshal descriptor, mirroring the boot `cb_sig_key`
// so a callback's guest constructor/import names line up.
function libNativeTag(kind) {
  if (kind && typeof kind === "object" && kind.kind === "fn") return "fn";
  switch (kind) {
    case "int": return "i64";
    case "float": return "f64";
    case "bool": return "i32";
    case "byte": return "i32";
    case "str": return "str";
    case "void": return "void";
    default: return "any";
  }
}

// Distinct-signature key for a callback descriptor, matching boot `cb_sig_key`.
function cbKey(desc) {
  const args = (desc.args ?? []).map(libNativeTag).join("_");
  return `${args}__${libNativeTag(desc.ret)}`;
}

// A record with one field is its field in the guest, and a record for the host. These go from one to
// the other: the descriptor of what the guest has, the value for the guest, and the value for JS.
function heldDesc(desc) {
  return desc?.kind === "field" ? heldDesc(desc.of) : desc;
}

function fieldOf(value, desc) {
  return desc?.kind === "field" ? fieldOf(value[desc.name], desc.of) : value;
}

function asRecord(value, desc) {
  return desc?.kind === "field" ? { [desc.name]: asRecord(value, desc.of) } : value;
}

// `b` is the embedded bridge, used to marshal String (a guest GC ref) across the
// boundary — the same path the extern "str" marshalling uses. `instance` and
// `registry` are only needed for `fn`-typed (callback) args, where a JS callback
// is registered and turned into a guest closure guest-side. `ids` is retained as
// an optional collector for callers that want explicit lifetime management.
function coerceLibArg(value, desc, b, instance, registry, ids) {
  const kind = heldDesc(desc);
  value = fieldOf(value, desc);
  if (kind && typeof kind === "object") {
    if (kind.kind === "fn") {
      const cbid = registry.add(value);
      if (ids) ids.push(cbid);
      return instance.exports["__lib_make_cb_" + cbKey(kind)](cbid);
    }
    return jsToGuest(value, kind, b, instance, true); // vec / dict / rec
  }
  switch (kind) {
    case "int": return typeof value === "bigint" ? value : BigInt(value);
    case "float": return Number(value);
    case "bool": return value ? 1 : 0;
    case "byte": return Number(value) & 0xff;
    case "void": return undefined;
    case "str": return encodeString(b, String(value));
    default: return value;
  }
}

function coerceLibReturn(value, kind, b, instance) {
  if (kind?.kind === "field") {
    return asRecord(coerceLibReturn(value, heldDesc(kind), b, instance), kind);
  }
  if (kind && typeof kind === "object") {
    return guestToJs(value, kind, b, instance); // vec / dict / rec
  }
  switch (kind) {
    case "int": return value;
    case "float": return Number(value);
    case "bool": return !!value;
    case "byte": return Number(value) & 0xff;
    case "void": return undefined;
    case "str": return decodeString(b, value);
    default: return value;
  }
}

// Marshal a scalar leaf that lives *inside* a flat-array tree, where it is a
// boxed GC ref (BoxedInt / BoxedFloat / i31 / String) rather than a raw wasm
// value. Compounds recurse back through guestToJs / jsToGuest.
function boxedGuestToJs(ref, kind, b) {
  switch (kind) {
    case "int": return b.boxed_int_get(ref);
    case "float": return b.boxed_float_get(ref);
    case "bool": return !!b.i31_get(ref);
    case "byte": return b.i31_get(ref);
    case "void": return undefined;
    case "str": return decodeString(b, ref);
    default: return ref;
  }
}

function boxedJsToGuest(value, kind, b) {
  switch (kind) {
    case "int": return b.boxed_int_new(typeof value === "bigint" ? value : BigInt(value));
    case "float": return b.boxed_float_new(Number(value));
    case "bool": return b.i31_new(value ? 1 : 0);
    case "byte": return b.i31_new(Number(value) & 0xff);
    case "void": return b.i31_new(0);
    case "str": return encodeString(b, String(value));
    default: return value;
  }
}

function guestElemToJs(ref, desc, b, instance) {
  if (desc?.kind === "field") {
    return asRecord(guestElemToJs(ref, heldDesc(desc), b, instance), desc);
  }
  return (desc && typeof desc === "object")
    ? guestToJs(ref, desc, b, instance)
    : boxedGuestToJs(ref, desc, b);
}

function jsElemToGuest(value, desc, b, instance, tracked = false) {
  if (desc?.kind === "field") {
    return jsElemToGuest(fieldOf(value, desc), heldDesc(desc), b, instance, tracked);
  }
  return (desc && typeof desc === "object")
    ? jsToGuest(value, desc, b, instance, tracked)
    : boxedJsToGuest(value, desc, b);
}

// Two records can share a name, so their helpers are named by id. A library built
// before descriptors had one uses the name.
function recId(desc) {
  return desc.id ?? desc.name;
}

// Convert a guest compound (its GC ref) into a plain JS value, walking the
// recursive descriptor in parallel with the flat-array tree the guest helpers
// produce. Extended for dict/rec in later tasks.
function guestToJs(ref, desc, b, instance) {
  if (desc.kind === "vec") {
    if (desc.elem?.kind === "field") {
      const held = guestToJs(ref, { kind: "vec", elem: heldDesc(desc.elem) }, b, instance);
      return Array.from(held, (value) => asRecord(value, desc.elem));
    }
    // A Vector<Byte> goes through linear memory in bulk rather than element by element.
    if (desc.elem === "byte") {
      return decodeByteArray(b, instance.exports.__lib_vec_to_array_byte(ref));
    }
    const flat = instance.exports.__lib_vec_to_array(ref);
    const n = b.array_len(flat);
    const out = new Array(n);
    for (let i = 0; i < n; i++) {
      out[i] = guestElemToJs(b.array_get(flat, i), desc.elem, b, instance);
    }
    return out;
  }
  if (desc.kind === "rec") {
    const flat = instance.exports["__lib_read_rec_" + recId(desc)](ref);
    const out = {};
    for (let i = 0; i < desc.fields.length; i++) {
      const [fname, fdesc] = desc.fields[i];
      out[fname] = guestElemToJs(b.array_get(flat, i), fdesc, b, instance);
    }
    return out;
  }
  if (desc.kind === "dict") {
    const keysArr = instance.exports.__lib_dict_keys(ref);
    const n = b.array_len(keysArr);
    const stringKeys = desc.key === "str";
    const out = stringKeys ? {} : new Map();
    for (let i = 0; i < n; i++) {
      const keyRef = b.array_get(keysArr, i);
      const jsKey = guestElemToJs(keyRef, desc.key, b, instance);
      const jsVal = guestElemToJs(instance.exports.__lib_dict_get(ref, keyRef), desc.val, b, instance);
      if (stringKeys) out[jsKey] = jsVal;
      else out.set(jsKey, jsVal);
    }
    return out;
  }
  if (desc.kind === "fn") {
    // A returned guest closure becomes a callable JS function, invoked through
    // the universal funcref via __lib_apply. Args are boxed into a flat array;
    // the boxed result is unmarshalled per the return descriptor.
    const closureRef = ref;
    const argDescs = desc.args ?? [];
    return (...jsArgs) => {
      const argsArr = b.array_new(argDescs.length);
      for (let i = 0; i < argDescs.length; i++) {
        b.array_set(argsArr, i, jsElemToGuest(jsArgs[i], argDescs[i], b, instance));
      }
      const resultRef = instance.exports.__lib_apply(closureRef, argsArr);
      return guestElemToJs(resultRef, desc.ret, b, instance);
    };
  }
  return ref;
}

// Build a guest compound (its GC ref) from a plain JS value. The guest may write a vector in
// place as long as nothing else leads to it. It keeps track of that for arguments and their
// fields (`tracked`), but not for what is in a vector or dict.
function jsToGuest(value, desc, b, instance, tracked = false) {
  if (desc.kind === "vec") {
    if (desc.elem?.kind === "field") {
      const held = Array.from(value, (element) => fieldOf(element, desc.elem));
      return jsToGuest(held, { kind: "vec", elem: heldDesc(desc.elem) }, b, instance, tracked);
    }
    // A Vector<Byte> is bulk-copied through linear memory (childBytes can be
    // multi-MB); other element types box one ref per element.
    const flat = desc.elem === "byte"
      ? makeByteArray(b, value)
      : (() => {
        const a = b.array_new(value.length);
        for (let i = 0; i < value.length; i++) {
          b.array_set(a, i, jsElemToGuest(value[i], desc.elem, b, instance));
        }
        return a;
      })();
    // With the type alone deciding how a vector is stored, some have a form of their own.
    const typed = { int: "_i64", bool: "_bool", float: "_f64", byte: "_byte" }[desc.elem];
    const build = tracked ? "__lib_vec_owned_from_array" : "__lib_vec_from_array";
    return (instance.exports[build + typed] ?? instance.exports.__lib_vec_from_array)(flat);
  }
  if (desc.kind === "rec") {
    const flat = b.array_new(desc.fields.length);
    for (let i = 0; i < desc.fields.length; i++) {
      const [fname, fdesc] = desc.fields[i];
      b.array_set(flat, i, jsElemToGuest(value[fname], fdesc, b, instance, tracked));
    }
    return instance.exports["__lib_make_rec_" + recId(desc)](flat);
  }
  if (desc.kind === "dict") {
    let d = instance.exports.__lib_dict_new();
    const entries = value instanceof Map ? value.entries() : Object.entries(value);
    for (const [k, v] of entries) {
      const keyRef = jsElemToGuest(k, desc.key, b, instance);
      const valRef = jsElemToGuest(v, desc.val, b, instance);
      d = instance.exports.__lib_dict_set(d, keyRef, valRef);
    }
    return d;
  }
  return value;
}

// A monotonic callback registry: JS callbacks are registered under an id passed
// to the guest closure's env. Registered callbacks live for the loaded library's
// lifetime so guest closures returned from an export can safely capture them.
function makeCallbackRegistry() {
  return {
    next: 1,
    map: new Map(),
    add(fn) {
      const id = this.next++;
      this.map.set(id, fn);
      return id;
    },
    get(id) {
      return this.map.get(id);
    },
    drop(id) {
      this.map.delete(id);
    },
  };
}

// Provide a `twinkle.lib.cb_<key>` host import for every distinct callback
// signature that appears in an export's params. The import looks up the JS
// callback by cbid, marshals guest args → JS and the return JS → guest.
function provideCallbackImports(hostImports, exportMeta, b, registry, end) {
  const seen = new Set();
  for (const meta of exportMeta) {
    for (const desc of (meta.args ?? []).map(heldDesc)) {
      if (!desc || typeof desc !== "object" || desc.kind !== "fn") continue;
      const key = cbKey(desc);
      if (seen.has(key)) continue;
      seen.add(key);
      const argKinds = desc.args ?? [];
      hostImports["twinkle.lib"] = hostImports["twinkle.lib"] ?? {};
      hostImports["twinkle.lib"]["cb_" + key] = (cbid, ...nativeArgs) => {
        const jsFn = registry.get(cbid);
        const jsArgs = nativeArgs.map((a, i) => coerceLibReturn(a, argKinds[i], b));
        const result = jsFn(...jsArgs);
        end.check();
        return desc.ret === "void" ? undefined : coerceLibArg(result, desc.ret, b);
      };
    }
  }
}

// The exports of a loaded library as JS values and functions.
function libraryExports(instance, exportMeta, b, registry, library) {
  library.swapUpdates = instance.exports.__cells_in_update ?? null;
  // A closure that the library returned runs its code through __lib_apply.
  const guest = { exports: { ...instance.exports } };
  if (guest.exports.__lib_apply) guest.exports.__lib_apply = library.asExport(guest.exports.__lib_apply);

  const lib = {};
  for (const meta of exportMeta) {
    const wasmName = meta.wasmName ?? meta.wasm_name ?? meta.name;
    if (typeof instance.exports[wasmName] !== "function") continue;
    const fn = library.asExport(instance.exports[wasmName]);
    if (meta.kind === "value") {
      lib[meta.name] = coerceLibReturn(fn(), meta.ret, b, guest);
    } else {
      lib[meta.name] = (...args) => {
        const coerced = (meta.args ?? []).map(
          (kind, i) => coerceLibArg(args[i], kind, b, guest, registry),
        );
        return coerceLibReturn(fn(...coerced), meta.ret, b, guest);
      };
    }
  }
  Object.defineProperty(lib, "instance", { value: instance, enumerable: false });
  return lib;
}

export async function loadLibBytes(wasmBytes, opts = {}) {
  const end = new ProgramEnd();
  const library = makeLibraryCalls(wasmBytes, end);
  const { mainModule, hostImports, b, runtime, imports, externMeta, exportMeta, callbackRegistry, jspi, needsTasks, scheduler } = prepareWasm(wasmBytes, opts, end, { jspi: hasJspi, library });

  const instance = instantiateWithExternRetry(mainModule, hostImports, b, jspi, imports, externMeta, scheduler, library);
  runtime.instance = instance;
  const runsTasks = !!scheduler && (needsTasks || typeof instance.exports.__task_run === "function");

  const start = instance.exports.__twinkle_start;
  if (runsTasks) {
    scheduler.promisingTaskRun = WebAssembly.promising(instance.exports.__task_run);
    scheduler.swapUpdates = instance.exports.__cells_in_update ?? null;
    scheduler.runTopLevel();
    (start ? WebAssembly.promising(start)() : Promise.resolve())
      .then(scheduler.onTopLevelComplete, scheduler.onTopLevelFail);
  }
  try {
    if (runsTasks) await scheduler.done;
    else if (start) await (hasJspi ? WebAssembly.promising(start)() : start());
  } catch (e) {
    end.reach();
    throw end.reason(e);
  }
  if (runsTasks) scheduler.loaded = true;

  return libraryExports(instance, exportMeta, b, callbackRegistry, library);
}

export async function runWasmBytesAsync(wasmBytes, opts = {}) {
  const end = new ProgramEnd();
  // The program that runs this one may end before it.
  const isOver = opts.runBy?.onEnd(() => end.reach());
  const { mainModule, hostImports, b, runtime, imports, externMeta, jspi, needsTasks, scheduler } = prepareWasm(wasmBytes, opts, end, { jspi: hasJspi });

  if (hasJspi) {
    const suspendHost = suspendingWith(scheduler);

    // sleep, the stdin reads, and run_wasm are twinkle_runtime imports whose
    // synchronous stubs were installed by makeHostImports. autoBridgeExternImports
    // (in prepareWasm) saw those stubs already present and skipped them, so the
    // suspending versions installed here — after bridging, before instantiation —
    // become what the module links against. The stubs already return the exact
    // wire types the extern signatures expect ($Array for byte vectors, raw i64
    // for sleep), so bypassing the extern bridge's marshalling is correct.
    const rt = hostImports.twinkle_runtime;

    rt.sleep = suspendHost(sleepFor(end));
    for (const [name, op] of Object.entries({ ...netWaits(b, runtime), ...httpWaits(b, runtime) })) rt[name] = suspendHost(op);

    // Wrap stdin reads as suspending imports so the event loop stays free while
    // Twinkle waits for LSP input. Keep chunk and timeout reads on the same
    // stream-based path; mixing process.stdin.read() with fs.readSync(0, ...)
    // can strand bytes in Node's stream buffer.
    rt.stdin_read_chunk = suspendHost(
      async (maxBytes) =>
        makeByteArray(b, await runtime.host.readStdinAsync(maxBytes, 2147483647, runtime)),
    );
    rt.stdin_read_timeout = suspendHost(
      async (maxBytes, timeoutMs) =>
        makeByteArray(b, await runtime.host.readStdinAsync(maxBytes, timeoutMs, runtime)),
    );

    // The failure, or "", the exit code and what the program wrote.
    rt.run_process = suspendHost(async (wordsRef, folderRef, envRef) => {
      const [command, ...args] = decodeStringArray(b, wordsRef);
      const cwd = runtime.host.resolvePath(runtime.cwd, decodeString(b, folderRef));
      const pairs = decodeStringArray(b, envRef);
      const env = { ...runtime.env };
      for (let i = 0; i < pairs.length; i += 2) env[pairs[i]] = pairs[i + 1];
      if (!runtime.host.runProcess) return makeStringArray(b, ["programs cannot be started here"]);
      try {
        const { code, stdout, stderr } = await runtime.host.runProcess(command, args, { cwd, env }, end);
        return makeStringArray(b, ["", `${code}`, processText(stdout), processText(stderr)]);
      } catch (e) {
        return makeStringArray(b, [spawnFailure(e)]);
      }
    });

    // Wrap run_wasm as a suspending import so child programs can themselves use
    // JSPI suspending imports. In task-enabled programs this also preserves the
    // scheduler's single-resume discipline.
    rt.run_wasm = suspendHost(async (...refs) => {
      const [bytes, opts] = childProgram(b, runtime, refs);
      return BigInt(await runWasmBytesAsync(bytes, { ...opts, runBy: end }));
    });

    // One run of a test program, see runTest. Gives the exit code, the report of a failure, how many tests passed,
    // failed and were left out, or "" if the program says nothing about that, and what a single test printed. The output of a whole
    // program is shown as it comes. Then what the program says about the times of its tests, and how long the run took and its process worked.
    // If somebody interrupts `twk`, only the code to end with.
    rt.run_test = suspendHost(async (programRef, testRef) => {
      const test = Number(testRef);
      const { TestProgram } = await runtime.host.openTests();
      const entry = runtime.testPrograms[Number(programRef)];
      if (!(entry[0] instanceof TestProgram)) entry[0] = new TestProgram(runtime.ownCommand, ...entry);
      const printed = [];
      const { interrupted, code, report, counts, times, took } = await entry[0].run(test, (isError, bytes) => {
        if (test === WHOLE_PROGRAM) (isError ? runtime.stderr : runtime.stdout).write(bytes);
        else printed.push(bytes);
      });
      if (interrupted) return makeStringArray(b, [`${interrupted}`]);
      if (test === WHOLE_PROGRAM) entry[0].close();
      return makeStringArray(b, [`${code}`, report, counts, processText(joinBytes(printed)), times, took]);
    });
  }

  try {
    const instance = instantiateWithExternRetry(mainModule, hostImports, b, jspi, imports, externMeta, scheduler);
    runtime.instance = instance;
    if (instance.exports.__twinkle_start) {
      const runsTasks = !!scheduler && (needsTasks || typeof instance.exports.__task_run === "function");
      if (runsTasks) {
        // Stackful task path: drive top-level (pseudo-task 0) and the spawned
        // task bodies through the cooperative scheduler.
        scheduler.promisingTaskRun = WebAssembly.promising(instance.exports.__task_run);
        scheduler.swapUpdates = instance.exports.__cells_in_update ?? null;
        const start = WebAssembly.promising(instance.exports.__twinkle_start);
        scheduler.runTopLevel();
        start().then(scheduler.onTopLevelComplete, scheduler.onTopLevelFail);
        await scheduler.done;
      } else if (hasJspi) {
        const start = WebAssembly.promising(instance.exports.__twinkle_start);
        await start();
      } else {
        instance.exports.__twinkle_start();
      }
    }
    return 0;
  } catch (e) {
    return codeAfterFailure(end.reason(e), wasmBytes, opts);
  } finally {
    end.reach();
    isOver?.();
  }
}

/**
 * One run of a test program: that of the test `opts.test`, or of the whole program, which is WHOLE_PROGRAM. It gets an instance of
 * its own, so nothing is left of the runs before it. The result has the exit code, the report of a failure as text, and `counts` and
 * `times`, see the import `tests_ran`.
 */
export async function runTest(wasmBytes, { test, sourceRoot, ...opts }) {
  keepWholeStacks();
  const testRun = { test, counts: "", times: "" };
  let report = "";
  const code = await runWasmBytesAsync(wasmBytes, {
    ...opts,
    testRun,
    childTrapHandler: ({ message, stack }) => {
      report = opts.rendererWasm ? renderChildTrace(opts, wasmBytes, stack, message, sourceRoot) : `error: ${message}`;
      return 1;
    },
  });
  return { code, report, counts: testRun.counts, times: testRun.times };
}
