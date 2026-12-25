"""The ways to compile one program that must not differ in what it prints."""
import os
import subprocess

OUT = 'target/fuzz'
os.makedirs(OUT, exist_ok=True)


def modes(wasm, reference):
    """Name to compiler and environment. With `copy` no vector is updated in place, so a
    program that prints something else then has an alias that the compiler did not mark."""
    return {
        'reference': (reference, {}),
        'copy': (wasm, {'TWINKLE_ALWAYS_COPY': '1'}),
        'own': (wasm, {}),
    }


def run(path, compiler, env, command='run'):
    """Compiles and runs a program: exit code, output, end of the errors."""
    p = subprocess.run(['deno', 'run', '--allow-read', '--allow-write', '--allow-env',
                        'tools/js_runtime/deno_main.mjs', command, path],
                       env={**os.environ, 'BOOT_WASM': compiler, **env},
                       capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout, p.stderr[-400:]
