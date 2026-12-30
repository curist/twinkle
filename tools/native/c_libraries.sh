# For build.sh: what a program with functions of C needs besides its own files. `twk build --c-files` lists
# it in outside.txt, from the section `[c]` of twinkle.toml.
#
# Headers and C files of the project are not among the files of the program, and can change without them. So
# the text that is compiled, and that counts for the store, is what the preprocessor makes of them.

# What the linker gets.
libraries=()

# outside FOLDER FILES CLANG...: the folder has the C of the program, and FILES gets what is compiled.
outside() {
  local list="$1/outside.txt" files="$2" root="" kind value name
  shift 2
  if [ ! -s "$list" ]; then return; fi
  while read -r kind value; do
    case "$kind" in
      project) root="$value" ;;
      library) libraries+=("-l$value") ;;
      file)
        name="project_$(printf %s "$value" | tr -c 'A-Za-z0-9\n' _)_$(printf %s "$value" | cksum | cut -d ' ' -f 1).c"
        "$@" -iquote "$root" -E "$root/$value" -o "$files/$name"
        ;;
    esac
  done < "$list"

  local calls errors="$files/errors"
  for calls in "$files"/calls_*.c; do
    # First only the check, which can say where the program is wrong.
    if ! "$@" -iquote "$root" -fsyntax-only -fno-caret-diagnostics -ferror-limit=0 "$calls" 2> "$errors"; then
      declaration_errors "$root" < "$errors" >&2
      return 1
    fi
    "$@" -iquote "$root" -E "$calls" -o "$calls.whole"
    mv "$calls.whole" "$calls"
  done
  rm -f "$errors"
}

# Errors of clang about a declaration, with the line of the Twinkle file. What clang says besides is about
# generated code, except where it points into a header.
declaration_errors() {
  awk -v root="$1" '
    function line_of(file, n,    path, text, i) {
      path = root "/" file
      for (i = 1; i <= n; i++) if ((getline text < path) <= 0) { text = ""; break }
      close(path)
      return text
    }
    /^[^ ].*\.tw:[0-9]+:[0-9]+: (fatal )?error: / {
      match($0, /\.tw:[0-9]+:/)
      file = substr($0, 1, RSTART + 2)
      n = substr($0, RSTART + 4, RLENGTH - 5)
      message = $0
      sub(/^.*\.tw:[0-9]+:[0-9]+: (fatal )?error: /, "", message)
      shown = !((file, n, message) in seen)
      seen[file, n, message] = 1
      if (!shown) next
      any = 1
      printf "error: the declaration does not fit the header: %s\n  --> %s:%s\n   | %s\n", message, file, n, line_of(file, n)
      next
    }
    /: (fatal )?error: / { any = shown = 1; print; next }
    /\.tw:[0-9]+:[0-9]+: / { next }
    /: note: / { if (shown) print "   = " $0; next }
    { rest = rest $0 "\n" }
    END { if (!any) printf "%s", rest }'
}
