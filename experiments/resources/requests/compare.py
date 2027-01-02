"""Expand only the trusted one-line binding fixtures, then run real Twinkle."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
TWK = HERE.parents[2] / "target/twk"
BIND = re.compile(r"( *)with (\w+) := (try )?(.+)")


def expand(source, nominal):
    """Simulate hidden locals. This is not a parser or a verifier."""
    output = []
    for i, line in enumerate(source.splitlines()):
        match = BIND.fullmatch(line)
        if not match:
            output.append(line)
            continue
        space, name, propagate, expr = match.groups()
        req, value, close = (f"trial_{label}_{i}" for label in ("req", "value", "close"))
        if not propagate and name != "_":
            value = name
        if expr.isidentifier():
            req = expr
            lines = []
        else:
            lines = [f"{req} := {expr}"]
        if nominal:
            lines += [f"{value} := {req}.acquire()", f"defer {req}.release({value})"]
        else:
            lines += [f"({value}, {close}) := {req}.start()", f"defer {close}()"]
        if name != value:
            lines.append(f"{name} := {propagate or ''}{value}")
        output.extend(space + part for part in lines)
    return "\n".join(output) + "\n"


def expose(folder, name, methods):
    # Stand-in for syntax-only access to private witnesses. Never edit the repo.
    source = (HERE / name).read_text()
    for method in methods:
        needle = f"\nfn {method}"
        if source.count(needle) != 1:
            raise ValueError(method)
        source = source.replace(needle, f"\npub fn {method}")
    (folder / name).write_text(source)


def reject(entry, source, expected):
    entry.write_text(source)
    p = subprocess.run([TWK, "check", entry], text=True, capture_output=True)
    errors = [line for line in (p.stdout + p.stderr).splitlines() if line.startswith("error:")]
    if p.returncode == 0 or not any(expected in e for e in errors):
        raise RuntimeError(f"expected rejection for {expected}: {p.stdout}{p.stderr}")


def run(entry, source, native_only=False):
    entry.write_text(source)
    for command in ("fmt", "lint"):
        subprocess.run([TWK, command, entry], check=True)
    exe = entry.parent / "guest"
    subprocess.run([TWK, "build", entry, "--native", "--c-options", "-O2", "-o", exe],
                   env={"CC": "clang", **os.environ}, check=True, stdout=subprocess.DEVNULL)
    native = subprocess.check_output([exe], text=True)
    if not native_only:
        wasm = subprocess.check_output([TWK, "run", entry], text=True)
        if wasm != native:
            raise RuntimeError("backend trace mismatch")
    return native


def portable(folder):
    entry = folder / "main.tw"
    for name in ("acquisition.tw", "ticket.tw", "pages.tw"):
        (folder / name).write_text((HERE / name).read_text())
    imports = 'use .pages\nr := pages.request(Cell.new(""), 2)\n'
    for call, method, module in [
        ("_ := r.acquire()", "acquire", "pages"),
        ('r.release(.Err("x"))', "release", "pages"),
        ("_ := r.shared().start()", "start", "acquisition"),
    ]:
        reject(entry, imports + call, f"function `{method}` of module `{module}` is not `pub`")
    reject(entry, imports + "_ := r.shared().open\n", "opaque")
    expose(folder, "acquisition.tw", ["start"])
    source = (HERE / "fixture.tw.in").read_text()
    control = expand((HERE / "control.tw.in").read_text(), False)
    traces = []
    for nominal in (False, True):
        if nominal:
            for module in ("pages.tw", "ticket.tw"):
                expose(folder, module, ["acquire", "release"])
        suffix = "" if nominal else ".shared()"
        description = "pages.Allocation" if nominal else "Acquisition<Page!String>"
        body = source.replace("DESCRIPTION", description)
        body = body.replace("REQUEST", "pages.request(t, n)" + suffix)
        if not nominal:
            body = "use .acquisition.{Acquisition}\n" + body
        body = body.replace("TICKET", "ticket.new(t)" + suffix)
        expanded = expand(body, nominal) + control
        method = "acquire" if nominal else "start"
        for expr in ("p", "p.prefix()"):
            wrong = expand("with wrong := " + expr, nominal)
            reject(entry, expanded + wrong, f"type `Page` has no method `{method}`")
        traces.append(run(entry, expanded))
    if traces[0] != traces[1]:
        raise RuntimeError("representation mismatch")
    print("Nominal and shared traces matched on Wasm and native")
    print(traces[0], end="")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        portable(folder)
        (folder / "twinkle.toml").write_text((HERE / "twinkle.toml").read_text())
        (folder / "sqlite.tw").write_text((HERE / "sqlite.tw").read_text())
        sql = expand((HERE / "native.tw.in").read_text(), False)
        print(run(folder / "main.tw", sql, native_only=True), end="")
