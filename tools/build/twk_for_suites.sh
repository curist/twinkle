#!/usr/bin/env bash
# The compiler that runs the tests of the compiler itself. It is the one on Node, because the tests in tools/checks/native/tests_that_run_wasm.txt
# call `proc.run_wasm`, which a native program cannot do. When that list is empty, whoever uses this takes target/twk, and this file goes.
set -euo pipefail
exec "$(dirname "$0")/twk_on_node.sh" "$@"
