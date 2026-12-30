#!/usr/bin/env bash
# Compile a Twinkle program to a native one, through C.
#
#   tools/native/build.sh prog.tw -o prog            optimized (-O2)
#   tools/native/build.sh prog.tw -o prog -O0        any other options go to clang
#   tools/native/build.sh prog.tw -o prog --check    with the sanitizers of clang and a check of
#                                                    the type of each object at each access
#   tools/native/build.sh DIR     -o prog            from the C that `twk build prog.tw --c-files DIR` wrote
#   tools/native/build.sh prog.c  -o prog            from C written by hand, in one file
#   tools/native/build.sh prog.tw -o prog --verbose  says which files clang compiled
#   tools/native/build.sh prog.tw -o prog --target x86_64-linux-musl
#                                                    for another system, with zig. So does NATIVE_TARGET.
#                                                    For Linux this is one file that needs no library
#
# The C of a program comes in files that stay the same when their part of the program does. Every file
# that was compiled is kept in a store, under a hash of all that goes into it: its text, the headers
# here, the options, and version and system of the compiler. A build compiles what is not in
# the store, so a first build is one that finds nothing. NATIVE_STORE is the folder (default:
# target/native-store), and NATIVE_STORE_MB its limit, above which the files go that were not used for
# the longest time.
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
source="" out="" verbose="" flags=() level="-O2"
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    # The allocator of the system lets the sanitizer see the end of each object. Without the
    # collector, which does not know that memory.
    --check) level="-O1"
      flags+=(-g -DTW_DEBUG -DTW_ALLOC_MALLOC -fsanitize=address,undefined -fno-sanitize-recover=all) ;;
    --verbose) verbose=yes ;;
    --target) target="$2"; shift ;;
    -O*) level="$1" ;;
    -*) flags+=("$1") ;;
    *) source="$1" ;;
  esac
  shift
done
if [ -z "$source" ] || [ -z "$out" ]; then
  sed -n '2,29s/^# \{0,1\}//p' "$0" >&2
  exit 2
fi

temporary="$(mktemp -d "${TMPDIR:-/tmp}/native.XXXXXX")"
trap 'rm -rf "$temporary"' EXIT
if [ "${source##*.}" = tw ]; then
  log="$("$twk" build "$source" --c-files "$temporary/c" 2>&1)" || { printf '%s\n' "$log" >&2; exit 1; }
  source="$temporary/c"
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
# The last two keep the place of this folder, and the temporary one where clang runs, out of what is compiled.
# Zig writes the second into each program for Linux, also without -g.
options=(-std=gnu23 "$level" ${flags[@]+"${flags[@]}"} -ffp-contract=off -fno-strict-aliasing
  -fsigned-char -ffile-prefix-map="$here"=. -fdebug-compilation-dir=.)
clang=("${cc[@]}" "${options[@]}" -I "$here")

out="$(cd "$(dirname "$out")" && pwd)/$(basename "$out")"
export LC_ALL=C

# Copies, since somebody else could write into the folder while clang reads. Then the hash would be of
# another text. Only the files in the list belong to the program: others can be from an earlier build.
files="$temporary/files"
mkdir "$files"
if [ -d "$source" ]; then
  if [ ! -s "$source/files.txt" ]; then
    echo "$source has no C of a program: files.txt is missing, or empty as after a build that did not end" >&2
    exit 1
  fi
  (cd "$source" && tr '\n' '\0' < files.txt | files="$files" xargs -0 sh -c 'cp -- "$@" "$files"' sh)
  . "$here/c_libraries.sh"
  outside "$source" "$files" "${clang[@]}"
else
  # C by hand can include what nobody here knows of. So the text that counts is what clang makes of it.
  # Not as `.i`, since zig takes no processor for such a file.
  "${clang[@]}" -E "$source" -o "$files/$(basename "$source")"
fi
cp "$here/twinkle.c" "$here/twinkle_heap.c" "$here/twinkle_tasks.c" "$files"

sums() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
# What all files have in common. Without the folder of this script, which the option for it names.
# In the temporary folder, since `zig cc --version` leaves an empty file where it runs.
common="$({
  cd "$temporary"
  printf '%s\n' "${cc[@]}" "${options[@]//"$here"/}"
  command -v "${cc[0]}"
  if [ "${cc[0]}" = zig ]; then zig version; else "${cc[0]}" --version; fi
  uname -srm
  printf '%s\n' "${SDKROOT:-}" "${CPATH:-}" "${C_INCLUDE_PATH:-}" "${MACOSX_DEPLOYMENT_TARGET:-}"
  cat "$here"/*.h
} | sums | cut -c 1-20)"
if [ -d "$here/../../target" ]; then store="$here/../../target/native-store"; else store="${TMPDIR:-/tmp}/native-store"; fi
store="${NATIVE_STORE:-$store}"
mkdir -p "$store"
store="$(cd "$store" && pwd)"
objects="$(mktemp -d "$store/building.XXXXXX")"
trap 'rm -rf "$temporary" "$objects"' EXIT
# Zig keeps each object as well, but without a limit. What it has for all programs is in its global cache.
export ZIG_LOCAL_CACHE_DIR="$objects/zig"

# Takes what the store has, as links: they are there or not, and stay when another build removes the
# file from the store.
cd "$files"
sums -- * | while read -r sum name; do printf '%s %s\n' "${name#\*}" "$common-${sum:0:40}.o"; done > "$temporary/keys"
found=()
while read -r name key; do
  if [ -e "$store/$key" ]; then found+=("$store/$key"); fi
done < "$temporary/keys"
if [ ${#found[@]} -gt 0 ]; then
  ln "${found[@]}" "$objects" 2>/dev/null || true
  touch -c "${found[@]}"
fi

# Compiles the others, the largest first. An object gets its name in the store only when it is complete.
while read -r name key; do
  if [ ! -e "$objects/$key" ]; then printf '%s %s\n' "$name" "$key"; fi
done < "$temporary/keys" > "$temporary/missing"
if [ -s "$temporary/missing" ]; then
  if [ -n "${project:-}" ]; then check_declarations "$temporary/missing" "$temporary" "${clang[@]}"; fi
  while read -r name key; do printf '%s %s %s\n' "$(wc -c < "$name")" "$name" "$key"; done < "$temporary/missing" |
    sort -rn | sed 's/^ *[0-9]* //' | tr ' ' '\n' |
    store="$store" objects="$objects" xargs -P "${JOBS:-8}" -n 2 bash -c '
      name="${*: -2:1}" key="${*: -1}"
      "${@:1:$#-2}" -c "$name" -o "$objects/$key.new" || exit 255
      mv "$objects/$key.new" "$objects/$key"
      # Another build can make the same file now, and `ln -f` fails if it does so between its two steps.
      ln "$objects/$key" "$objects/$key.new"
      mv -f "$objects/$key.new" "$store/$key"' bash "${clang[@]}"
  # Keeps what was used last. Folders are of builds that run, or of some that somebody ended. Other builds do the same
  # at the same time, so what is listed can be gone already. That is no error of this build.
  {
    ls -lt "$store" | awk -v most="$((${NATIVE_STORE_MB:-1000} << 20))" \
      '/^-/ { all += $5; if (all > most) print $NF }' | (cd "$store" && xargs rm -f)
    find "$store" -maxdepth 1 -name 'building.*' -mtime +1 -exec rm -rf {} +
  } 2>/dev/null || true
fi
if [ -n "$verbose" ]; then
  echo "compiled $(wc -l < "$temporary/missing" | tr -d ' ') of $(wc -l < "$temporary/keys" | tr -d ' ') files:" \
    $(cut -d ' ' -f 1 "$temporary/missing") >&2
fi
# In the order of the names of the files, so that a change moves nothing else in the program. Not under the names
# from the store, since the linker of zig sorts by name, and those are hashes.
mkdir "$objects/named"
objects_in_order=()
while read -r name key; do
  ln "$objects/$key" "$objects/named/$name.o"
  objects_in_order+=("$objects/named/$name.o")
done < "$temporary/keys"
link=("${clang[@]}" "${objects_in_order[@]}" -o "$out" ${libraries[@]+"${libraries[@]}"} -lm)
if [ "$(uname -s)" != Darwin ] || [ -n "$target" ]; then
  "${link[@]}"
elif [[ " ${flags[*]+"${flags[*]}"}" == *" -g"* ]]; then
  # On macOS the lines are only in the object files, which go now.
  "${link[@]}"
  dsymutil "$out"
else
  # On macOS a program has the names of these files, which are different each time. This leaves them out.
  "${link[@]}" -Wl,-S
fi
