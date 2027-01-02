#!/usr/bin/env bash
# Builds the compiler from the source here, starting with a compiler that exists.
#
#   tools/build/self_host.sh FOLDER/boot.wasm FIRST...
#
# That writes the native compiler too, as FOLDER/twk. FIRST... is the command that runs the compiler to start with. TWK_CLI is the one that
# runs the compiler in $BOOT_WASM. The Makefile sets it.
#
# FIRST builds the new compiler, and that one builds itself as the native `twk`, both on Node. `twk` then writes boot.wasm, which takes it a
# fraction of the time. At last boot.wasm has to build an identical copy of itself on Node. So the compiler reproduces
# itself, and does the same natively and as Wasm. Only then both files get to their places. Which compiler was the first makes no difference to them.
#
# Ends with 3 if the first compiler could not build the source, and with 1 for everything else.
set -euo pipefail

# Without this it would look as if the first compiler were too old, or the source were wrong.
if ! command -v node >/dev/null; then
  echo 'error: there is no Node.js, which runs the compiler while it is built. Version 26 is the right one (https://nodejs.org)' >&2
  exit 1
fi
if ! node -e 'process.exit("Suspending" in WebAssembly ? 0 : 1)'; then
  echo "error: Node.js $(node --version) is too old to build the compiler. Version 26 is the right one (https://nodejs.org)" >&2
  exit 1
fi
: "${TWK_CLI:?}"
output="$1"
shift
# It uses its own files, and nothing that is meant for our compiler.
first=(env -u BOOT_WASM -u RENDERER_WASM -u TWK_VERSION "$@")
twk="$(dirname "$output")/twk"

mkdir -p "$(dirname "$output")"
# Its own folder each time, so that builds do not mix.
dir="$(mktemp -d "$output.XXXXXX")"
trap 'rm -rf "$dir"' EXIT

printf '\n==> Build the bridge module\n'
"${first[@]}" run src/tests/gen_bridge_wasm.tw || exit 3
node tools/build/generate_bridge_bytes.mjs

new_cannot() {
  echo "error: the compiler was built, but cannot build the compiler $1" >&2
  exit 1
}

printf '\n==> Build the new compiler\n'
"${first[@]}" build -o "$dir/new.wasm" || exit 3
printf '\n==> Let it build the native twk\n'
BOOT_WASM="$dir/new.wasm" $TWK_CLI build src/main.tw --native -o "$dir/twk" || new_cannot 'as a native program'
printf '\n==> Let twk build boot.wasm\n'
"$dir/twk" build -o "$dir/boot.wasm" || new_cannot 'when it is a native program'
printf '\n==> Let boot.wasm build itself on Node\n'
BOOT_WASM="$dir/boot.wasm" $TWK_CLI build -o "$dir/again.wasm" || new_cannot 'on Node'

if ! cmp "$dir/boot.wasm" "$dir/again.wasm"; then
  echo "error: no fixed point: the native twk and boot.wasm on Node build different compilers. $output and $twk are not written" >&2
  exit 1
fi
mv "$dir/boot.wasm" "$output"
mv "$dir/twk" "$twk"
# It is made of boot.wasm, as Make sees it.
touch "$twk"
printf '\nThe compiler reproduces itself: %s and %s\n' "$twk" "$output"
