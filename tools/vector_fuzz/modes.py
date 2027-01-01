"""The ways to compile one program that must not differ in what it prints."""
import os
import subprocess

OUT = 'target/fuzz'
os.makedirs(OUT, exist_ok=True)
RUNTIME = 'tools/js_runtime/node_main.mjs'


def modes(wasm, reference):
    """Name to compiler and environment. With `copy` no vector is updated in place, so a
    program that prints something else then has an alias that the compiler did not mark.
    A reference that exchanges values with its runtime in another form (see host_ABI in
    codegen.tw) needs its own: REFERENCE_RUNTIME is the path to its node_main.mjs."""
    return {
        'reference': (reference, {'RUNTIME': os.environ.get('REFERENCE_RUNTIME', RUNTIME)}),
        'copy': (wasm, {'TWINKLE_ALWAYS_COPY': '1'}),
        'own': (wasm, {}),
    }


def run(path, compiler, env, command='run'):
    """Compiles and runs a program: exit code, output, end of the errors."""
    env = {'RUNTIME': RUNTIME, **env}
    p = subprocess.run(['node', env['RUNTIME'], command, path],
                       env={**os.environ, 'BOOT_WASM': compiler, **env},
                       capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout, p.stderr[-400:]
