.PHONY: help test bench iterate build bootstrap stage0 boot-from-stage0 pin-seed fmt clean playground playground-dev npm-pack npm-publish

STAGE2_WASM ?= target/boot.wasm
# Runs the compiler in $$BOOT_WASM.
TWK_CLI     ?= node tools/js_runtime/node_main.mjs

# Test part options; defaults live in tools/test.py.
export STAGE2_WASM NAME FUZZ_FLAGS LIBRARY_CHECK_FLAGS NATIVE_TEST_FLAGS LINUX_FLAGS

# Source file sets — used for dependency tracking.
RUST_SRCS := $(shell find src -name '*.rs') Cargo.toml Cargo.lock
BOOT_SRCS := $(shell find boot -name '*.tw' -not -path 'boot/tests/*' -not -path 'boot/tmp/*' -not -path 'boot/repros/*' -not -path 'boot/prelude/*' -not -path 'boot/stdlib/*' -not -path 'boot/collector/*')
CORE_LIB_SRCS := $(shell find boot/prelude boot/stdlib boot/collector -name '*.tw') $(wildcard tools/native/twinkle*.[ch]) tools/npm/package.json \
	boot/native_trace_renderer.tw $(wildcard boot/lib/debug/*.tw boot/lib/source/*.tw)

help:
	@printf 'Twinkle development targets:\n'
	@printf '  make test              Run the default tests (TEST=list for parts, TEST="boot npm" for some, TEST=all)\n'
	@printf '  make bench             Run the vector benchmarks (BENCH=list for parts, BENCH="guard awfy", BENCH name, BENCH=all)\n'
	@printf '  make build             Rebuild target/twk, target/boot.wasm and target/renderer.wasm, starting with the seed\n'
	@printf '  make bootstrap         Rebuild target/twk and target/boot.wasm, without target/renderer.wasm\n'
	@printf '  make iterate           Build a candidate twk with target/twk, lint and test it, then promote it\n'
	@printf '  make pin-seed          Let builds start from VERSION=..., a release on npm\n'
	@printf '  make stage0            Build the Rust stage0 compiler\n'
	@printf '  make fmt               Format boot compiler .tw source files\n'
	@printf '  make playground        Build playground from latest published packages (no compiler build)\n'
	@printf '  make playground-dev    Dev server against the in-repo compiler (TWINKLE_LOCAL)\n'

# Build the compiler with the native target/twk that is here, lint and test the candidate, and
# promote it to target/twk when all pass. If anything fails, target/twk stays, and `make build`
# builds it again from the seed.
iterate: boot/lib/module/core_lib.tw
	tools/iterate_twk.sh

test:
	python3 tools/test.py $(TEST)

bench:
	python3 tools/bench.py $(BENCH)

# Build the Rust stage0 compiler used to bootstrap the self-hosted compiler.
# File target so downstream rules rebuild only when Rust sources change.
stage0: target/release/twk

target/release/twk: $(RUST_SRCS)
	cargo build --release

# target/twk and target/boot.wasm from the current boot sources, starting with the seed: the released compiler that
# tools/seed.pin names. It ends with a compiler that reproduces itself, so with which one it started makes no difference to the result.
bootstrap: $(STAGE2_WASM)

$(STAGE2_WASM): $(BOOT_SRCS) $(CORE_LIB_SRCS) boot/lib/module/core_lib.tw tools/seed.pin tools/seed.py tools/self_host.sh tools/js_runtime/runtime.mjs tools/js_runtime/node_main.mjs tools/js_runtime/node_host.mjs tools/js_runtime/write_all.mjs
	TWK_CLI="$(TWK_CLI)" tools/seed.py build $@

# The same compiler from the current sources through stage0, without a seed.
FROM_STAGE0 := target/from-stage0
boot-from-stage0: target/release/twk boot/lib/module/core_lib.tw
	@mkdir -p $(FROM_STAGE0)
	@printf '\n==> Build the first compiler with stage0\n'
	./target/release/twk build boot/main.tw -o $(FROM_STAGE0)/first.wasm
	TWK_CLI="$(TWK_CLI)" tools/self_host.sh $(FROM_STAGE0)/boot.wasm env BOOT_WASM=$(FROM_STAGE0)/first.wasm $(TWK_CLI)

# Whether stage0 can still build the compiler, and both ways lead to the same bytes. For CI and before
# merging.
check-stage0: $(STAGE2_WASM)
	$(MAKE) boot-from-stage0
	@cmp $(STAGE2_WASM) $(FROM_STAGE0)/boot.wasm \
		|| { printf 'error: the compiler built from the seed is not the one built through stage0\n' >&2; exit 1; }
	@printf 'The seed and stage0 lead to the same compiler.\n'

# Builds start from this release from now on: make pin-seed VERSION=... The source of the compiler may use a feature or a
# library module only once the release knows it.
pin-seed:
	@test -n "$(VERSION)" || { echo 'error: which version on npm? make pin-seed VERSION=...' >&2; exit 1; }
	tools/seed.py pin $(VERSION)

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
build: bootstrap target/twk target/renderer.wasm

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

# Format the boot project's reachable modules (project mode over the configured
# entries in twinkle.toml). Note: this excludes the bundled stdlib/prelude
# sources and unreachable trees (bench/, repros/); format those explicitly.
fmt: target/twk
	@target/twk fmt

clean:
	cargo clean
	rm -rf target/boot.wasm target/from-stage0 target/twk target/twk.next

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
