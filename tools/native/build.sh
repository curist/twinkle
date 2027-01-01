#!/usr/bin/env bash
# `twk build --native` for work on the runtime: with the files in this folder instead of those inside `twk`, and with
# a store below target/.
#
#   tools/native/build.sh prog.tw -o prog            optimized (-O2)
#   tools/native/build.sh prog.tw -o prog -O0        any other options go to clang
#   tools/native/build.sh prog.tw -o prog --check    with the sanitizers of clang and a check of
#                                                    the type of each object at each access
#   tools/native/build.sh DIR     -o prog            from the C that `twk build prog.tw --c-files DIR` wrote
#   tools/native/build.sh prog.c  -o prog            from C written by hand, in one file
#   tools/native/build.sh prog.tw -o prog --strip-debug
#                                                    an error shows its message, but not where it happened
#   tools/native/build.sh prog.tw -o prog --verbose  says which files clang compiled
#   tools/native/build.sh prog.tw -o prog --target x86_64-linux-musl
#                                                    for another system, with zig. So does NATIVE_TARGET.
#                                                    For Linux this is one file that needs no library
#
# NATIVE_STORE is the folder for what was compiled (default: target/native-store), NATIVE_STORE_MB its limit,
# and JOBS says how many files are compiled at once, in place of what `twk` chooses. TWK and CC choose the compilers, and TWK_BUILDS another
# one than TWK only for this.
#
# Useful options for clang: -g, and -DTW_NEVER_FREE (without the collector), -DTW_NO_CHECKS,
# -DTW_ALLOC_MALLOC, -DTW_COUNT and -DTW_TASK_SEED, which twinkle.h describes. An option cannot have spaces in it.
# twinkle_heap.c has what can be chosen when the program runs: a limit for its memory, and ways to
# find mistakes with the collector.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
target="${NATIVE_TARGET:-}"
source="" out="" options=() flags=()
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    # The allocator of the system lets the sanitizer see the end of each object. Without the
    # collector, which does not know that memory.
    --check) flags+=(-O1 -g -DTW_DEBUG -DTW_ALLOC_MALLOC -fsanitize=address,undefined -fno-sanitize-recover=all) ;;
    --verbose | --strip-debug) options+=("$1") ;;
    --target) target="$2"; shift ;;
    -DTW_TASK_CHECK) flags+=("$1"); export TWINKLE_TASK_CHECK=1 ;;
    -*) flags+=("$1") ;;
    *) source="$1" ;;
  esac
  shift
done
if [ -z "$source" ] || [ -z "$out" ]; then
  sed -n '2,26s/^# \{0,1\}//p' "$0" >&2
  exit 2
fi
if [ -n "$target" ]; then options+=(--system "$target"); fi
if [ ${#flags[@]} -gt 0 ]; then options+=(--c-options "${flags[*]}"); fi

# The compiler has the library and this folder inside of it, in a file that is generated. An old one would make a compiler with
# an old library. Nothing is written if it is right.
case "$source" in
  boot/main.tw | */boot/main.tw)
    generator="$(dirname "$source")/../tools/generate_core_lib.py"
    if [ -f "$generator" ]; then python3 "$generator" >&2; fi ;;
esac

# Tests copy this folder to other places.
if [ -d "$here/../../target" ]; then
  : "${NATIVE_STORE:=$here/../../target/native-store}"
  export ZIG_GLOBAL_CACHE_DIR="${ZIG_GLOBAL_CACHE_DIR:-$here/../../target/zig-cache}"
fi
# These are for the program, and not for a native compiler that builds it.
unset TW_GC_EVERY TW_GC_CHECK TW_GC_MOVE TW_GC_STATS TW_HEAP_MB
export TWINKLE_C_RUNTIME="$here"
export TWINKLE_STORE="${NATIVE_STORE:-${TMPDIR:-/tmp}/native-store}"
export TWINKLE_STORE_MB="${NATIVE_STORE_MB:-1000}"
if [ -n "${JOBS:-}" ]; then export TWINKLE_JOBS="$JOBS"; fi
exec "${TWK_BUILDS:-${TWK:-$here/../../target/twk}}" build "$source" --native -o "$out" ${options[@]+"${options[@]}"} >/dev/null
