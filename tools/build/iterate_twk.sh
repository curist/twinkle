#!/usr/bin/env bash
# Builds the compiler from the source here with the native target/twk that exists, lints and tests
# the candidate, and promotes it to target/twk only when all pass.
#
#   tools/build/iterate_twk.sh
#
# If anything fails, target/twk stays as it was, and `make build` builds it again from the seed.
set -euo pipefail

root="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$root"
candidate="target/twk.next"

if [ ! -x target/twk ]; then
  echo 'error: there is no target/twk; run `make build` to build it from the seed' >&2
  exit 1
fi

left_unchanged() {
  echo "error: $1; target/twk is unchanged. Run \`make build\` to build from the seed." >&2
  exit 1
}

rm -f "$candidate"
printf '\n==> Build the candidate compiler with target/twk\n'
target/twk build src/main.tw --native -o "$candidate" || left_unchanged 'target/twk could not build the compiler'

printf '\n==> Lint the compiler with the candidate\n'
# Just the compiler source; the whole project also lints the tests and is slower.
"$candidate" lint src/main.tw || left_unchanged 'the candidate failed the lint'

printf '\n==> Test the candidate compiler\n'
# Each invocation builds one program. Give the library and language blocks a small
# program of their own, then share the compiler among all tests that need it.
# Start the slower program tests early so they can run alongside the shorter blocks.
# Both groups already use all available cores.
failed=false
run_group() {
  "$candidate" test "$@" || {
    # Report failures from both groups, but stop on interruption.
    if [ "$?" -ne 1 ]; then
      left_unchanged 'the test runner stopped unexpectedly'
    fi
    failed=true
  }
}

run_group src/tests/library src/tests/language src/tests/helpers/own_folder.tw
run_group src/tests/programs/open_results.tw src/tests/compiler src/compiler src/lib
if [ "$failed" = true ]; then
  left_unchanged 'the candidate failed the tests'
fi

mv -f "$candidate" target/twk
printf '\nThe candidate passed the checks and tests, and is now target/twk.\n'
