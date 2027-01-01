.PHONY: help test boot-test lint mistakes-test rust-test fuzz library-check native-test native-linux-test doc-examples stage0 stage2 boot-from-stage0 check-stage0 pin-seed seed-test bundle-cli quick-bundle-cli cli playground playground-dev fmt bench bench-guard bench-compare awfy clean npm-pack npm-publish npm-test records-in-variables-mistakes boxed-tails-mistakes small-helpers-mistakes index-checks-mistakes one-field-mistakes record-parameters-mistakes record-results-mistakes symbol-names-mistakes c-files-mistakes void-payload-mistakes value-discarding-mistakes semicolon-mistakes test-blocks-mistakes task-checks-mistakes dates-mistakes file-errors-mistakes parts-mistakes inlining-mistakes exports-mistakes workspace-mistakes machine-code-mistakes vector-trees-mistakes changed-files-mistakes unbound-reads-mistakes concat-mistakes texts-mistakes made-text-mistakes long-tests-mistakes pattern-alternatives-mistakes variants-without-name-mistakes inside-expressions-mistakes write-out-variants-mistakes bits-of-bools-mistakes shared-walks-mistakes named-arguments-mistakes field-defaults-mistakes

STAGE2_WASM ?= target/boot.wasm
# Runs the compiler in $$BOOT_WASM.
TWK_CLI     ?= node tools/js_runtime/node_main.mjs

# Source file sets — used for dependency tracking.
RUST_SRCS := $(shell find src -name '*.rs') Cargo.toml Cargo.lock
BOOT_SRCS := $(shell find boot -name '*.tw' -not -path 'boot/tests/*' -not -path 'boot/tmp/*' -not -path 'boot/repros/*' -not -path 'boot/prelude/*' -not -path 'boot/stdlib/*' -not -path 'boot/collector/*')
CORE_LIB_SRCS := $(shell find boot/prelude boot/stdlib boot/collector -name '*.tw') $(wildcard tools/native/twinkle*.[ch]) tools/npm/package.json \
	boot/native_trace_renderer.tw $(wildcard boot/lib/debug/*.tw boot/lib/source/*.tw)

help:
	@printf 'Twinkle development targets:\n'
	@printf '  make test              Run Rust, boot compiler, and JS runtime tests\n'
	@printf '  make boot-test         Run boot compiler test suite\n'
	@printf '  make rust-test         Run Rust test suite\n'
	@printf '  make npm-test          Run JS runtime/lib/CLI test suite\n'
	@printf '  make fuzz              Run random programs against models for a minute\n'
	@printf '  make library-check     Compare the library with models in Python (tools/library_check)\n'
	@printf '  make records-in-variables-mistakes  Check that the tests of that pass notice mistakes in it\n'
	@printf '  make record-parameters-mistakes  Check that the tests of second versions that take fields notice mistakes\n'
	@printf '  make record-results-mistakes  Check that the tests of functions that return fields notice mistakes\n'
	@printf '  make texts-mistakes     Check that the tests of comparing, joining and quoting strings notice mistakes\n'
	@printf '  make concat-mistakes    Check that the tests of `+` between strings, vectors and own types notice mistakes\n'
	@printf '  make made-text-mistakes  Check that the tests of the text made for records and enums notice mistakes\n'
	@printf '  make symbol-names-mistakes  Check that the tests of the names in the output notice mistakes\n'
	@printf '  make parts-mistakes  Check that the tests of work in several tasks notice mistakes\n'
	@printf '  make inlining-mistakes  Check that the tests of functions in place of calls notice mistakes\n'
	@printf '  make c-files-mistakes  Check that the tests of what keeps C files the same notice mistakes\n'
	@printf '  make boxed-tails-mistakes  Check that the tests of growing and shrinking boxed vectors notice mistakes in it\n'
	@printf '  make vector-trees-mistakes Check that the tests of the trees of vectors notice mistakes in them\n'
	@printf '  make variants-without-name-mistakes  Check that the tests of where a variant ends up without its name notice mistakes\n'
	@printf '  make inside-expressions-mistakes  Check that the tests of what an editor finds inside of expressions notice mistakes\n'
	@printf '  make write-out-variants-mistakes  Check that the tests of writing out variants and of missing arms notice mistakes\n'
	@printf '  make bits-of-bools-mistakes  Check that the tests of `|` between conditions notice mistakes\n'
	@printf '  make shared-walks-mistakes  Check that the tests of what is inside of a type or an operation notice mistakes\n'
	@printf '  make one-field-mistakes  Check that the tests of records with one field notice mistakes in it\n'
	@printf '  make small-helpers-mistakes  Check that the tests of helpers put in place of their calls notice mistakes in it\n'
	@printf '  make index-checks-mistakes  Check that the tests of indices out of range notice mistakes in their check\n'
	@printf '  make machine-code-mistakes  Check that the tests of machine code without C notice mistakes in it\n'
	@printf '  make void-payload-mistakes  Check that the tests of variants without their Void payload notice mistakes in it\n'
	@printf '  make unbound-reads-mistakes  Check that the tests of reads of variables that have no value yet notice mistakes\n'
	@printf '  make value-discarding-mistakes  Check that the tests of values that are dropped notice mistakes\n'
	@printf '  make pattern-alternatives-mistakes  Check that the tests of arms with several patterns notice mistakes\n'
	@printf '  make semicolon-mistakes task-checks-mistakes  Check that the tests of `;`, which is an error, notice mistakes\n'
	@printf '  make test-blocks-mistakes  Check that the tests of test blocks notice mistakes\n'
	@printf '  make long-tests-mistakes  Check that the tests of which tests take long notice mistakes\n'
	@printf '  make dates-mistakes    Check that the tests of dates and times notice mistakes in the library\n'
	@printf '  make file-errors-mistakes  Check that the tests of file errors notice a wrong path\n'
	@printf '  make stage2            Rebuild target/twk and target/boot.wasm, starting with the seed\n'
	@printf '  make bundle-cli        The same, and target/renderer.wasm for the compiler on Node\n'
	@printf '  make cli               Alias for bundle-cli\n'
	@printf '  make check-stage0      Build through the Rust compiler too, and compare (before merging)\n'
	@printf '  make pin-seed          Let builds start from the compiler of the current commit\n'
	@printf '  make seed-test         Check how the seed is made, kept and used\n'
	@printf '  make stage0            Build the Rust stage0 compiler\n'
	@printf '  make native-test       Compare native programs, through C, with Wasm\n'
	@printf '  make native-linux-test The same for Linux, in a container\n'
	@printf '  make fmt               Format boot compiler .tw source files\n'
	@printf '  make bench             Run the Vector benchmark suite (examples/performance/compiler/)\n'
	@printf '  make bench-guard       Check vector scaling/bulk-copy guards\n'
	@printf '  make bench-compare     Compare persistent collections with Clojure\n'
	@printf '  make awfy              Run the AWFY-style cross-language benchmark suite\n'
	@printf '  make playground        Build playground from latest published packages (no compiler build)\n'
	@printf '  make playground-dev    Dev server against the in-repo compiler (TWINKLE_LOCAL)\n'

# Fast day-to-day validation for boot compiler changes.
boot-test: target/boot.wasm target/renderer.wasm
	tools/twk_for_suites.sh test

# The linter over the project and all of its tests, also files that only have test blocks.
lint: target/twk
	target/twk lint

rust-test:
	cargo test --release

test: lint rust-test boot-test npm-test doc-examples seed-test mistakes-test index-checks-mistakes

# How the seed is made, kept and used, with small stand-ins for the compilers, and mistakes in that,
# each of which the tests have to notice.
seed-test:
	python3 tools/seed_test.py
	python3 tools/seed_test.py --mistakes

# That the scripts tools/*_mistakes.py see whether a mistake is noticed, with the target/twk that exists.
mistakes-test: target/boot.wasm target/renderer.wasm
	python3 tools/compiler_mistakes_test.py

# The examples of the documentation compile, with the target/twk that exists, and its tables have the names of the library.
doc-examples:
	python3 tools/check_doc_examples.py
	python3 tools/check_api_names.py

# Random programs with a known outcome (tools/program_fuzz/README.md), for the target/twk that
# exists. Example: make fuzz FUZZ_FLAGS="--seconds 600"
FUZZ_FLAGS ?= --seconds 60
fuzz:
	python3 tools/program_fuzz/run.py $(FUZZ_FLAGS)
	python3 tools/program_fuzz/run.py --formatted --seconds 20
	python3 tools/program_fuzz/record_mistakes.py

# Mistakes in the pass that keeps records in variables, each of which its tests have to notice, for
# the target/twk that exists.
records-in-variables-mistakes:
	python3 tools/records_in_variables_mistakes.py

# Mistakes in the second versions of functions, which take the fields of records, each of which the
# tests have to notice, for the target/twk that exists.
record-parameters-mistakes:
	python3 tools/record_parameters_mistakes.py

# Mistakes in the functions that return the fields of a record, each of which the tests have to
# notice, for the target/twk that exists.
record-results-mistakes:
	python3 tools/record_results_mistakes.py

# Mistakes in `+` between values that are not numbers, each of which the tests have to notice, for the
# target/twk that exists.
concat-mistakes:
	python3 tools/concat_mistakes.py

# Mistakes in how strings are compared, joined and quoted, each of which the tests of the library have to notice.
texts-mistakes:
	python3 tools/texts_mistakes.py

# Mistakes in the text that the compiler makes for records and enums, each of which the tests have to
# notice, for the target/twk that exists.
made-text-mistakes:
	python3 tools/made_text_mistakes.py

# Mistakes in the names that things get in the output, each of which the tests have to notice, for the
# target/twk that exists.
symbol-names-mistakes:
	python3 tools/symbol_names_mistakes.py

# Mistakes in how the compiler divides its work between tasks, each of which the tests have to notice, for the target/twk that exists.
parts-mistakes:
	python3 tools/parts_mistakes.py

# Mistakes in how our machine code puts functions in place of calls, each of which the tests have to notice, for the target/twk that exists.
inlining-mistakes:
	python3 tools/inlining_mistakes.py

# Mistakes in what a module offers to others, each of which the tests have to notice, for the target/twk that exists.
exports-mistakes:
	python3 tools/exports_mistakes.py

# Mistakes in the analysis of several programs together, each of which the tests have to notice, for the target/twk that exists.
workspace-mistakes:
	python3 tools/workspace_mistakes.py

# Mistakes in how the language server takes files that change on disk, each of which the tests have to notice, for the target/twk
# that exists.
changed-files-mistakes:
	python3 tools/changed_files_mistakes.py

# Mistakes in what keeps the C files of a program the same, in the store for what was compiled from them, and in what a build says that fails, each of which
# the tests have to notice, for the target/twk that exists.
c-files-mistakes:
	python3 tools/c_files_mistakes.py
	python3 tools/native_store_mistakes.py
	python3 tools/native_failures_mistakes.py

# Mistakes in how boxed vectors grow and shrink in place, each of which the tests have to notice, for
# the target/twk that exists.
boxed-tails-mistakes:
	python3 tools/boxed_tails_mistakes.py

# Mistakes in how the trees of vectors get more leaves, each of which the tests have to notice, for
# the target/twk that exists.
vector-trees-mistakes:
	python3 tools/vector_trees_mistakes.py

# Mistakes in how small helpers are put in place of their calls, each of which the tests have to
# notice, for the target/twk that exists.
small-helpers-mistakes:
	python3 tools/small_helpers_mistakes.py

# Mistakes in how an index is compared with a length, each of which the tests have to notice, for the target/twk that exists.
index-checks-mistakes:
	python3 tools/index_checks_mistakes.py

# Mistakes in the generator of machine code, each of which the tests have to notice, for the target/twk that exists.
machine-code-mistakes:
	python3 tools/native_codegen_mistakes.py
	python3 tools/native_known_values_mistakes.py

# Mistakes in how a record with one field becomes its field, each of which the tests have to
# notice, for the target/twk that exists.
one-field-mistakes:
	python3 tools/one_field_mistakes.py

# Mistakes in variants without their `Void` payload, each of which the tests have to notice, for the
# target/twk that exists.
void-payload-mistakes:
	python3 tools/void_payload_mistakes.py

# Mistakes in which reads of top-level variables are checked, each of which the tests have to notice.
unbound-reads-mistakes:
	python3 tools/unbound_reads_mistakes.py

# Mistakes in how values are dropped where `Void` is declared, each of which the tests have to notice,
# for the target/twk that exists.
value-discarding-mistakes:
	python3 tools/value_discarding_mistakes.py

# Mistakes in arms with several patterns, each of which the tests have to notice, for the
# target/twk that exists.
pattern-alternatives-mistakes:
	python3 tools/pattern_alternatives_mistakes.py

# Mistakes in calls with names of arguments, each of which the tests have to notice, for the target/twk that exists.
named-arguments-mistakes:
	python3 tools/named_arguments_mistakes.py

# Mistakes in defaults of fields, each of which the tests have to notice, for the target/twk that exists.
field-defaults-mistakes:
	python3 tools/field_defaults_mistakes.py

# Mistakes in how `;` is reported and taken out, each of which the tests have to notice, for the
# target/twk that exists.
semicolon-mistakes:
	python3 tools/semicolon_mistakes.py

variants-without-name-mistakes:
	python3 tools/variants_without_name_mistakes.py

write-out-variants-mistakes:
	python3 tools/write_out_variants_mistakes.py

bits-of-bools-mistakes:
	python3 tools/bits_of_bools_mistakes.py

inside-expressions-mistakes:
	python3 tools/inside_expressions_mistakes.py

shared-walks-mistakes:
	python3 tools/shared_walks_mistakes.py

# Mistakes in how test blocks are read and left out, for the target/twk that exists.
test-blocks-mistakes:
	python3 tools/test_blocks_mistakes.py

# Mistakes in which tests are named for their time, for the target/twk that exists.
long-tests-mistakes:
	python3 tools/long_tests_mistakes.py

# Mistakes in where a program with tasks can be stopped, each of which the tests have to notice, for
# the target/twk that exists.
task-checks-mistakes:
	python3 tools/task_checks_mistakes.py

# Mistakes in the library of dates and times, each of which its suites and the models in Python have to
# notice, for the target/twk that exists.
dates-mistakes:
	python3 tools/dates_mistakes.py

# Each operation of `@std.fs` with a wrong path in its error, which the tests have to notice.
file-errors-mistakes:
	python3 tools/file_errors_mistakes.py

# Every function of docs/API.md against a model (tools/library_check/README.md), for the
# target/twk that exists.
LIBRARY_CHECK_FLAGS ?= --cases 15 --seed 1
library-check:
	python3 tools/library_check/run.py $(LIBRARY_CHECK_FLAGS)

# Programs as native ones, through C, with the target/twk that exists. Some parts only:
#   tools/native/run_all.py connection limits
native-test: boot/lib/module/core_lib.tw
	python3 tools/native/run_all.py $(NATIVE_TEST_FLAGS)

# The same for Linux from another system, in a container. `--arch amd64` in LINUX_FLAGS is for the other
# processor, if the container system can emulate it.
native-linux-test: boot/lib/module/core_lib.tw
	tools/native/linux_check.sh $(LINUX_FLAGS)

# Build the Rust stage0 compiler used to bootstrap the self-hosted compiler.
# File target so downstream rules rebuild only when Rust sources change.
stage0: target/release/twk

target/release/twk: $(RUST_SRCS)
	cargo build --release

# target/twk and target/boot.wasm from the current boot sources, starting with the seed: a compiler that was built
# through stage0 once on this machine, from the commit in tools/seed.pin. It ends with a compiler that
# reproduces itself, so with which one it started makes no difference to the result.
stage2: $(STAGE2_WASM)

$(STAGE2_WASM): $(BOOT_SRCS) $(CORE_LIB_SRCS) boot/lib/module/core_lib.tw tools/seed.pin tools/seed.py tools/self_host.sh tools/js_runtime/runtime.mjs tools/js_runtime/node_main.mjs tools/js_runtime/node_host.mjs tools/js_runtime/write_all.mjs
	TWK_CLI="$(TWK_CLI)" tools/seed.py build $@

# The same compiler from the current sources through stage0, without a seed. Seeds are made by this
# target, in a copy of their commit, so its name and the place of its result have to stay.
FROM_STAGE0 := target/from-stage0
boot-from-stage0: target/release/twk boot/lib/module/core_lib.tw
	@mkdir -p $(FROM_STAGE0)
	@printf '\n==> Build the first compiler with stage0\n'
	./target/release/twk build boot/main.tw -o $(FROM_STAGE0)/first.wasm
	TWK_CLI="$(TWK_CLI)" tools/self_host.sh $(FROM_STAGE0)/first.wasm $(FROM_STAGE0)/boot.wasm

# Whether stage0 can still build the compiler, and both ways lead to the same bytes. For CI and before
# merging.
check-stage0: $(STAGE2_WASM)
	$(MAKE) boot-from-stage0
	@cmp $(STAGE2_WASM) $(FROM_STAGE0)/boot.wasm \
		|| { printf 'error: the compiler built from the seed is not the one built through stage0\n' >&2; exit 1; }
	@printf 'The seed and stage0 lead to the same compiler.\n'

# Builds start from the compiler of this commit from now on. Needed when the source of the compiler
# uses a feature or a library module that the seed does not know. COMMIT=... names another commit.
pin-seed:
	tools/seed.py pin $(COMMIT)

# It has a hash of the compiler. The script always runs, since Make does not notice a file that is gone,
# and writes only what is new.
boot/lib/module/core_lib.tw: FORCE
	@python3 tools/generate_core_lib.py

.PHONY: FORCE
FORCE:

# The compiler in target/boot.wasm builds itself as a native program, which needs a C compiler.
BUILD_TWK = BOOT_WASM=$(STAGE2_WASM) $(TWK_CLI) build boot/main.tw --native -o target/twk
BUILD_RENDERER = target/twk build boot/runtime_trace_renderer.tw --lib -o target/renderer.wasm

# Build the runtime trap-trace renderer library beside the boot compiler. It is
# a --lib artifact loaded on demand by the run_wasm boundary to render a child
# trap's source-mapped stack (see docs/plans/runtime-stack-traces.md).
target/renderer.wasm: target/twk boot/runtime_trace_renderer.tw $(wildcard boot/lib/debug/*.tw) $(wildcard boot/lib/source/*.tw)
	@printf '\n==> Build runtime trap-trace renderer -> $@\n'
	$(BUILD_RENDERER)

# tools/self_host.sh writes it together with target/boot.wasm, and it is the newer one. So this only does something if it is gone or old. Make
# itself would build it a second time, since it only sees that target/boot.wasm is new.
target/twk: $(STAGE2_WASM)
	@if [ ! -x $@ ] || [ $< -nt $@ ]; then echo '$(BUILD_TWK)'; $(BUILD_TWK); fi

# The native twk, target/boot.wasm, and what shows errors of programs that run as Wasm.
bundle-cli: stage2 target/twk target/renderer.wasm

cli: bundle-cli

# Rebuild the native twk from the existing target/boot.wasm without rebuilding
# the self-hosted payload. This is only correct when target/boot.wasm is already fresh.
# The renderer has to fit the compiler, so it is built again too. Not through its rule, which would
# build that again if a source is newer than target/boot.wasm.
quick-bundle-cli:
	$(BUILD_TWK)
	$(BUILD_RENDERER)

# ---------------------------------------------------------------------------
# Playground
# ---------------------------------------------------------------------------
#
# The playground is a plain Vite app that consumes the published packages
# (@twinkle-lang/twinkle for the compiler runtime + boot.wasm, and
# tree-sitter-twinkle for the grammar wasm + highlight query).
#
# `make playground` builds from the published packages (just npm + vite, no
# Rust/self-host) — this is what the GitHub Pages deploy runs, so the deploy
# stays cheap. It installs the latest published @twinkle-lang/twinkle +
# tree-sitter-twinkle at build time, so the live site always tracks the newest
# publish with no lockfile bump (publish, then push — done). `--no-save` keeps
# the committed package.json/lock untouched.
#
# `make playground-dev` runs the dev server against the in-repo compiler: it
# builds target/boot.wasm and sets TWINKLE_LOCAL=1 so Vite aliases the package
# specifiers to current in-repo artifacts, letting you test unreleased changes.

# Ensure playground npm deps are installed (pinned; used by playground-dev)
playground/node_modules: playground/package.json playground/package-lock.json
	cd playground && npm ci && touch node_modules

# Build from the latest published packages (cheap; no compiler build).
playground:
	cd playground && npm install --no-save @twinkle-lang/twinkle@latest tree-sitter-twinkle@latest && npx vite build

# Test the built playground (playground/dist) in real browsers. They are installed
# once with `cd playground && npx playwright install chromium firefox webkit`.
# Example: BROWSERS=webkit make playground-test
.PHONY: playground-test
playground-test:
	cd playground && node --test test/*.test.mjs

# Tree-sitter grammar wasm (rebuild when the grammar changes; needs Docker)
tree-sitter-twinkle/tree-sitter-twinkle.wasm: tree-sitter-twinkle/grammar.js tree-sitter-twinkle/src/scanner.c
	cd tree-sitter-twinkle && npx tree-sitter generate && npx tree-sitter build --wasm

# Dev server against the in-repo compiler (TWINKLE_LOCAL aliases to in-repo
# artifacts), so unreleased compiler/runtime changes show up in the playground.
# web.mjs self-loads boot.wasm via `new URL('./boot.wasm', import.meta.url)`, so
# stage it next to web.mjs (the published package ships it flattened). The bridge
# is embedded in runtime.mjs via bridge_bytes.mjs, so no bridge.wasm is staged.
playground-dev: $(STAGE2_WASM) tools/js_runtime/bridge_bytes.mjs tools/js_runtime/runtime.mjs tools/js_runtime/web.mjs tree-sitter-twinkle/tree-sitter-twinkle.wasm playground/node_modules
	cp $(STAGE2_WASM) tools/js_runtime/boot.wasm
	cd playground && TWINKLE_LOCAL=1 npx vite

# Run the Vector benchmark suite (RRB Gate B baselines). See examples/performance/compiler/README.md.
# Pass BENCH=<name> to run a single benchmark, e.g. `make bench BENCH=concat_prepend`.
BENCH ?=
bench: target/twk
	@for f in $(if $(BENCH),examples/performance/compiler/$(BENCH).tw,$(sort $(wildcard examples/performance/compiler/*.tw))); do \
		printf '\n==> %s\n' "$$f"; \
		target/twk run "$$f" || exit 1; \
	done

bench-guard: target/twk
	python3 tools/check_vector_scaling.py

bench-compare: target/twk
	python3 tools/bench_persistent_compare.py

# Run the AWFY-style cross-language benchmark suite. See examples/performance/awfy/README.md.
awfy: target/twk
	@examples/performance/awfy/run.sh

# Format the boot project's reachable modules (project mode over the configured
# entries in twinkle.toml). Note: this excludes the bundled stdlib/prelude
# sources and unreachable trees (bench/, repros/); format those explicitly.
fmt: target/twk
	@target/twk fmt

clean:
	cargo clean
	rm -rf target/boot.wasm target/from-stage0 target/twk

# ---------------------------------------------------------------------------
# npm package (@twinkle-lang/twinkle)
# ---------------------------------------------------------------------------

# Stage a self-contained npm package into target/npm/ and build the tarball.
# Depends on a fresh self-hosted payload.
npm-pack: $(STAGE2_WASM) tools/build_npm_pkg.sh tools/npm/package.json tools/npm/README.md $(wildcard tools/js_runtime/*.mjs)
	tools/build_npm_pkg.sh
	cd target/npm && npm pack

# Publish the staged package to npm (requires `npm login` and the
# @twinkle-lang organization to exist).
npm-publish: $(STAGE2_WASM) tools/build_npm_pkg.sh tools/npm/package.json tools/npm/README.md $(wildcard tools/js_runtime/*.mjs)
	tools/build_npm_pkg.sh
	cd target/npm && npm publish

# Run the JS runtime/lib/CLI test suite. web.test.mjs reads ./boot.wasm next to
# web.mjs and index.mjs's compile() prefers it, so stage a fresh copy first —
# otherwise a stale playground-dev artifact silently shadows the current build.
npm-test: $(STAGE2_WASM)
	cp $(STAGE2_WASM) tools/js_runtime/boot.wasm
	node --test tools/js_runtime/*.test.mjs
