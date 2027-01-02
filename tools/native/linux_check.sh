#!/usr/bin/env bash
# The tests of native programs for Linux, on a machine with another system: programs are compiled here,
# and run in a container.
#
#   tools/native/linux_check.sh [--arch arm64|amd64] [PART ...]      parts of run_all.py
#   tools/native/linux_check.sh [--arch arm64|amd64] -- COMMAND ...  a single check, or anything else
#
# The other processor needs a container system that can emulate it. On a Linux machine this is of no
# use: run_all.py alone does it there. NATIVE_IMAGE is an image with a shell, `bash` and nothing else that
# matters, NATIVE_MEMORY the memory of the container, TW_HEAP_MB the most that one program gets, and JOBS
# the most programs at a time. Their default values cover `suite`.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
arch=arm64
if [ "${1:-}" = --arch ]; then arch="$2"; shift 2; fi
case "$arch" in
  arm64) processor=aarch64 ;;
  amd64) processor=x86_64 ;;
  *) echo "no processor $arch" >&2; exit 2 ;;
esac
# By its hash, so that it is the same each time: Debian 12, for both processors.
image="${NATIVE_IMAGE:-debian@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c}"

mkdir -p "$root/target"
TMPDIR="$(mktemp -d "$root/target/linux-check.XXXXXX")"
NATIVE_CONTAINER="twinkle-native-$$"
finish() {
  docker rm -f "$NATIVE_CONTAINER" >/dev/null 2>&1 || true
  rm -rf "$TMPDIR"
}
trap finish EXIT
# The suite runs its tests in tasks side by side (boot/tests/helpers/in_tasks.tw), and suite_check.py runs
# two builds of it at once. Each program needs a few GB, and the container leaves room for two of them plus
# the runtime and test files. JOBS matches the container's processors, so other parts share that bound.
export NATIVE_PROCESSORS=2 # system_check.py asks a program how many it finds
docker run -d --rm --init --name "$NATIVE_CONTAINER" --platform "linux/$arch" --user "$(id -u):$(id -g)" \
  --network none --ulimit core=0 --memory "${NATIVE_MEMORY:-8g}" --cpus "$NATIVE_PROCESSORS" -v "$root:$root" -w "$root" "$image" \
  sleep infinity >/dev/null

export TMPDIR NATIVE_CONTAINER
export NATIVE_TARGET="${NATIVE_TARGET:-$processor-linux-musl}"
export NATIVE_RUN="$here/in_container.sh"
export TW_HEAP_MB="${TW_HEAP_MB:-3000}" JOBS="${JOBS:-$NATIVE_PROCESSORS}"
# The compiler does not build itself with so little memory, but other programs.
export SELF_BUILD_FLAGS="${SELF_BUILD_FLAGS:---entry examples/performance/native/awfy.tw}"
if [ "${1:-}" = -- ]; then
  shift
  "$@"
else
  python3 "$here/run_all.py" --jobs 1 "$@"
fi
