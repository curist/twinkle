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
#   tools/native/build.sh prog.tw -o prog --strip-debug
#                                                    an error shows its message, but not where it happened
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
source="" out="" whole="" strip="" debugger="" flags=() level="-O2"
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    # The allocator of the system lets the sanitizer see the end of each object. Without the
    # collector, which does not know that memory.
    --check) level="-O1"
      debugger=yes flags+=(-g -DTW_DEBUG -DTW_ALLOC_MALLOC -fsanitize=address,undefined -fno-sanitize-recover=all) ;;
    --whole) whole=yes ;;
    --strip-debug) strip=yes ;;
    --target) target="$2"; shift ;;
    -O*) level="$1" ;;
    -g) debugger=yes; flags+=(-g) ;;
    -*) flags+=("$1") ;;
    *) source="$1" ;;
  esac
  shift
done
if [ -z "$source" ] || [ -z "$out" ]; then
  sed -n '2,23s/^# \{0,1\}//p' "$0" >&2
  exit 2
fi

c="$source"
if [ "${source##*.}" = tw ]; then
  c="$out.c"
  log="$("$twk" build "$source" -o "$c" ${strip:+--strip-debug} 2>&1)" || { printf '%s\n' "$log" >&2; exit 1; }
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
# Frame pointers: a trace follows them, with the same few lines on each system, and so do debuggers. So nobody
# needs tables for unwinding.
clang=("${cc[@]}" -std=gnu23 "$level" ${flags[@]+"${flags[@]}"} -ffp-contract=off
  -fno-strict-aliasing -fsigned-char -fno-omit-frame-pointer
  -fno-unwind-tables -fno-asynchronous-unwind-tables -I "$here")
objects="$(mktemp -d "${TMPDIR:-/tmp}/twk.XXXXXX")"
trap 'rm -rf "$objects"' EXIT

parts="$(sed -n '2s,^// parts: ,,p' "$c")"
one_by_one() { seq 0 $((parts - 1)) | xargs -P "${JOBS:-8}" -I @part@ "$@"; }
only=(-DTW_ONLY=@part@)
if [ "${parts:-1}" -le 1 ] || [ -n "$whole" ]; then parts=1 only=(); fi

if [ -z "$strip" ] && [ "$(sed -n 3p "$c")" = "// traces: yes" ]; then
  clang+=(-DTW_TRACES)
  # Clang says in the assembly which line each call comes from, and `twk call-table` makes a table of that. The
  # data for debuggers itself only gets into the program with -g, and without the checksums of version 5, since
  # there is no file for each function. Zig adds a -c to -S, and clang warns of that, and of options for C at the
  # second step.
  # Outlining makes functions of instructions that are the same in several places, and calls in them come
  # from everywhere. Apple's clang does it below -O2.
  lines=(-gline-tables-only -gno-column-info) keep=()
  if [ -n "$debugger" ]; then lines=(-gdwarf-4) keep=(--for-debugger); fi
  one_by_one "${clang[@]}" ${only[@]+"${only[@]}"} ${lines[@]+"${lines[@]}"} -mno-outline \
    -Qunused-arguments -S "$c" -o "$objects/@part@.s"
  one_by_one "$twk" call-table "$objects/@part@.s" tw_calls_@part@ ${keep[@]+"${keep[@]}"}
  one_by_one "${clang[@]}" -Qunused-arguments -c "$objects/@part@.s" -o "$objects/@part@.o"
  # Of the same version as `twk`. It runs once, at the end, so only its size matters.
  renderer="$here/renderer.c"
  if [ ! -e "$renderer" ]; then renderer="$here/../../target/renderer.c"; fi
  "${clang[@]}" -Oz -I "$(dirname "$renderer")" -c "$here/twinkle_trace.c" -o "$objects/trace.o"
else
  one_by_one "${clang[@]}" ${only[@]+"${only[@]}"} -c "$c" -o "$objects/@part@.o"
  "${clang[@]}" -c "$here/twinkle_trace.c" -o "$objects/trace.o"
fi
printf '%s\n' twinkle twinkle_heap twinkle_tasks |
  xargs -P "${JOBS:-8}" -I @file@ "${clang[@]}" -c "$here/@file@.c" -o "$objects/@file@.o"
"${clang[@]}" "$objects"/*.o -o "$out" -lm
# On macOS, the data for debuggers stays in the objects, which are gone at the end.
if [ -n "$debugger" ] && [ -z "$target" ] && command -v dsymutil >/dev/null; then dsymutil "$out"; fi
