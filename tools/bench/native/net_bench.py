#!/usr/bin/env python3
"""What waiting for connections and what bytes cost, for `@std.net` natively and on Wasm. Alone on the machine:

    tools/bench/native/net_bench.py [--runs N]

`many` has that many connections open, all of which wait, and sends one message after the other through them. With `poll` the time for
a message grows with their number. How often the system was asked, and about how many
connections together, are exact numbers. `stream` sends bytes through one connection. The best time of the runs counts, with the
start of the program in it, which `many 1 1` shows.
"""
import argparse
import os
import re
import subprocess
import tempfile
import time

import os
ROOT = os.path.normpath(f'{os.path.dirname(os.path.abspath(__file__))}/../../..')
sys.path.insert(0, f'{ROOT}/tools/checks/native')
from check import C_RUNTIME, HERE, ON_NODE
from net_check import with_checks

MESSAGES = 10000
CASES = [['many', '1', '1'], *(['many', str(n), str(MESSAGES)] for n in (1, 10, 100, 1000, 3000)), ['stream', '200000000', '65536'],
         ['stream', '200000000', '1000000']]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--runs', type=int, default=3)
    args = p.parse_args()
    source = f'{HERE}/system/net_cases.tw'
    with tempfile.TemporaryDirectory() as folder:
        program = f'{folder}/program'
        subprocess.run([f'{C_RUNTIME}/build.sh', source, '-o', program, *with_checks()], check=True)
        for case in CASES:
            line = f'{" ".join(case):26}'
            for name, command in ('native', [program]), ('wasm', [ON_NODE, 'run', source, '--']):
                times = []
                for _ in range(args.runs):
                    start = time.time()
                    p = subprocess.run([*command, *case], check=True, capture_output=True, text=True, env={**os.environ, 'TW_COUNT_POLLS': '1'})
                    times.append(time.time() - start)
                found = re.search(r'polls.*', p.stderr)
                line += f' {name} {min(times) * 1000:7.0f} ms' + (f' ({found[0]})' if found else '')
            print(line, flush=True)


if __name__ == '__main__':
    main()
