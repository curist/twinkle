# For build.sh: what a program with functions of C needs besides its own files. `twk build --c-files` lists
# it in outside.txt, from the section `[c]` of twinkle.toml.
#
# Headers and C files of the project are not among the files of the program, and can change without them. So
# the text that is compiled, and that counts for the store, is what the preprocessor makes of them.

# What the linker gets, and where the project is.
libraries=()
project=""

# outside FOLDER FILES CLANG...: the folder has the C of the program, and FILES gets what is compiled.
outside() {
  local list="$1/outside.txt" files="$2" kind value name calls
  shift 2
  if [ ! -s "$list" ]; then return; fi
  while read -r kind value; do
    case "$kind" in
      project) project="$value" ;;
      library) libraries+=("-l$value") ;;
      file)
        name="project_$(printf %s "$value" | tr -c 'A-Za-z0-9\n' _)_$(printf %s "$value" | cksum | cut -d ' ' -f 1).c"
        "$@" -iquote "$project" -E "$project/$value" -o "$files/$name"
        ;;
    esac
  done < "$list"
  for calls in "$files"/calls_*.c; do
    if [ ! -e "$calls" ]; then break; fi # declared, but nobody calls it
    "$@" -iquote "$project" -fno-caret-diagnostics -E "$calls" -o "$files/whole" 2> "$files/errors" ||
      { declaration_errors < "$files/errors" >&2; return 1; }
    mv "$files/whole" "$calls"
  done
  rm -f "$files/errors"
}

# check_declarations MISSING FOLDER CLANG...: whether the declarations fit the headers, for the calls among the files that
# have to be compiled. Before that, because only here an error can say where the program is wrong.
check_declarations() {
  local missing="$1" folder="$2" name key
  shift 2
  while read -r name key; do
    case "$name" in plain/calls_*) ;; *) continue ;; esac
    "$@" -O0 -fno-caret-diagnostics -ferror-limit=0 -c "$name" -o "$folder/declarations.o" 2> "$folder/errors" ||
      { declaration_errors < "$folder/errors" >&2; return 1; }
  done < "$missing"
}

# Errors of clang about a declaration, with the line of the Twinkle file. What clang says besides is about
# generated code, except where it points into a header.
declaration_errors() {
  awk -v root="$project" '
    function line_of(file, n,    path, text, i) {
      path = root "/" file
      for (i = 1; i <= n; i++) if ((getline text < path) <= 0) { text = ""; break }
      close(path)
      return text
    }
    /^[^ ].*\.tw:[0-9]+:[0-9]+: (fatal )?error: / {
      match($0, /\.tw:[0-9]+:/)
      file = substr($0, 1, RSTART + 2)
      n = substr($0, RSTART + 4, RLENGTH - 5) + 0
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
