#!/usr/bin/env python3
"""Generate boot/lib/module/core_lib.tw from the sources in boot/prelude, boot/stdlib and
boot/collector, the C runtime of native programs, what shows their errors, the version, and hashes
of the compiler, of a part of it, and of each file of that C.

The file is written as `twk fmt` leaves it. The compiler has the lines of its own source in its debug
info, so its bytes would otherwise depend on whether somebody has formatted this file."""

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from collections import OrderedDict

from without_tests import without_tests

VIRTUAL_ROOT = "/__twinkle_core"
CHUNK_LIMIT = 4000
LINE_LIMIT = 100

project_root = Path(__file__).resolve().parent.parent
out_path = project_root / "boot" / "lib" / "module" / "core_lib.tw"


def collect_tw_files(directory, prefix, vroot):
    """Recursively collect .tw files with their virtual paths."""
    entries = []
    try:
        items = sorted(os.listdir(directory))
    except OSError:
        return entries

    subdirs = []
    for name in items:
        full = os.path.join(directory, name)
        if name.endswith(".tw") and os.path.isfile(full):
            rel = f"{prefix}/{name}"
            try:
                source = open(full, encoding="utf-8").read()
            except OSError:
                continue
            entries.append((f"{vroot}/{rel}", source))
        elif os.path.isdir(full) and "." not in name:
            subdirs.append(name)

    for name in subdirs:
        full = os.path.join(directory, name)
        entries.extend(collect_tw_files(full, f"{prefix}/{name}", vroot))

    return entries


def with_imports(entry, folder, vroot):
    """The program `entry` and all modules of `folder` that it uses, in the same places below `vroot`. No tests are in them."""
    found, waiting = {}, [entry]
    while waiting:
        name = waiting.pop()
        if name in found:
            continue
        source = found[name] = without_tests((folder / name).read_text(encoding="utf-8"))
        for relative, module in re.findall(r"^use (\.?)([a-z_][a-z0-9_.]*)", source, re.M):
            path = module.rstrip(".").replace(".", "/") + ".tw"
            waiting.append(f"{Path(name).parent}/{path}" if relative else path)
    return [(f"{vroot}/{name}", source) for name, source in found.items()]


def hash_of_compiler(boot):
    """Stands for all that decides what the compiler writes. Two that differ in it can still write the same. Tests next to
    the code decide nothing."""
    all_of_it = hashlib.sha256()
    for file in sorted(boot.rglob("*.tw")):
        name = file.relative_to(boot)
        if name.parts[0] not in ("tests", "tmp", "repros", "bench") and file != out_path:
            all_of_it.update(f"{name}\0{without_tests(file.read_text(encoding='utf-8'))}\0".encode())
    return all_of_it.hexdigest()


def hash_of_call_tables(boot):
    """Stands for all that decides what tables of calls look like: the module that writes them, and those that it uses.
    Comments do not count. Files with such a table are compiled again when this changes, and only then."""
    code = hashlib.sha256()
    for name, source in sorted(with_imports("compiler/codegen/c/call_table.tw", boot, "")):
        lines = [line for line in source.splitlines() if not line.strip().startswith("//")]
        code.update("\0".join([name, *lines, ""]).encode())
    return code.hexdigest()


def build_dir_index(files, vroot):
    """Build a directory index mapping dir paths to child names."""
    pairs = set()
    pairs.add((vroot, ""))

    for virtual_path, _ in files:
        rel = virtual_path[len(vroot) + 1:]
        parts = rel.split("/")
        cur = vroot
        for i, part in enumerate(parts):
            pairs.add((cur, part))
            if i < len(parts) - 1:
                cur = f"{cur}/{part}"

    # Group by directory, sorted
    grouped = OrderedDict()
    for dir_path, name in sorted(pairs):
        if dir_path not in grouped:
            grouped[dir_path] = []
        if name:
            grouped[dir_path].append(name)

    # Deduplicate names within each dir
    result = []
    for dir_path, names in grouped.items():
        seen = []
        for n in names:
            if not seen or seen[-1] != n:
                seen.append(n)
        result.append((dir_path, seen))

    return result


def escape(s):
    """Escape a string for embedding as a Twinkle string literal."""
    out = []
    for ch in s:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "$":
            out.append("\\$")
        elif ch == "\n":
            out.append("\\n")
        else:
            out.append(ch)
    return "".join(out)


def quote(s):
    return f'"{s}"'


def arm(path, value):
    """An arm of a `case` with `.Some` and this value: a list of texts, or a text."""
    items = value if isinstance(value, list) else None
    if items:
        value = f'[{", ".join(items)}]'
    line = f"    {quote(path)} => .Some({value}),"
    if len(line) <= LINE_LIMIT:
        return f"{line}\n"
    if items and len(f"      {value},") > LINE_LIMIT:
        value = "[\n" + "".join(f"        {item},\n" for item in items) + "      ]"
    return f"    {quote(path)} => .Some(\n      {value},\n    ),\n"


def main():
    prelude_files = collect_tw_files(
        str(project_root / "boot" / "prelude"), "prelude", VIRTUAL_ROOT
    )
    stdlib_files = collect_tw_files(
        str(project_root / "boot" / "stdlib"), "stdlib", VIRTUAL_ROOT
    )
    # Only the C backend uses it. No import of a program leads there.
    collector_files = collect_tw_files(
        str(project_root / "boot" / "collector"), "collector", VIRTUAL_ROOT
    )
    # What `twk build --native` gives to the C compiler beside the program.
    runtime_files = [
        (f"{VIRTUAL_ROOT}/native/{file.name}", file.read_text(encoding="utf-8"))
        for file in (project_root / "tools" / "native").glob("twinkle*.[ch]")
    ]
    # Each native program with traces has it as a part, see boot/compiler/native_renderer.tw.
    renderer_files = with_imports("native_trace_renderer.tw", project_root / "boot", f"{VIRTUAL_ROOT}/renderer")
    all_files = sorted(prelude_files + stdlib_files + collector_files + runtime_files + renderer_files, key=lambda f: f[0])
    dir_index = build_dir_index(all_files, VIRTUAL_ROOT)

    buf = []
    buf.append("// Generated by tools/generate_core_lib.py. Do not edit by hand.\n")
    buf.append("use @std.path\n\n")
    buf.append(f"pub root := {quote(VIRTUAL_ROOT)}\n\n")
    with open(project_root / "tools" / "npm" / "package.json", encoding="utf-8") as package:
        buf.append(f'pub version := {quote(json.load(package)["version"])}\n\n')
    buf.append(f'pub sources := {quote(hash_of_compiler(project_root / "boot"))}\n\n')
    buf.append(f'pub call_tables := {quote(hash_of_call_tables(project_root / "boot"))}\n\n')
    buf.append(f'fn join_chunks(chunks: Vector<String>) String {{\n  chunks.join({quote("")})\n}}\n\n')

    # read_text function
    buf.append("pub fn read_text(path_str: String) String? {\n")
    buf.append("  case path.normalize(path_str) {\n")
    for virtual_path, source in all_files:
        escaped = escape(source)
        char_len = len(escaped)
        if char_len <= CHUNK_LIMIT:
            expr = quote(escaped)
        else:
            chunks = []
            j = 0
            while j < char_len:
                end = min(j + CHUNK_LIMIT, char_len)
                # Do not split immediately after a backslash: that would make the
                # generated Twinkle string's closing quote part of the escape.
                if end < char_len and escaped[end - 1] == "\\":
                    end -= 1
                chunks.append(quote(escaped[j:end]))
                j = end
            expr = "join_chunks([\n" + "".join(f"        {chunk},\n" for chunk in chunks) + "      ])"
        buf.append(arm(virtual_path, expr))
    buf.append("    _ => .None,\n")
    buf.append("  }\n}\n\n")

    # hash function. A build knows a file by it, and reads the text only if it has to be compiled.
    buf.append("pub fn hash(path_str: String) String? {\n")
    buf.append("  case path.normalize(path_str) {\n")
    for virtual_path, source in sorted(runtime_files):
        buf.append(arm(virtual_path, quote(hashlib.sha256(source.encode()).hexdigest())))
    buf.append("    _ => .None,\n")
    buf.append("  }\n}\n\n")

    # list_dir function
    buf.append("pub fn list_dir(path_str: String) Vector<String>? {\n")
    buf.append("  case path.normalize(path_str) {\n")
    for dir_path, names in dir_index:
        buf.append(arm(dir_path, [quote(escape(n)) for n in names]))
    buf.append("    _ => .None,\n")
    buf.append("  }\n}\n\n")

    # exists function. It must not build the text: every import of every module asks.
    buf.append("pub fn exists(path_str: String) Bool {\n")
    buf.append("  case path.normalize(path_str) {\n")
    for known_path in [p for p, _ in all_files] + [d for d, _ in dir_index]:
        buf.append(f"    {quote(known_path)} => true,\n")
    buf.append("    _ => false,\n")
    buf.append("  }\n}\n")

    output = "".join(buf)
    # Make rebuilds the compiler only if this file is new.
    if not out_path.exists() or out_path.read_text(encoding="utf-8") != output:
        out_path.write_text(output, encoding="utf-8")
        print(f"wrote {out_path}")


if __name__ == "__main__":
    main()
