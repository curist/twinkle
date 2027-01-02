.PHONY: help test bench ci iterate build bootstrap pin-seed fmt clean playground playground-dev npm-pack npm-publish

STAGE2_WASM ?= target/boot.wasm
# Runs the compiler in $$BOOT_WASM.
TWK_CLI     ?= node src/runtime/js/node_main.mjs

# Test part options; defaults live in tools/test.py.
export STAGE2_WASM NAME FUZZ_FLAGS LIBRARY_CHECK_FLAGS NATIVE_TEST_FLAGS CI_NATIVE

# Source file sets — used for dependency tracking.
BOOT_SRCS := $(shell find src -name '*.tw' -not -path 'src/tests/*' -not -path 'src/tmp/*' -not -path 'src/prelude/*' -not -path 'src/stdlib/*' -not -path 'src/collector/*')
CORE_LIB_SRCS := $(shell find src/prelude src/stdlib src/collector -name '*.tw') $(wildcard src/runtime/c/twinkle*.[ch]) tools/build/npm/package.json \
	src/native_trace_renderer.tw $(wildcard src/lib/debug/*.tw src/lib/source/*.tw)

help:
	@printf 'Twinkle development targets:\n'
	@printf '  make test              Run the default tests (TEST=list for parts, TEST=boot or TEST=without-boot for CI groups, TEST=all)\n'
	@printf '  make bench             Run the vector benchmarks (BENCH=list for parts, BENCH="guard awfy", BENCH name, BENCH=all)\n'
	@printf '  make ci                Push the branch and poll GitHub CI (CI_NATIVE=macos adds macOS, CI_NATIVE=full runs everything)\n'
	@printf '  make build             Rebuild target/twk, target/boot.wasm and target/renderer.wasm, starting with the seed\n'
	@printf '  make bootstrap         Rebuild target/twk and target/boot.wasm, without target/renderer.wasm\n'
	@printf '  make iterate           Build a candidate twk with target/twk, lint and test it, then promote it\n'
	@printf '  make pin-seed          Let builds start from VERSION=..., a release on npm\n'
	@printf '  make fmt               Format boot compiler .tw source files\n'
	@printf '  make playground        Build playground from latest published packages (no compiler build)\n'
	@printf '  make playground-dev    Dev server against the in-repo compiler (TWINKLE_LOCAL)\n'

# Build the compiler with the native target/twk that is here, lint and test the candidate, and
# promote it to target/twk when all pass. If anything fails, target/twk stays, and `make build`
# builds it again from the seed.
iterate: src/lib/module/core_lib.tw
	tools/build/iterate_twk.sh

test:
	python3 tools/test.py $(TEST)

bench:
	python3 tools/bench.py $(BENCH)

ci:
	python3 tools/ci.py

# target/twk and target/boot.wasm from the current boot sources, starting with the seed: the released compiler that
# tools/build/seed.pin names. It ends with a compiler that reproduces itself, so with which one it started makes no difference to the result.
bootstrap: $(STAGE2_WASM)

$(STAGE2_WASM): $(BOOT_SRCS) $(CORE_LIB_SRCS) src/lib/module/core_lib.tw tools/build/seed.pin tools/build/seed.py tools/build/self_host.sh src/runtime/js/runtime.mjs src/runtime/js/node_main.mjs src/runtime/js/node_host.mjs src/runtime/js/write_all.mjs
	TWK_CLI="$(TWK_CLI)" tools/build/seed.py build $@

# Builds start from this release from now on: make pin-seed VERSION=... The source of the compiler may use a feature or a
# library module only once the release knows it.
pin-seed:
	@test -n "$(VERSION)" || { echo 'error: which version on npm? make pin-seed VERSION=...' >&2; exit 1; }
	tools/build/seed.py pin $(VERSION)

# It has a hash of the compiler. The script always runs, since Make does not notice a file that is gone,
# and writes only what is new.
src/lib/module/core_lib.tw: FORCE
	@python3 tools/build/generate_core_lib.py

.PHONY: FORCE
FORCE:

# The compiler in target/boot.wasm builds itself as a native program, which needs a C compiler.
BUILD_TWK = BOOT_WASM=$(STAGE2_WASM) $(TWK_CLI) build src/main.tw --native -o target/twk
BUILD_RENDERER = target/twk build src/runtime_trace_renderer.tw --lib -o target/renderer.wasm

# Build the runtime trap-trace renderer library beside the boot compiler. It is
# a --lib artifact loaded on demand by the run_wasm boundary to render a child
# trap's source-mapped stack (see docs/plans/runtime-stack-traces.md).
target/renderer.wasm: target/twk src/runtime_trace_renderer.tw $(wildcard src/lib/debug/*.tw) $(wildcard src/lib/source/*.tw)
	@printf '\n==> Build runtime trap-trace renderer -> $@\n'
	$(BUILD_RENDERER)

# tools/build/self_host.sh writes it together with target/boot.wasm, and it is the newer one. So this only does something if it is gone or old. Make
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
# compiler build) — this is what the GitHub Pages deploy runs, so the deploy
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
playground-dev: $(STAGE2_WASM) src/runtime/js/bridge_bytes.mjs src/runtime/js/runtime.mjs src/runtime/js/web.mjs tree-sitter-twinkle/tree-sitter-twinkle.wasm playground/node_modules
	cp $(STAGE2_WASM) src/runtime/js/boot.wasm
	cd playground && TWINKLE_LOCAL=1 npx vite

# Format the boot project's reachable modules (project mode over the configured
# entries in twinkle.toml). Note: this excludes the bundled stdlib/prelude
# sources and unreachable trees; format those explicitly.
fmt: target/twk
	@target/twk fmt

clean:
	rm -rf target/boot.wasm target/twk target/twk.next

# ---------------------------------------------------------------------------
# npm package (@twinkle-lang/twinkle)
# ---------------------------------------------------------------------------

# Stage a self-contained npm package into target/npm/ and build the tarball.
# Depends on a fresh self-hosted payload.
npm-pack: $(STAGE2_WASM) tools/build/build_npm_pkg.sh tools/build/npm/package.json tools/build/npm/README.md $(wildcard src/runtime/js/*.mjs)
	tools/build/build_npm_pkg.sh
	cd target/npm && npm pack

# Publish the staged package to npm (requires `npm login` and the
# @twinkle-lang organization to exist).
npm-publish: $(STAGE2_WASM) tools/build/build_npm_pkg.sh tools/build/npm/package.json tools/build/npm/README.md $(wildcard src/runtime/js/*.mjs)
	tools/build/build_npm_pkg.sh
	cd target/npm && npm publish
