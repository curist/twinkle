#!/usr/bin/env bash
# Builds the compiler from the source here with the native target/twk that exists, lints and tests
# the candidate, and promotes it to target/twk only when all pass.
#
#   tools/iterate_twk.sh
#
# If anything fails, target/twk stays as it was, and `make bundle-cli` builds it again from the seed.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
candidate="target/twk.next"

if [ ! -x target/twk ]; then
  echo 'error: there is no target/twk; run `make bundle-cli` to build it from the seed' >&2
  exit 1
fi

left_unchanged() {
  echo "error: $1; target/twk is unchanged. Run \`make bundle-cli\` to build from the seed." >&2
  exit 1
}

rm -f "$candidate"
printf '\n==> Build the candidate compiler with target/twk\n'
target/twk build boot/main.tw --native -o "$candidate" || left_unchanged 'target/twk could not build the compiler'

printf '\n==> Lint the compiler with the candidate\n'
# Just the compiler source; the whole project also lints the tests and is slower.
"$candidate" lint boot/main.tw || left_unchanged 'the candidate failed the lint'

printf '\n==> Test the candidate compiler\n'
# The fast set: the compiler's own blocks, the library and the tests of the language and the compiler,
# plus the open-results program test, whose blocks are short now. The rest of boot/tests/programs
# still compiles many programs; run `make boot-test` or `tools/native/suite_check.py` for all of it.
"$candidate" test boot/tests/library boot/compiler boot/lib boot/tests/language boot/tests/compiler \
  boot/tests/programs/open_results.tw \
  || left_unchanged 'the candidate failed the tests'

mv -f "$candidate" target/twk
printf '\nThe candidate passed the checks and tests, and is now target/twk.\n'
