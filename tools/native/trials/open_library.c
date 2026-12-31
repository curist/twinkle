// Trial: which C libraries may a program open while it runs? The results are in docs/design/running-from-memory.md.
//
//   clang open_library.c -o open_library
//   open_library libsqlite3.dylib /opt/homebrew/lib/libzstd.dylib ...
//
// Then the same with copies that are signed as a release would be: `codesign -f -s - -o runtime --entitlements FILE`, with and without
// com.apple.security.cs.disable-library-validation. For Linux: `zig cc -target aarch64-linux-musl`, which makes a program without a loader.
#include <dlfcn.h>
#include <stdio.h>

int main(int count, char **names) {
  for (int i = 1; i < count; i++) printf("%s: %s\n", names[i], dlopen(names[i], RTLD_NOW | RTLD_LOCAL) ? "opened" : dlerror());
}
