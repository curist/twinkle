#!/usr/bin/env python3
"""src/tests/fixtures/arm64_words.txt: instructions of arm64, each with its word as the assembler of clang gives it.

    tools/checks/native/machine_code/assemble.py            says whether the file is right
    tools/checks/native/machine_code/assemble.py --write    writes the words again

For a new instruction, add a line with eight characters of anything, a space and the instruction, and then `--write`.
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.normpath(f'{HERE}/../../../../src/tests/fixtures/arm64_words.txt')


def assembled(instructions):
    """The word of each instruction, in hexadecimal digits."""
    with tempfile.TemporaryDirectory() as folder:
        with open(f'{folder}/a.s', 'w', encoding='utf-8') as f:
            f.write('\n'.join(instructions) + '\n')
        subprocess.run([os.environ.get('CC', 'clang'), '--target=arm64-apple-macos', '-c', f'{folder}/a.s', '-o', f'{folder}/a.o'],
                       check=True)
        dump = subprocess.run(['otool', '-X', '-t', f'{folder}/a.o'], check=True, capture_output=True, text=True).stdout
    # Lines with an address and up to four words.
    words = [w for line in dump.splitlines() for w in line.split()[1:] if re.fullmatch('[0-9a-f]{8}', w)]
    if len(words) != len(instructions):
        sys.exit(f'{len(instructions)} instructions became {len(words)} words')
    return words


def expected(text):
    lines = text.splitlines()
    words = iter(assembled([line[9:] for line in lines if not line.startswith('//')]))
    return ''.join(line + '\n' if line.startswith('//') else f'{next(words)} {line[9:]}\n' for line in lines)


def main():
    with open(FILE, encoding='utf-8') as f:
        text = f.read()
    right = expected(text)
    if sys.argv[1:] == ['--write']:
        with open(FILE, 'w', encoding='utf-8') as f:
            f.write(right)
    elif sys.argv[1:]:
        sys.exit(__doc__)
    elif text != right:
        wrong = [a for a, b in zip(text.splitlines(), right.splitlines()) if a != b]
        sys.exit('clang gives other words for:\n' + '\n'.join(wrong))


if __name__ == '__main__':
    main()
