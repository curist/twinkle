"""Compile the managed binding in a disposable boot tree, then run real guests."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
REQUESTS = HERE.parent / "requests"
TWK = ROOT / "target/twk"
CLI = ["node", ROOT / "tools/js_runtime/node_main.mjs"]


def build(folder):
    boot = folder / "boot"
    shutil.copytree(ROOT / "boot", boot)
    for name in ("generate_core_lib.py", "without_tests.py", "npm/package.json"):
        dest = folder / "tools" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "tools" / name, dest)
    shutil.copytree(ROOT / "tools/native", folder / "tools/native")
    shutil.copy(REQUESTS / "acquisition.tw", boot / "stdlib")
    subprocess.run(["patch", "-p1", "-F", "0", "-i", HERE / "compiler.patch"],
                   cwd=boot, check=True)
    subprocess.run(["python3", folder / "tools/generate_core_lib.py"], check=True)
    wasm = folder / "compiler.wasm"
    subprocess.run([TWK, "lint", boot / "main.tw"], check=True)
    subprocess.run([TWK, "build", boot / "main.tw", "-o", wasm], check=True)
    os.environ["BOOT_WASM"] = str(wasm)
    os.environ.setdefault("TWINKLE_STORE", str(folder / "store"))
    os.environ.setdefault("CC", "clang")


def standard(name):
    return (REQUESTS / name).read_text().replace("use .acquisition", "use @std.acquisition")


def reject(entry, source, error, location):
    entry.write_text(source)
    p = subprocess.run([*CLI, "check", entry], text=True, capture_output=True)
    message = p.stdout + p.stderr
    if message.count("error:") != 1 or any(s in message for s in ("#start", "#finish", "#outcome")):
        raise AssertionError(message or source)
    if not p.returncode or error not in message or f"main.tw:{location}" not in message:
        raise AssertionError(message or source)


def negatives(entry):
    prefix = 'use .ticket\nplan := ticket.new(Cell.new("")).shared()\n'
    reject(entry, "with x := missing", "undefined variable", "1:11")
    for expr in ["plan.start()", "plan.start"]:
        reject(entry, prefix + "_ := " + expr, 'function `start`', "3:6")
    reject(entry, "use @std.acquisition\n_ := acquisition.start",
           "`start` of module `acquisition` is not `pub`", "2:18")
    reject(entry, prefix + "_ := plan.open", "opaque", "3:11")
    reject(entry, prefix + "with x := try plan", "try requires Option or Result", "3:11")
    reject(entry, prefix + "with x := plan\nwith y := x", "with expects an Acquisition", "4:11")
    (entry.parent / "acquisition.tw").write_text("""
pub opaque type Acquisition<R> = .{ x: R }
pub fn fake() Acquisition<Int> { .{ x: 0 } }
pub fn start(a: Acquisition<Int>) (Int, fn() Void) { (a.x, fn() {}) }
""")
    reject(entry, "use .acquisition\nwith x := acquisition.fake()",
           "with expects an Acquisition", "2:11")


def native(entry):
    exe = entry.parent / "program"
    subprocess.run([*CLI, "build", entry, "--native", "--c-options", "-O2", "-o", exe],
                   check=True)
    return subprocess.check_output([exe], text=True)


def guests(folder):
    folder.mkdir()
    entry = folder / "main.tw"
    for name in ("ticket.tw", "pages.tw", "sqlite.tw"):
        (folder / name).write_text(standard(name))
    with (folder / "ticket.tw").open("a") as ticket:
        ticket.write("\n" + (HERE / "calls.tw.in").read_text())
    negatives(entry)
    # Fill the old fixture's provider placeholders. Leave every with intact.
    source = standard("fixture.tw.in").replace("DESCRIPTION", "Acquisition<Page!String>")
    source = source.replace("REQUEST", "pages.request(t, n).shared()")
    source = source.replace("TICKET", "ticket.new(t).shared()")
    entry.write_text("use @std.acquisition as requests\nuse @std.acquisition.{Acquisition}\n"
                     + source + standard("control.tw.in") + (HERE / "bindings.tw.in").read_text())
    subprocess.run([*CLI, "lint", entry], check=True)
    wasm = subprocess.check_output([*CLI, "run", entry], text=True)
    if native(entry) != wasm:
        raise AssertionError("backend trace mismatch")
    print(wasm, end="", flush=True)
    for name in ("direct", "bound"):
        wat = subprocess.check_output([*CLI, "wat", entry, "--func", f"ticket::{name}"], text=True)
        # Include indirect calls, which --calls omits. Skip the generated wrappers.
        body = wat.split("\n  )", 1)[0]
        calls = [line.strip() for line in body.splitlines() if line.strip().startswith("call")]
        if not calls:
            raise AssertionError(wat)
        print(name, *calls, sep="\n  ", flush=True)
    shutil.copy(REQUESTS / "twinkle.toml", folder)
    entry.write_text(standard("native.tw.in"))
    subprocess.run([*CLI, "lint", entry], check=True)
    print(native(entry), end="")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        build(work)
        guests(work / "guest")
