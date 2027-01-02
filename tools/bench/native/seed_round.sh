#!/usr/bin/env bash
# Run from a fresh experiment worktree. The selected parent must have passed
# make iterate. Compile its own source through its direct arm64 backend.
set -euo pipefail

if [[ $# != 1 ]]; then
  echo "Usage: $0 PARENT_WORKTREE" >&2
  exit 2
fi
parent=$(cd "$1" && pwd -P)
root=$(git rev-parse --show-toplevel)
cd "$root"
if [[ ! -f .git || $(git branch --show-current) == main || "$parent" == "$root" ]]; then
  echo "Run in a new linked trial worktree, separate from the parent and main." >&2
  exit 1
fi
if [[ -e target/twk || -L target/twk ]]; then
  echo "This trial already has target/twk. Its compiler is unchanged." >&2
  exit 1
fi
if [[ ! -x "$parent/target/twk" ]] || ! git -C "$parent" diff --quiet HEAD --; then
  echo "Use a clean parent worktree with a tested target/twk." >&2
  exit 1
fi

make src/lib/module/core_lib.tw
mkdir -p target
out=$(mktemp -d "$root/target/round-parent.XXXXXXXX")
(
  cd "$parent"
  git rev-parse HEAD > "$out/revision"
  target/twk run src/tests/make_whole_program.tw -- src/main.tw "$out/compiler"
  target/twk build tools/checks/native/machine_code/start_image.tw --native -o "$out/start"
)
cat > "$out/twk" <<'RUN'
#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
exec "$here/start" "$here/compiler.image" "$0" "$@"
RUN
chmod +x "$out/twk"

# Check the new worktree with the actual parent image. The reference uses
# the identical path because source paths can affect the output.
"$out/twk" check src/main.tw
"$out/twk" build src/main.tw -o "$out/self.wasm"
"$parent/target/twk" build src/main.tw -o "$out/reference.wasm"
cmp "$out/self.wasm" "$out/reference.wasm"
shasum -a 256 "$out/compiler.image" "$out/start" "$parent/target/twk" > "$out/sha256"
printf '#!/usr/bin/env bash\nexec "$(dirname "$0")/%s/twk" "$@"\n' "$(basename "$out")" > "$out/entry"
chmod +x "$out/entry"
# Publish only after verification. A subsequent make iterate replaces the
# entry point and leaves the tested parent image available for replay.
ln "$out/entry" target/twk
echo "Seeded target/twk from $(cat "$out/revision"). Parent artifacts are in $out"
