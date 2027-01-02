"""Run the production byte primitives and the trial on identical input."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TWK = ROOT / "target/twk"
SOURCE = (ROOT / "boot/compiler/codegen/wasm.tw").read_text()


def between(start, end):
    lo = SOURCE.index(start)
    return SOURCE[lo:SOURCE.index(end, lo)]


def reference():
    # Preserve the private functions, instrument only their allocation and free sites.
    code = between("type WasmBuf =", "fn empty_wasm_buf") + between(
        "fn wasm_buf_with_capacity", "fn emit_bytes("
    )
    for original, probe in [
        ("linear_buffer.new(", "allocate("),
        ("buf.buf.free()", "release(buf.buf)"),
        ("written.free()", "record_release(written, buf.buf.len())"),
    ]:
        assert original in code
        code = code.replace(original, probe)
    return """use @std.buffer as linear_buffer
use @std.buffer.{Buffer}
use .region

t := region.trace()

fn allocate(n: Int) Buffer {
  t.live.update(fn(x) { x + n })
  t.peak.update(fn(x) { x.max(t.live.get()) })
  t.log("+${n} ")
  linear_buffer.new(n)
}

fn release(b: Buffer) {
  record_release(b, b.len())
}

fn record_release(b: Buffer, n: Int) {
  b.free()
  t.live.update(fn(x) { x - n })
  t.log("-${n} ")
}

""" + code + """
w := wasm_buf_with_capacity(8)
for i in 0..257 {
  w = .emit_u8(i % 256)
}
xs := w.wasm_buf_to_bytes()
""" + REPORT


REPORT = """
for x in xs { print("${x.to_int()} ") }
println("")
println("${t.events.get()}peak=${t.peak.get()} live=${t.live.get()}")
"""


def trial():
    return """use .cleanup
use .region
use .encoder

t := region.trace()
slot := cleanup.empty()
defer slot.close()
r := encoder.encode(.Direct, slot, t, false)
xs := r.bytes()
slot.release()
""" + REPORT


def run(folder, name, source):
    entry = folder / "probe.tw"
    entry.write_text(source)
    subprocess.run([TWK, "fmt", entry], check=True, stdout=subprocess.DEVNULL)
    start = time.perf_counter()
    subprocess.run([TWK, "build", entry, "-o", folder / "probe.wasm"], check=True,
                   stdout=subprocess.DEVNULL)
    print(f"{name} Wasm build {time.perf_counter() - start:.3f}s")
    return subprocess.check_output([TWK, "run", entry], text=True)


with tempfile.TemporaryDirectory() as temp:
    folder = Path(temp)
    for module in ["region.tw", "cleanup.tw"]:
        shutil.copy(HERE / module, folder)
    (folder / "encoder.tw").write_text(
        (HERE / "encoder.tw").read_text().replace("fn encode(", "pub fn encode(")
    )
    baseline = run(folder, "manual", reference())
    candidate = run(folder, "slot", trial())
    if baseline != candidate:
        raise SystemExit(f"mismatch\n{baseline}\n{candidate}")
    print("identical bytes and trace", baseline.splitlines()[-1])
