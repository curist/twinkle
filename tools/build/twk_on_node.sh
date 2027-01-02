#!/usr/bin/env bash
# The compiler in target/boot.wasm, or in $BOOT_WASM, run by Node as `twk` from npm does it. target/twk is the same compiler as a native
# program. This one is for building the compiler, and for tests where programs have to run as Wasm.
#
#   tools/build/twk_on_node.sh run app.tw
#
# Tasks and `lsp` need Node 26.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
export BOOT_WASM="${BOOT_WASM:-$root/target/boot.wasm}" RENDERER_WASM="${RENDERER_WASM:-$root/target/renderer.wasm}"
exec node "$root/src/runtime/js/node_main.mjs" "$@"
