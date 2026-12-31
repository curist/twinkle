.PHONY: help test boot-test rust-test fuzz library-check native-test native-linux-test doc-examples stage0 stage2 bundle-cli quick-bundle-cli cli playground playground-dev fmt bench bench-guard bench-compare awfy clean npm-pack npm-publish npm-test records-in-variables-mistakes boxed-tails-mistakes small-helpers-mistakes one-field-mistakes record-parameters-mistakes record-results-mistakes symbol-names-mistakes c-files-mistakes void-payload-mistakes value-discarding-mistakes semicolon-mistakes test-blocks-mistakes task-checks-mistakes dates-mistakes file-errors-mistakes parts-mistakes

STAGE1_WASM ?= target/boot-stage1.wasm
STAGE2_WASM ?= target/boot.wasm
STAGE3_WASM ?= target/selfhost/stage3.wasm
STAGE4_WASM ?= target/selfhost/stage4.wasm
DENO_BIN    ?= deno
# The compiler and the programs it runs get a stack of 128 MB. V8 gives a stack for
# suspendable Wasm the smaller of the two sizes in this file, so both must be raised.
DENO_V8_FLAGS := $(shell cat tools/deno_v8_flags)
TWK_CLI     ?= $(DENO_BIN) run --v8-flags=$(DENO_V8_FLAGS) --allow-read --allow-write --allow-env --allow-run tools/js_runtime/deno_main.mjs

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
	@printf '  make symbol-names-mistakes  Check that the tests of the names in the output notice mistakes\n'
	@printf '  make parts-mistakes  Check that the tests of work in several tasks notice mistakes\n'
	@printf '  make c-files-mistakes  Check that the tests of what keeps C files the same notice mistakes\n'
	@printf '  make boxed-tails-mistakes  Check that the tests of growing and shrinking boxed vectors notice mistakes in it\n'
	@printf '  make one-field-mistakes  Check that the tests of records with one field notice mistakes in it\n'
	@printf '  make small-helpers-mistakes  Check that the tests of helpers put in place of their calls notice mistakes in it\n'
	@printf '  make void-payload-mistakes  Check that the tests of variants without their Void payload notice mistakes in it\n'
	@printf '  make value-discarding-mistakes  Check that the tests of values that are dropped notice mistakes\n'
	@printf '  make semicolon-mistakes task-checks-mistakes  Check that the tests of `;`, which is an error, notice mistakes\n'
	@printf '  make test-blocks-mistakes  Check that the tests of test blocks notice mistakes\n'
	@printf '  make dates-mistakes    Check that the tests of dates and times notice mistakes in the library\n'
	@printf '  make file-errors-mistakes  Check that the tests of file errors notice a wrong path\n'
	@printf '  make stage0            Build the Rust stage0 compiler\n'
	@printf '  make stage2            Rebuild target/boot.wasm via self-host loop\n'
	@printf '  make quick-stage2      Rebuild target/boot.wasm from its previous version, without stage0\n'
	@printf '  make bundle-cli        Rebuild stage2 payload and build Deno target/twk\n'
	@printf '  make cli               Alias for bundle-cli\n'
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
boot-test: target/twk
	target/twk test

rust-test:
	cargo test --release

test: rust-test boot-test npm-test doc-examples

# The examples of the documentation compile, with the target/twk that exists.
doc-examples:
	python3 tools/check_doc_examples.py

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

# Mistakes in the names that things get in the output, each of which the tests have to notice, for the
# target/twk that exists.
symbol-names-mistakes:
	python3 tools/symbol_names_mistakes.py

# Mistakes in how the compiler divides its work between tasks, each of which the tests have to notice, for the target/twk that exists.
parts-mistakes:
	python3 tools/parts_mistakes.py

# Mistakes in what keeps the C files of a program the same, and in the store for what was compiled from them, each of which the tests have to notice, for the
# target/twk that exists.
c-files-mistakes:
	python3 tools/c_files_mistakes.py
	python3 tools/native_store_mistakes.py

# Mistakes in how boxed vectors grow and shrink in place, each of which the tests have to notice, for
# the target/twk that exists.
boxed-tails-mistakes:
	python3 tools/boxed_tails_mistakes.py

# Mistakes in how small helpers are put in place of their calls, each of which the tests have to
# notice, for the target/twk that exists.
small-helpers-mistakes:
	python3 tools/small_helpers_mistakes.py

# Mistakes in how a record with one field becomes its field, each of which the tests have to
# notice, for the target/twk that exists.
one-field-mistakes:
	python3 tools/one_field_mistakes.py

# Mistakes in variants without their `Void` payload, each of which the tests have to notice, for the
# target/twk that exists.
void-payload-mistakes:
	python3 tools/void_payload_mistakes.py

# Mistakes in how values are dropped where `Void` is declared, each of which the tests have to notice,
# for the target/twk that exists.
value-discarding-mistakes:
	python3 tools/value_discarding_mistakes.py

# Mistakes in how `;` is reported and taken out, each of which the tests have to notice, for the
# target/twk that exists.
semicolon-mistakes:
	python3 tools/semicolon_mistakes.py

# Mistakes in how test blocks are read and left out, for the target/twk that exists.
test-blocks-mistakes:
	python3 tools/test_blocks_mistakes.py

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

# Refresh target/boot.wasm from current boot sources and verify the fixed point.
# Stage0 (Rust) → stage1, stage1 → stage2, stage2 → stage3, stage3 → stage4.
# Compare stage3 == stage4 (both built by boot compilers, avoiding Rust/boot
# encoder divergence in the stage2 vs stage3 comparison). If stage2 == stage3
# already, stage4 would be built by the same compiler again, so it is skipped.
stage2: $(STAGE2_WASM)

# Rebuild target/boot.wasm from its previous version, without stage0. Faster, but
# does not show that stage0 can still build the compiler; `make stage2` does.
.PHONY: quick-stage2
quick-stage2: boot/lib/module/core_lib.tw
	STAGE2_WASM="$(STAGE2_WASM)" TWK_CLI="$(TWK_CLI)" tools/quick_stage2.sh

# After a quick rebuild target/boot.wasm is newer than the sources. An explicit
# request for the full loop must run it all the same.
QUICK_MARK := $(STAGE2_WASM).quick
ifneq ($(filter stage2 bundle-cli cli,$(MAKECMDGOALS)),)
ifneq ($(wildcard $(QUICK_MARK)),)
.PHONY: $(STAGE2_WASM)
endif
endif

# It has a hash of the compiler.
boot/lib/module/core_lib.tw: $(CORE_LIB_SRCS) $(filter-out boot/lib/module/core_lib.tw,$(BOOT_SRCS)) tools/generate_core_lib.py
	python3 tools/generate_core_lib.py
	@if [ -x target/twk ]; then \
		target/twk fmt boot/lib/module/core_lib.tw; \
	else \
		printf 'target/twk not available; skipping core_lib formatting\n'; \
	fi

$(STAGE2_WASM): $(BOOT_SRCS) $(CORE_LIB_SRCS) boot/lib/module/core_lib.tw target/release/twk tools/js_runtime/runtime.mjs tools/js_runtime/deno_main.mjs tools/js_runtime/node_host.mjs
	@printf '\n==> Build stage1 compiler with stage0 -> $(STAGE1_WASM)\n'
	./target/release/twk build boot/main.tw -o $(STAGE1_WASM)
	@printf '\n==> Build bridge module via stage1\n'
	BOOT_WASM=$(STAGE1_WASM) $(TWK_CLI) run boot/tests/gen_bridge_wasm.tw
	@printf '\n==> Embed bridge bytes into the JS runtime\n'
	node tools/generate_bridge_bytes.mjs
	@printf '\n==> Self-hosted project check via stage1\n'
	BOOT_WASM=$(STAGE1_WASM) $(TWK_CLI) check
	@printf '\n==> Build stage2 compiler with stage1 -> $(STAGE2_WASM)\n'
	BOOT_WASM=$(STAGE1_WASM) $(TWK_CLI) build -o $(STAGE2_WASM)
	@printf '\n==> Build stage3 compiler with stage2 -> $(STAGE3_WASM)\n'
	@mkdir -p $(dir $(STAGE3_WASM))
	BOOT_WASM=$(STAGE2_WASM) $(TWK_CLI) build -o $(STAGE3_WASM)
	@if cmp -s $(STAGE2_WASM) $(STAGE3_WASM); then \
		printf '\nFixed point reached: stage2 == stage3\n'; \
	else \
		printf '\n==> Adopt stage3 as stage2 (converge to boot-compiled baseline)\n'; \
		cp $(STAGE3_WASM) $(STAGE2_WASM) || exit 1; \
		printf '\n==> Build stage4 compiler with stage3 -> $(STAGE4_WASM)\n'; \
		BOOT_WASM=$(STAGE2_WASM) $(TWK_CLI) build -o $(STAGE4_WASM) || exit 1; \
		printf '\n==> Compare stage3 and stage4 WASM\n'; \
		cmp -s $(STAGE2_WASM) $(STAGE4_WASM) \
			&& printf 'Fixed point reached: stage3 == stage4\n' \
			|| { printf 'error: fixed point mismatch; compare files: $(STAGE2_WASM) $(STAGE4_WASM)\n' >&2; exit 1; }; \
	fi
	@rm -f $(QUICK_MARK)
	@printf '\nSelf-host loop completed successfully.\n'

BUILD_RENDERER = BOOT_WASM=$(STAGE2_WASM) $(TWK_CLI) build boot/runtime_trace_renderer.tw --lib -o target/renderer.wasm

# Build the runtime trap-trace renderer library beside the boot compiler. It is
# a --lib artifact loaded on demand by the run_wasm boundary to render a child
# trap's source-mapped stack (see docs/plans/runtime-stack-traces.md).
target/renderer.wasm: $(STAGE2_WASM) boot/runtime_trace_renderer.tw $(wildcard boot/lib/debug/*.tw) $(wildcard boot/lib/source/*.tw)
	@printf '\n==> Build runtime trap-trace renderer -> $@\n'
	$(BUILD_RENDERER)

# Build the Deno standalone CLI from target/boot.wasm.
target/twk: $(STAGE2_WASM) target/renderer.wasm tools/build_deno_cli.sh tools/deno_v8_flags tools/js_runtime/runtime.mjs tools/js_runtime/deno_main.mjs tools/js_runtime/node_host.mjs
	DENO_BIN="$(DENO_BIN)" tools/build_deno_cli.sh

# Full standalone CLI rebuild: stage2 payload + Deno compile.
bundle-cli: stage2 target/twk

cli: bundle-cli

# Rebuild the standalone CLI from the existing target/boot.wasm without rebuilding
# the self-hosted payload. This is only correct when target/boot.wasm is already fresh.
# The renderer has to fit the compiler, so it is built again too. Not through its rule, which would
# start with stage0 if a source is newer than target/boot.wasm.
quick-bundle-cli:
	$(BUILD_RENDERER)
	DENO_BIN="$(DENO_BIN)" tools/build_deno_cli.sh

# ---------------------------------------------------------------------------
# Playground
# ---------------------------------------------------------------------------
#
# The playground is a plain Vite app that consumes the published packages
# (@twinkle-lang/twinkle for the compiler runtime + boot.wasm, and
# tree-sitter-twinkle for the grammar wasm + highlight query).
#
# `make playground` builds from the published packages (just npm + vite, no
# Rust/Deno/self-host) — this is what the GitHub Pages deploy runs, so the deploy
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
	rm -rf target/boot.wasm target/boot-stage1.wasm target/twk target/deno-assets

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
