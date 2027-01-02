#!/usr/bin/env bash
# Puts the zig that the tests are made with into a new folder, and checks that it is the right one:
#
#   tools/checks/native/install_zig.sh FOLDER      then add FOLDER to PATH
#
# For another version, take the hashes from https://ziglang.org/download/index.json.
set -euo pipefail

version=0.17.1
folder="${1:?which folder?}"
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) name=x86_64-linux hash=3581863e3cbcfd0fce0efc682ce7e9e93da96668a977791d356a26d2a7e9b17a ;;
  Linux-aarch64) name=aarch64-linux hash=a1546d5646eb184437918d6635ca6b762a0e889eac09cef720ee7a1ed3fe7795 ;;
  Darwin-arm64) name=aarch64-macos hash=75f1bc7a1e9852f17ec9a0c1895f767c4ec56d46bc8a834920eece1d0359dd8d ;;
  *) echo "no zig for $(uname -s) on $(uname -m) here" >&2; exit 1 ;;
esac
if [ -e "$folder" ]; then
  echo "$folder is there already" >&2
  exit 1
fi

mkdir -p "$folder"
archive="$folder/zig.tar.xz"
curl --fail --silent --show-error --location --retry 5 --retry-all-errors --output "$archive" \
  "https://ziglang.org/download/$version/zig-$name-$version.tar.xz"
if command -v sha256sum >/dev/null; then found="$(sha256sum "$archive")"; else found="$(shasum -a 256 "$archive")"; fi
if [ "${found%% *}" != "$hash" ]; then
  echo "the hash of zig $version for $name is ${found%% *} and not $hash" >&2
  exit 1
fi
tar -xf "$archive" -C "$folder" --strip-components=1
rm "$archive"
[ "$("$folder/zig" version)" = "$version" ]
