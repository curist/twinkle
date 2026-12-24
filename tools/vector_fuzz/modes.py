"""The ways to compile one program that must not differ in what it prints."""
import os
import subprocess

OUT = 'target/fuzz'
os.makedirs(OUT, exist_ok=True)

NO_STATIC = {
    'TWINKLE_STATIC_SKIP': 'region,call,param,vector,dict,record',
    'TWINKLE_VARIANT_SPECIALIZE': '0',
}
MODES = {
    'persistent': {'TWINKLE_RUNTIME_OWNERSHIP': 'off', **NO_STATIC},
    'static': {'TWINKLE_RUNTIME_OWNERSHIP': 'off'},
    'copy': {'TWINKLE_RUNTIME_OWNERSHIP': 'copy', **NO_STATIC},
    'on': {'TWINKLE_RUNTIME_OWNERSHIP': 'on', **NO_STATIC},
    'on, static': {'TWINKLE_RUNTIME_OWNERSHIP': 'on'},
    'flat': {'TWINKLE_RUNTIME_OWNERSHIP': 'flat', **NO_STATIC},
    'flat_copy': {'TWINKLE_RUNTIME_OWNERSHIP': 'flat_copy', **NO_STATIC},
    'flat, static': {'TWINKLE_RUNTIME_OWNERSHIP': 'flat'},
}


def run(wasm, path, env):
    """Runs a program with the compiler `wasm`: exit code, output, end of the errors."""
    p = subprocess.run(['deno', 'run', '--allow-read', '--allow-write', '--allow-env',
                        'tools/js_runtime/deno_main.mjs', 'run', path],
                       env={**os.environ, 'BOOT_WASM': wasm, **env},
                       capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout, p.stderr[-400:]
