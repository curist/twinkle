#!/usr/bin/env bash
# Compile a Twinkle program to a native one, through C.
#
#   tools/native/build.sh prog.tw -o prog            optimized (-O2)
#   tools/native/build.sh prog.tw -o prog -O0        any other options go to clang
#   tools/native/build.sh prog.tw -o prog --check    with the sanitizers of clang and a check of
#                                                    the type of each object at each access
#   tools/native/build.sh prog.c  -o prog            from C that was written before
#   tools/native/build.sh prog.tw -o prog --whole    a large program at once and not in parts:
#                                                    slower to build, with more inlining
#   tools/native/build.sh prog.tw -o prog --target x86_64-linux-musl
#                                                    for another system, with zig. So does NATIVE_TARGET.
#                                                    For Linux this is one file that needs no library
#
# Useful options for clang: -g, and -DTW_NEVER_FREE (without the collector), -DTW_NO_CHECKS,
# -DTW_ALLOC_MALLOC and -DTW_COUNT, which twinkle.h describes. TWK and CC choose the compilers.
# Without CC it is `zig cc`, which is a clang with a linker and the C libraries of other systems, or
# the clang of the system if there is no zig.
# twinkle_heap.c has what can be chosen when the program runs: a limit for its memory, and ways to
# find mistakes with the collector.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
twk="${TWK:-$here/../../target/twk}"
target="${NATIVE_TARGET:-}"
source="" out="" whole="" flags=() level="-O2"
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    # The allocator of the system lets the sanitizer see the end of each object. Without the
    # collector, which does not know that memory.
    --check) level="-O1"
      flags+=(-g -DTW_DEBUG -DTW_ALLOC_MALLOC -fsanitize=address,undefined -fno-sanitize-recover=all) ;;
    --whole) whole=yes ;;
    --target) target="$2"; shift ;;
    -O*) level="$1" ;;
    -*) flags+=("$1") ;;
    *) source="$1" ;;
  esac
  shift
done
if [ -z "$source" ] || [ -z "$out" ]; then
  sed -n '2,21s/^# \{0,1\}//p' "$0" >&2
  exit 2
fi

c="$source"
if [ "${source##*.}" = tw ]; then
  c="$out.c"
  log="$("$twk" build "$source" -o "$c" 2>&1)" || { printf '%s\n' "$log" >&2; exit 1; }
fi

if [ -n "${CC:-}" ]; then
  cc=("$CC")
elif [[ -n "$target" && " ${flags[*]+"${flags[*]}"} " == *" -fsanitize=address"* ]]; then
  echo "--check needs the clang of the system that the program runs on" >&2
  exit 2
# Zig accepts the address sanitizer and then checks nothing.
elif [ -n "$target" ] ||
  { command -v zig >/dev/null && [[ " ${flags[*]+"${flags[*]}"} " != *" -fsanitize="* ]]; }; then
  # For any processor of this kind and not only the one here, and without the checks for
  # undefined behaviour that zig adds to -O0.
  cc=(zig cc -mcpu=baseline -fno-sanitize=undefined)
  # On Linux the C library becomes a part of the program, which then runs on every distribution.
  if [ -z "$target" ] && [ "$(uname -s)" = Linux ]; then target="$(uname -m)-linux-musl"; fi
  if [ -n "$target" ]; then cc+=(-target "$target"); fi
  # Tests copy this script to other places, where zig may use its own folder.
  if [ -d "$here/../../target" ]; then
    export ZIG_GLOBAL_CACHE_DIR="${ZIG_GLOBAL_CACHE_DIR:-$here/../../target/zig-cache}"
  fi
else
  cc=(clang)
fi
# Floats: no `a * b + c` in one step, which would round differently. Aliasing: objects are
# read through different struct types. Whether `char` has a sign depends on the system otherwise.
clang=("${cc[@]}" -std=gnu23 "$level" ${flags[@]+"${flags[@]}"} -ffp-contract=off
  -fno-strict-aliasing -fsigned-char -I "$here")
runtime=("$here/twinkle.c" "$here/twinkle_heap.c" "$here/twinkle_tasks.c")
parts="$(sed -n '2s,^// parts: ,,p' "$c")"
if [ "${parts:-1}" -gt 1 ] && [ -z "$whole" ]; then
  objects="$(mktemp -d)"
  trap 'rm -rf "$objects"' EXIT
  seq 0 $((parts - 1)) | xargs -P "${JOBS:-8}" -I @part@ \
    "${clang[@]}" -DTW_ONLY=@part@ -c "$c" -o "$objects/@part@.o"
  "${clang[@]}" "${runtime[@]}" "$objects"/*.o -o "$out" -lm
else
  "${clang[@]}" "$c" "${runtime[@]}" -o "$out" -lm
fi
