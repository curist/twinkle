#!/usr/bin/env python3
"""Exercise the Linux CLI with the actual host disassembler on each CI runner."""
import platform
import subprocess
import tempfile
from pathlib import Path


def main():
    cpu = {'x86_64': 'x86-64', 'aarch64': 'arm64'}[platform.machine()]
    source = 'examples/adder.tw'

    def ir(task, *flags):
        return subprocess.check_output(['target/twk', 'ir', task, source, *flags], text=True)

    with tempfile.TemporaryDirectory() as folder:
        snapshot = Path(folder) / 'parent.tsv'
        counts = ir('counts')
        snapshot.write_text(counts)
        header, *rows = counts.splitlines()
        assert header == f'SSA ops\t{cpu} insns\tFunction', header
        total = sum(int(row.split('\t')[1]) for row in rows)
        assert int(ir('summary', '--top', '1').splitlines()[-1].split()[3]) == total
        assert int(ir('layout').splitlines()[-1].split()[2]) == total
        assert f'0 of {len(rows)} changed' in ir('compare', str(snapshot))

    assembly = ir('asm')
    assert assembly.startswith(f'// {cpu} assembly (Linux)')
    assert sum(line.startswith('  0x') for line in assembly.splitlines()) == total
    assert '  // ' in ir('asm', '--calls', '--func', 'start of the program')
    pairs = ir('asm', '--pairs', '--top', '1')
    assert int(pairs.splitlines()[-1].split()[0]) == total - len(rows)
    source = 'tools/checks/native/programs/collections.tw'
    assert 'loop header, backedges from' in ir('ssa', '--loops')


if __name__ == '__main__':
    main()
