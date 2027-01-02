#!/usr/bin/env python3
"""Build with no toolchain and run the result outside the source tree."""
import argparse
import filecmp
import os
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-host', action='store_true', help='also reproduce the native compiler')
    args = parser.parse_args()
    twk = Path('target/twk').resolve()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        project = root / 'project'
        project.mkdir()
        store = root / 'store'
        env = dict(os.environ, PATH='/no/tools', CC='/no/compiler', TWINKLE_STORE=str(store))

        if args.self_host:
            first, second = root / 'first', root / 'second'
            for compiler, output in [(twk, first), (first, second)]:
                subprocess.run([compiler, 'build', 'src/main.tw', '-o', output], env=env, check=True)
            assert filecmp.cmp(first, second, shallow=False), 'native compiler did not reproduce itself'
            subprocess.run([first, 'run', 'examples/adder.tw'], env=env, check=True)
            subprocess.run([first, 'test', 'src/tests/helpers/own_folder.tw'], env=env, check=True)
            twk = first

        def build(*args, ok=True):
            result = subprocess.run([twk, 'build', *args], env=env, cwd=project,
                                    capture_output=True, text=True)
            assert (result.returncode == 0) == ok, (args, result)
            return result

        source = project / 'hello.tw'
        source.write_text('use @std.proc\nprintln(proc.args()[1])\nproc.exit(7)\n')
        (project / 'twinkle.toml').write_text('[project]\nname = "hello"\nentries = ["hello.tw"]\n')
        build('hello.tw')
        program = project / 'hello'
        content = program.read_bytes()
        assert content.startswith((b'\x7fELF', b'\xcf\xfa\xed\xfe'))
        build('hello.tw', '-o', 'new/bin')
        assert content == (project / 'new/bin').read_bytes()
        build()
        assert content == (project / 'target/native/hello').read_bytes()
        build('hello.tw', '--strip-debug', '-o', 'small')
        assert (project / 'small').stat().st_size < len(content)
        build('hello.tw', '--wasm')
        assert source.with_suffix('.wasm').read_bytes().startswith(b'\0asm')
        build('hello.tw', '-o', 'hello.wat')
        assert '(module' in source.with_suffix('.wat').read_text()
        build('hello.tw', '--wasm', '--clang', ok=False)
        build('hello.tw', '-o', 'new', ok=False)
        assert list((project / 'new').iterdir()) == [project / 'new/bin']
        # A compiler-like program must still recognize the private handoff.
        (project / 'start.tw').write_text(
            'extern twinkle_runtime fn start_image(image: Vector<Byte>, argv: Vector<String>) String\n'
            'println(twinkle_runtime.start_image([], []))\n')
        build('start.tw')
        failed = subprocess.run([project / 'start', '(image invalid)'], env=env, capture_output=True)
        assert failed.returncode == 1 and b'cannot run from memory' in failed.stderr, failed
        assert not store.exists()
        assert '/no/compiler' in build('hello.tw', '--clang', ok=False).stderr
        with (project / 'twinkle.toml').open('a') as settings:
            settings.write('\n[c]\nfiles = ["extra.c"]\n')
        (project / 'extra.c').write_text('int extra(void) { return 0; }\n')
        assert '/no/compiler' in build('hello.tw', ok=False).stderr
        source.write_text('broken :=\n')
        build('hello.tw', ok=False)
        assert content == program.read_bytes()
        moved = program.rename(root / 'moved')
        source.unlink()
        result = subprocess.run([moved, '(image 7)'], cwd=root, env=env, capture_output=True)
        assert result.returncode == 7 and result.stdout == b'(image 7)\n', result
        if content.startswith(b'\xcf\xfa\xed\xfe'):
            subprocess.run(['/usr/bin/codesign', '--verify', moved], check=True)
            return
        moved.write_bytes(content[:-1])
        result = subprocess.run([moved], cwd=root, env=env, capture_output=True)
        assert result.returncode != 0 and b'embedded Twinkle program' in result.stderr, result


if __name__ == '__main__':
    main()
