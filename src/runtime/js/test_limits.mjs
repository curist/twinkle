// The limits of a test block on Wasm. The native ones are in src/runtime/c/twinkle_test_limits.h, where the same is said about them, and tests_check.py compares both. Here
// nobody knows where a test hangs: V8 tells no other process which tasks wait, and cannot be asked while Wasm runs in a loop.

import { spawn } from "node:child_process";
import { availableParallelism } from "node:os";

/** In ms: of processor time of its process, and by the clock. There is no way to set them: tests of ours run a copy of this folder with others. */
export const TEST_LIMITS = Object.freeze({ work: 10000, clock: 60000 });

// `ps` needs a few of these itself.
const LEAST_PAUSE = 100;

/** The ms in `[[days-]hours:]minutes:seconds`, as `ps` shows them. */
export function msOfTime(text) {
  const [, days = 0, rest] = /^(?:(\d+)-)?([\d:.]+)$/.exec(text.trim()) ?? [];
  if (rest === undefined) return null;
  const seconds = rest.split(":").reduce((all, part) => 60 * all + Number(part), 0);
  return Math.round((86400 * days + seconds) * 1000);
}

// The ms that a process has worked. Nothing if it is gone, or if there is no `ps`, and then only the clock counts.
function workOf(pid) {
  return new Promise((resolve) => {
    let said = "";
    const ps = spawn("ps", ["-o", "time=", "-p", `${pid}`], { stdio: ["ignore", "pipe", "ignore"] });
    ps.stdout.on("data", (bytes) => said += bytes);
    ps.on("error", () => resolve(null));
    ps.on("close", () => resolve(msOfTime(said)));
  });
}

function duration(ms) {
  if (ms < 1000) return `${Math.floor(ms)} ms`;
  const tenths = Math.floor(ms / 100);
  return tenths % 10 ? `${Math.floor(tenths / 10)}.${tenths % 10} s` : `${tenths / 10} s`;
}

/** The report of a test that was stopped. The words are those of `tw_say_why_stopped`. */
export function whyStopped({ took, worked }, limits) {
  if (worked !== null && worked >= limits.work) return `error: stopped after ${duration(limits.work)} of work`;
  const first = `error: stopped after ${duration(limits.clock)}`;
  if (worked === null) return first;
  return worked < took / 4 ? `${first}. It worked for ${duration(worked)}, and waited the rest of the time` : `${first}. It worked for ${duration(worked)} of processor time`;
}

/** Calls `stop(report)` when the process reaches a limit. `workedBefore` is the work that is not that of the test. Gives a function that ends this. */
export function watchLimits(pid, workedBefore, limits, stop) {
  const began = performance.now();
  let timer = null, isOver = false;
  // No limit can be reached before all processors have worked for what is left.
  const wait = (took, worked) => {
    const least = Math.min(limits.clock - took, (limits.work - (worked ?? 0)) / availableParallelism());
    timer = setTimeout(look, Math.max(LEAST_PAUSE, least));
  };
  const look = async () => {
    const all = await workOf(pid);
    if (isOver) return;
    const took = performance.now() - began, worked = all === null ? null : Math.max(0, all - workedBefore);
    if (took >= limits.clock || (worked !== null && worked >= limits.work)) stop(whyStopped({ took, worked }, limits));
    else wait(took, worked);
  };
  wait(0, 0);
  return () => {
    isOver = true;
    clearTimeout(timer);
  };
}
