// The host functions, in C. They do what src/runtime/js/runtime.mjs does for Wasm, and
// src/compiler/codegen/c/host.tw lists them for the compiler. The program includes this file
// after its types, because strings, arrays and results of files are types of the program.
//
// Any `tw_new_...` can start a collection. What code that makes objects has to do is in twinkle.h,
// under Allocation.
#pragma once

#include <dirent.h>
#include <fcntl.h>
#include <math.h>
#include <sys/stat.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

#include "twinkle_files.h"
#include "twinkle_process.h"
#include "twinkle_start_image.h"
#include "twinkle_on_thread.h"
#include "twinkle_tests.h"

TW_KEEP_CALLS_APART

typedef struct rt_types__String tw_string;
typedef struct rt_types__ArrayByte tw_byte_array;

// ── Strings and arrays ────────────────────────────────────────────────────────────────────

static const char *tw_string_bytes(tw_ref s) {
  return (const char *)((tw_byte_array *)((tw_string *)s)->f_bytes)->at;
}
static size_t tw_string_length(tw_ref s) { return s ? (size_t)((tw_string *)s)->f_len : 0; }

static tw_ref tw_new_bytes(const void *bytes, size_t length) {
  if (length > INT32_MAX) tw_trap("too many bytes for an array");
  tw_ref r = TW_NEW_ARRAY(rt_types__ArrayByte, (int32_t)length);
  if (length) memcpy(((tw_byte_array *)r)->at, bytes, length);
  return r;
}
static tw_ref tw_new_string(const char *text, size_t length) {
  tw_ref bytes = tw_new_bytes(text, length);
  tw_ref r = TW_NEW(rt_types__String);
  ((tw_string *)r)->f_bytes = bytes;
  ((tw_string *)r)->f_len = (int32_t)length;
  return r;
}
static tw_ref tw_new_text(const char *text) { return tw_new_string(text, strlen(text)); }

// Memory for the time of a call. It must not hold references: nobody looks for them there.
static void *tw_resized(void *old, size_t size) {
  void *p = realloc(old, size ? size : 1);
  if (!p) tw_die("the system has no more memory");
  return p;
}
static void *tw_buffer(void *old, size_t size) {
  tw_need_room();
  return tw_resized(old, size);
}
// A copy that ends with a zero. Freed by the caller.
static char *tw_c_string(tw_ref s) {
  size_t length = tw_string_length(s);
  char *out = tw_buffer(0, length + 1);
  if (length) memcpy(out, tw_string_bytes(s), length);
  out[length] = 0;
  return out;
}

// All null, because the elements are often made after the array.
static tw_ref tw_new_array(int32_t length) { return TW_ARRAY_ZERO(rt_types__Array, length); }
static void tw_put(tw_ref array, int32_t i, tw_ref v) {
  ((struct rt_types__Array *)array)->at[i] = v;
}

// What the program expects for a `Result`: 0 for `.Ok`, 1 for `.Err`.
static tw_ref tw_new_result(int32_t variant, tw_ref value) {
  tw_ref payload = tw_new_array(1);
  tw_put(payload, 0, value);
  tw_ref r = TW_NEW(rt_types__Variant);
  ((struct rt_types__Variant *)r)->f_type_id = 1;
  ((struct rt_types__Variant *)r)->f_variant_id = variant;
  ((struct rt_types__Variant *)r)->f_payload = payload;
  return r;
}

// ── Printing ──────────────────────────────────────────────────────────────────────────────

static void tw_write_string(FILE *stream, tw_ref s, bool line) {
  size_t length = tw_string_length(s);
  tw_write(stream, length ? tw_string_bytes(s) : "", length, line);
}
static void host_twinkle_runtime_print(tw_ref s) { tw_write_string(stdout, s, false); }
static void host_twinkle_runtime_println(tw_ref s) { tw_write_string(stdout, s, true); }
static void host_twinkle_runtime_eprint(tw_ref s) { tw_write_string(stderr, s, false); }
static void host_twinkle_runtime_eprintln(tw_ref s) { tw_write_string(stderr, s, true); }
_Noreturn static void host_twinkle_runtime_error(tw_ref s) {
  tw_fail(s ? tw_string_bytes(s) : "", tw_string_length(s));
}
static void tw_write_bytes(FILE *stream, tw_ref bytes) {
  if (bytes) tw_write(stream, (const char *)((tw_byte_array *)bytes)->at, (size_t)TW_LENGTH(bytes), false);
}
static void host_twinkle_runtime_stdout_write_bytes(tw_ref bytes) { tw_write_bytes(stdout, bytes); }
static void host_twinkle_runtime_stderr_write_bytes(tw_ref bytes) { tw_write_bytes(stderr, bytes); }

// ── Numbers as text ───────────────────────────────────────────────────────────────────────

// Finds the shortest decimal digits that read back as `x`, which is finite and positive.
// `digits` gets no zeros at the end, and x = 0.DIGITS * 10^exponent.
static int tw_shortest(double x, char digits[18], int *exponent) {
  char text[32];
  // 15 digits tell all numbers of that many digits apart, except subnormal ones. So if 15 are
  // enough, fewer are the same digits without the zeros at the end.
  int precision = x >= 0x1p-1022 ? 15 : 1;
  int64_t bits = tw_bits(x);
  bool power_of_two = (bits & 0xFFFFFFFFFFFFF) == 0;
  for (;; precision++) {
    snprintf(text, sizeof text, "%.*e", precision - 1, x);
    if (precision >= 17 || strtod(text, 0) == x) break;
    // Below a power of two the numbers are closer together. The nearest decimal can then lie
    // on that side and read back as another number, while the next one above is right.
    if (power_of_two) {
      char *end = strchr(text, 'e');
      char *p = end - 1;
      while (p >= text && (*p == '9' || *p == '.')) {
        if (*p == '9') *p = '0';
        p--;
      }
      if (p >= text) {
        ++*p;
        if (strtod(text, 0) == x) break;
      }
    }
  }
  int count = 0;
  for (char *p = text; *p != 'e'; p++) if (*p != '.') digits[count++] = *p;
  while (count > 1 && digits[count - 1] == '0') count--;
  *exponent = atoi(strchr(text, 'e') + 1) + 1;
  return count;
}

// The text of a number in JavaScript.
static int tw_format(double x, char out[40]) {
  tw_need_room();
  if (x != x) return snprintf(out, 40, "NaN");
  if (x == 0) return snprintf(out, 40, "0");
  char *p = out;
  if (x < 0) {
    *p++ = '-';
    x = -x;
  }
  if (x > 0x1.fffffffffffffp1023) return (int)(p - out) + snprintf(p, 30, "Infinity");
  if (x < 0x1p53 && x == (double)(int64_t)x) {
    return (int)(p - out) + snprintf(p, 30, "%lld", (long long)x);
  }
  char digits[18];
  int n, k = tw_shortest(x, digits, &n);
  if (k <= n && n <= 21) {
    memcpy(p, digits, k);
    p += k;
    for (int i = k; i < n; i++) *p++ = '0';
  } else if (0 < n && n <= 21) {
    memcpy(p, digits, n);
    p += n;
    *p++ = '.';
    memcpy(p, digits + n, k - n);
    p += k - n;
  } else if (-6 < n && n <= 0) {
    *p++ = '0';
    *p++ = '.';
    for (int i = n; i < 0; i++) *p++ = '0';
    memcpy(p, digits, k);
    p += k;
  } else {
    *p++ = digits[0];
    if (k > 1) {
      *p++ = '.';
      memcpy(p, digits + 1, k - 1);
      p += k - 1;
    }
    p += snprintf(p, 8, "e%c%d", n > 0 ? '+' : '-', n > 0 ? n - 1 : 1 - n);
  }
  return (int)(p - out);
}
static tw_ref host_twinkle_runtime_f64_to_string(double x) {
  char text[40];
  int length = tw_format(x, text);
  return tw_new_string(text, (size_t)length);
}

// The length of the white space at `p`, as JavaScript sees it.
static int tw_space(const unsigned char *p, const unsigned char *end) {
  if (p == end) return 0;
  if (*p == ' ' || (*p >= 9 && *p <= 13)) return 1;
  if (end - p >= 2 && p[0] == 0xC2 && p[1] == 0xA0) return 2;
  if (end - p < 3) return 0;
  uint32_t c = (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2];
  bool space = c == 0xE19A80 || (c >= 0xE28080 && c <= 0xE2808A) || c == 0xE280A8
      || c == 0xE280A9 || c == 0xE280AF || c == 0xE2819F || c == 0xE38080 || c == 0xEFBBBF;
  return space ? 3 : 0;
}
static int tw_digits(const char *p) {
  int n = 0;
  while (p[n] >= '0' && p[n] <= '9') n++;
  return n;
}
static bool tw_is_number(const char *p) {
  if (*p == '+' || *p == '-') p++;
  if (!strcmp(p, "Infinity")) return true;
  int whole = tw_digits(p), fraction = 0;
  p += whole;
  if (*p == '.') {
    fraction = tw_digits(p + 1);
    p += 1 + fraction;
  }
  if (!whole && !fraction) return false;
  if (*p == 'e' || *p == 'E') {
    p++;
    if (*p == '+' || *p == '-') p++;
    int n = tw_digits(p);
    if (!n) return false;
    p += n;
  }
  return *p == 0;
}
static TW_RESULTS tw_results_di host_twinkle_runtime_parse_float(tw_ref s) {
  char *copy = tw_c_string(s);
  size_t length = tw_string_length(s);
  tw_results_di out = {0, 0};
  const unsigned char *p = (unsigned char *)copy, *end = p + length;
  for (int n; (n = tw_space(p, end));) p += n;
  for (bool more = true; more;) {
    more = false;
    for (int n = 1; n <= 3; n++) {
      if (end - p >= n && tw_space(end - n, end) == n) {
        end -= n;
        more = true;
        break;
      }
    }
  }
  copy[(const char *)end - copy] = 0;
  // A zero in the text ends it for C.
  if (strlen((const char *)p) == (size_t)(end - p) && tw_is_number((const char *)p)) {
    out = (tw_results_di){strtod((const char *)p, 0), 1};
  }
  free(copy);
  return out;
}

// ── Process and time ──────────────────────────────────────────────────────────────────────

static tw_ref host_twinkle_runtime_args(void) {
  tw_ref r = tw_new_array(tw_argc);
  for (int i = 0; i < tw_argc; i++) tw_put(r, i, tw_new_text(tw_argv[i]));
  return r;
}
static tw_ref host_twinkle_runtime_env(tw_ref name) {
  char *key = tw_c_string(name);
  char *value = strlen(key) == tw_string_length(name) ? getenv(key) : 0;
  free(key);
  if (!value) return tw_new_array(0);
  tw_ref r = tw_new_array(1);
  tw_put(r, 0, tw_new_text(value));
  return r;
}
static void host_twinkle_runtime_try_failed(tw_ref text) {
  tw_try_failed(text ? tw_string_bytes(text) : "", tw_string_length(text));
}
static void host_twinkle_runtime_end_after_try(void) { tw_end_after_try(); }
_Noreturn static void host_twinkle_runtime_exit(int64_t code) {
  tw_end_after_try();
  tw_check_exit_of_test(code);
  tw_exit((int)(code & 255));
}
static int32_t host_twinkle_runtime_runs_wasm(void) { return false; }
static int64_t host_twinkle_runtime_run_wasm(tw_ref bytes, tw_ref arguments, tw_ref root) {
  tw_trap("a native program does not run Wasm");
}
static int64_t host_twinkle_runtime_test_program(tw_ref bytes, tw_ref arguments, tw_ref root) {
  return host_twinkle_runtime_run_wasm(bytes, arguments, root);
}
static tw_ref host_twinkle_runtime_run_test(int64_t program, int64_t test) {
  tw_trap("a native program does not run Wasm");
}
static int32_t host_twinkle_runtime_tests_ran(int64_t passed, int64_t failed, int64_t left_out, tw_ref times) {
  return tw_test_tells(passed, failed, left_out, times ? tw_string_bytes(times) : "", tw_string_length(times));
}
static int64_t host_twinkle_runtime_chosen_test(void) { return tw_chosen_test(); }
// Tests have none.
static int32_t host_twinkle_runtime_is_terminal(int64_t fd) { return !tw_is_test() && isatty((int)fd); }

static double host_twinkle_runtime_now(void) {
  return (double)(tw_nanoseconds() - tw_start_time) / 1e6;
}
// The clock on the wall, which somebody can set.
static int64_t host_twinkle_runtime_unix_ms(void) {
  struct timespec now;
  clock_gettime(CLOCK_REALTIME, &now);
  return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}
static void host_twinkle_runtime_sleep(int64_t ms) { tw_sleep(ms); }
static int64_t host_twinkle_runtime_random_i64(void) {
  int64_t n;
  tw_random_bytes(&n, sizeof n);
  return n;
}
// Says which host functions the program was compiled for. Never called.
static void host_twinkle_runtime_abi_2(void) {}

// ── Files ─────────────────────────────────────────────────────────────────────────────────

// Freed by the caller.
static char *tw_current_folder(void) {
  char *path = getcwd(0, 0);
  if (!path) tw_trap("the current folder does not exist");
  return path;
}

// Paths are made absolute first and lose `.`, `..` and slashes that say nothing, as in the runtime for
// Wasm. So "" is the current folder, and `a/..` is there even if `a` is not. Freed by the caller. No
// path has a zero in it, so for a string with one there is null.
static char *tw_path(tw_ref s) {
  char *given = tw_c_string(s);
  size_t length = tw_string_length(s);
  if (strlen(given) != length) {
    free(given);
    return 0;
  }
  char *folder = *given == '/' ? 0 : tw_current_folder();
  size_t have = folder ? strlen(folder) : 0;
  char *out = tw_buffer(0, have + length + 2);
  if (folder) memcpy(out, folder, have);
  free(folder);
  if (have == 1) have = 0; // the current folder is `/`
  for (char *part = given; *part;) {
    size_t n = strcspn(part, "/");
    if (n == 2 && !memcmp(part, "..", 2)) {
      while (have && out[--have] != '/') {}
    } else if (n && !(n == 1 && *part == '.')) {
      out[have++] = '/';
      memcpy(out + have, part, n);
      have += n;
    }
    part += n;
    if (*part) part++;
  }
  if (!have) out[have++] = '/';
  out[have] = 0;
  free(given);
  return out;
}

static tw_ref host_twinkle_runtime_cwd(void) {
  char *path = tw_current_folder();
  tw_ref r = tw_new_text(path);
  free(path);
  return r;
}

// The error for a string that is no path.
#define TW_NO_PATH -1

// The messages of systems differ, so these are the ones that programs see on Wasm.
struct tw_known_error {
  int error;
  const char *name, *text;
};
static const struct tw_known_error *tw_known(int error) {
  static const struct tw_known_error known[] = {
      {EACCES, "EACCES", "permission denied"},
      {EBUSY, "EBUSY", "resource busy or locked"},
      {EEXIST, "EEXIST", "file already exists"},
      {EFBIG, "EFBIG", "file too large"},
      {EINVAL, "EINVAL", "invalid argument"},
      {EIO, "EIO", "i/o error"},
      {EISDIR, "EISDIR", "illegal operation on a directory"},
      {ELOOP, "ELOOP", "too many symbolic links encountered"},
      {EMFILE, "EMFILE", "too many open files"},
      {ENAMETOOLONG, "ENAMETOOLONG", "name too long"},
      {ENFILE, "ENFILE", "file table overflow"},
      {ENOENT, "ENOENT", "no such file or directory"},
      {ENOSPC, "ENOSPC", "no space left on device"},
      {ENOTDIR, "ENOTDIR", "not a directory"},
      {ENOTEMPTY, "ENOTEMPTY", "directory not empty"},
      {ENXIO, "ENXIO", "no such device or address"},
      {EPERM, "EPERM", "operation not permitted"},
      {EROFS, "EROFS", "read-only file system"},
      {ETXTBSY, "ETXTBSY", "text file is busy"},
      {EXDEV, "EXDEV", "cross-device link not permitted"},
  };
  for (size_t i = 0; i < sizeof known / sizeof *known; i++) {
    if (known[i].error == error) return &known[i];
  }
  return 0;
}
// The word for an error that the library has a case for, or 0.
static const char *tw_word_for(int error) {
  if (error == ENOENT) return "not-found";
  if (error == EACCES || error == EPERM) return "permission-denied";
  return 0;
}
// What @std.fs gets for a failure: a word, or the reason. The library knows the path.
static tw_ref tw_failure(int error) {
  const char *word = tw_word_for(error);
  if (word) return tw_new_text(word);
  if (error == TW_NO_PATH) return tw_new_text("not a path");
  const struct tw_known_error *known = tw_known(error);
  if (known) return tw_new_text(known->text);
  char text[48];
  snprintf(text, sizeof text, "unknown system error %d", error);
  return tw_new_text(text);
}
// The same for a program that did not start, with its name.
static tw_ref tw_spawn_failure(int error, const char *program) {
  const char *word = tw_word_for(error);
  if (word) return tw_new_text(word);
  const struct tw_known_error *known = tw_known(error);
  char unknown[48];
  snprintf(unknown, sizeof unknown, "unknown system error %d", error);
  static const char form[] = "%s%s%s, spawn '%s'";
  const char *name = known ? known->name : "", *colon = known ? ": " : "", *text = known ? known->text : unknown;
  size_t size = (size_t)snprintf(0, 0, form, name, colon, text, program) + 1;
  char *message = tw_buffer(0, size);
  snprintf(message, size, form, name, colon, text, program);
  tw_ref r = tw_new_text(message);
  free(message);
  return r;
}

// The next functions, up to the first one of the program, run outside.

// The whole file, or the error. Freed by the caller.
struct tw_on_bytes {
  const char *path;
  char *bytes;
  size_t length;
  int error;
};
static int tw_read_file(struct tw_on_bytes *f) {
  tw_check_outside();
  int fd = open(f->path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return tw_errno();
  struct stat info;
  size_t room = fstat(fd, &info) == 0 && info.st_size > 0 ? (size_t)info.st_size + 1 : 4096;
  char *out = tw_resized(0, room);
  size_t have = 0;
  for (;;) {
    if (have == room) out = tw_resized(out, room *= 2);
    ssize_t n = read(fd, out + have, room - have);
    if (n < 0) {
      int error = tw_errno();
      if (error == EINTR) continue;
      // Such as /dev/stdin, which on macOS is the one that others have open as well.
      if (error == EAGAIN) {
        tw_wait_for_file(fd, false);
        continue;
      }
      close(fd);
      free(out);
      return error;
    }
    if (n == 0) break;
    have += (size_t)n;
  }
  close(fd);
  f->bytes = out;
  f->length = have;
  return 0;
}
static void tw_read_outside(void *c) {
  struct tw_on_bytes *f = c;
  f->error = tw_read_file(f);
}
// The error, or 0.
static int tw_write_file(const char *path, const char *bytes, size_t length) {
  tw_check_outside();
  int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0666);
  if (fd < 0) return tw_errno();
  int error = tw_write_all(fd, bytes, length);
  return close(fd) && !error ? tw_errno() : error;
}
static void tw_write_outside(void *c) {
  struct tw_on_bytes *f = c;
  f->error = tw_write_file(f->path, f->bytes, f->length);
}
static int tw_make_folders(char *name) {
  int error = 0;
  for (char *p = name + 1; !error; p++) {
    if (*p && *p != '/') continue;
    char end = *p;
    *p = 0;
    if (mkdir(name, 0777)) {
      error = tw_errno();
      struct stat info;
      // Systems name different reasons for a folder that is there and that nobody can make.
      bool exists = !stat(name, &info), folder = exists && S_ISDIR(info.st_mode);
      if (folder) error = 0;
      if (exists && !folder && end) error = ENOTDIR;
    }
    *p = end;
    if (!end) break;
  }
  return error;
}
static int tw_remove_file(const char *name) {
  struct stat info;
  if (lstat(name, &info)) return tw_errno();
  return (S_ISDIR(info.st_mode) ? rmdir(name) : unlink(name)) ? tw_errno() : 0;
}
// The calls that need no more than one or two paths. All give an error, or 0.
struct tw_on_paths {
  char *path, *to;
  int error;
};
static void tw_make_folders_outside(void *c) {
  struct tw_on_paths *p = c;
  p->error = tw_make_folders(p->path);
}
static void tw_remove_outside(void *c) {
  struct tw_on_paths *p = c;
  p->error = tw_remove_file(p->path);
}
static void tw_touch_outside(void *c) {
  struct tw_on_paths *p = c;
  p->error = utimensat(AT_FDCWD, p->path, 0, 0) ? tw_errno() : 0;
}
static void tw_rename_outside(void *c) {
  struct tw_on_paths *p = c;
  p->error = rename(p->path, p->to) ? tw_errno() : 0;
}
static void tw_look_outside(void *c) {
  struct tw_on_paths *p = c;
  p->error = access(p->path, F_OK) ? tw_errno() : 0;
}
static int tw_with_paths(void (*f)(void *), char *path, char *to) {
  struct tw_on_paths p = {.path = path, .to = to};
  tw_call(f, &p);
  return p.error;
}

struct tw_on_info {
  const char *path;
  struct stat info;
  int error;
};
static void tw_info_outside(void *c) {
  struct tw_on_info *i = c;
  i->error = stat(i->path, &i->info) ? tw_errno() : 0;
}

static int tw_compare_entries(const void *a, const void *b) {
  // Behind the kind, which is one byte.
  return strcmp(*(char *const *)a + 1, *(char *const *)b + 1);
}
// Each entry as its kind and its name, in the order of the names. Systems and even folders on the same one have other orders of their own.
struct tw_on_folder {
  const char *path;
  char **entries;
  size_t count;
  int error;
};
static int tw_list_folder(struct tw_on_folder *f) {
  DIR *folder = opendir(f->path);
  if (!folder) return tw_errno();
  size_t count = 0, room = 16;
  char **entries = tw_resized(0, room * sizeof *entries);
  for (struct dirent *e; (e = readdir(folder));) {
    if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
    if (count == room) entries = tw_resized(entries, (room *= 2) * sizeof *entries);
    struct stat info;
    bool known = !fstatat(dirfd(folder), e->d_name, &info, 0);
    char kind = !known ? 'o' : S_ISREG(info.st_mode) ? 'f' : S_ISDIR(info.st_mode) ? 'd' : 'o';
    size_t length = strlen(e->d_name);
    char *entry = entries[count++] = tw_resized(0, length + 2);
    entry[0] = kind;
    memcpy(entry + 1, e->d_name, length + 1);
  }
  closedir(folder);
  qsort(entries, count, sizeof *entries, tw_compare_entries);
  f->entries = entries;
  f->count = count;
  return 0;
}
static void tw_list_outside(void *c) {
  struct tw_on_folder *f = c;
  f->error = tw_list_folder(f);
}
// All that was written to a file, which it closes. Freed by the caller.
struct tw_on_rest {
  int fd;
  char *bytes;
  size_t length;
};
static void tw_take_all_outside(void *c) {
  struct tw_on_rest *r = c;
  int fd = r->fd;
  tw_check_outside();
  off_t end = lseek(fd, 0, SEEK_END);
  size_t size = end > 0 ? (size_t)end : 0, have = 0;
  char *bytes = tw_resized(0, size);
  while (have < size) {
    ssize_t n = pread(fd, bytes + have, size - have, (off_t)have);
    if (n < 0 && tw_errno() == EINTR) continue;
    if (n <= 0) break;
    have += (size_t)n;
  }
  close(fd);
  r->bytes = bytes;
  r->length = have;
}

// A program with tests reads usual files before it splits (host.tw names these functions as harmless). Anything else can say something different to each
// who asks. So can the files below /proc, which claim to be usual and empty.
static void tw_before_reading(const char *path) {
  struct stat info;
  if (TW_UNLIKELY(tw_prepares_tests) && !stat(path, &info) && (!S_ISREG(info.st_mode) || !info.st_size)) tw_reaches_outside("a special file");
}

static int tw_read_whole(const char *path, char **bytes, size_t *length) {
  if (!path) return TW_NO_PATH;
  tw_before_reading(path);
  struct tw_on_bytes f = {.path = path};
  tw_call(tw_read_outside, &f);
  *bytes = f.bytes;
  *length = f.length;
  return f.error;
}
// "" if it went well.
static tw_ref tw_write_whole(tw_ref path, const char *bytes, size_t length) {
  char *name = tw_path(path);
  struct tw_on_bytes f = {.path = name, .bytes = (char *)bytes, .length = length, .error = TW_NO_PATH};
  if (name) tw_call_with(bytes, tw_write_outside, &f);
  int error = f.error;
  tw_ref r = error ? tw_failure(error) : tw_new_text("");
  free(name);
  return r;
}

static bool tw_is_utf8(const unsigned char *p, size_t length) {
  const unsigned char *end = p + length;
  while (p < end) {
    if (*p < 0x80) {
      p++;
      continue;
    }
    int more = *p >= 0xC2 && *p <= 0xDF ? 1 : *p >= 0xE0 && *p <= 0xEF ? 2 : *p >= 0xF0 && *p <= 0xF4 ? 3 : 0;
    if (!more || end - p <= more) return false;
    // The first byte after these must not lead to a form that is too long, to half of a pair,
    // or past the last code point.
    unsigned char low = *p == 0xE0 ? 0xA0 : *p == 0xF0 ? 0x90 : 0x80;
    unsigned char high = *p == 0xED ? 0x9F : *p == 0xF4 ? 0x8F : 0xBF;
    if (p[1] < low || p[1] > high) return false;
    for (int i = 2; i <= more; i++) if ((p[i] & 0xC0) != 0x80) return false;
    p += more + 1;
  }
  return true;
}

// The whole file, or a text that says why not.
static tw_ref tw_read(tw_ref path, char **bytes, size_t *length) {
  char *name = tw_path(path);
  int error = tw_read_whole(name, bytes, length);
  tw_ref failure = error ? tw_failure(error) : 0;
  free(name);
  return failure;
}
static tw_ref host_twinkle_runtime_read_file(tw_ref path) {
  char *bytes;
  size_t length;
  tw_ref failure = tw_read(path, &bytes, &length);
  if (failure) return tw_new_result(1, failure);
  tw_ref r = tw_new_result(0, tw_new_bytes(bytes, length));
  free(bytes);
  return r;
}
static tw_ref host_twinkle_runtime_read_file_string(tw_ref path) {
  char *bytes;
  size_t length;
  tw_ref failure = tw_read(path, &bytes, &length);
  if (failure) return tw_new_result(1, failure);
  tw_ref r = tw_is_utf8((unsigned char *)bytes, length)
      ? tw_new_result(0, tw_new_string(bytes, length))
      : tw_new_result(1, tw_new_text("invalid-utf8"));
  free(bytes);
  return r;
}
static tw_ref host_twinkle_runtime_write_file(tw_ref path, tw_ref text) {
  return tw_write_whole(path, text ? tw_string_bytes(text) : "", tw_string_length(text));
}
static tw_ref host_twinkle_runtime_write_bytes(tw_ref path, tw_ref bytes) {
  if (!bytes) return tw_write_whole(path, "", 0);
  return tw_write_whole(path, (const char *)((tw_byte_array *)bytes)->at, (size_t)TW_LENGTH(bytes));
}
static tw_ref host_twinkle_runtime_mkdirp(tw_ref path) {
  char *name = tw_path(path);
  int error = name ? tw_with_paths(tw_make_folders_outside, name, 0) : TW_NO_PATH;
  tw_ref r = error ? tw_failure(error) : tw_new_text("");
  free(name);
  return r;
}
// "" if `error` is 0. Frees `name`.
static tw_ref tw_done(int error, char *name) {
  tw_ref r = error ? tw_failure(error) : tw_new_text("");
  free(name);
  return r;
}
static tw_ref host_twinkle_runtime_remove(tw_ref path) {
  char *name = tw_path(path);
  int error = name ? tw_with_paths(tw_remove_outside, name, 0) : TW_NO_PATH;
  return tw_done(error, name);
}
static tw_ref host_twinkle_runtime_touch(tw_ref path) {
  char *name = tw_path(path);
  int error = name ? tw_with_paths(tw_touch_outside, name, 0) : TW_NO_PATH;
  return tw_done(error, name);
}
static tw_ref host_twinkle_runtime_rename(tw_ref from, tw_ref to) {
  char *old = tw_path(from), *new = tw_path(to);
  int error = old && new ? tw_with_paths(tw_rename_outside, old, new) : TW_NO_PATH;
  free(old);
  return tw_done(error, new);
}
// The status, the kind, the size, and the last change in seconds since 1970.
static tw_ref host_twinkle_runtime_file_info(tw_ref path) {
  char *name = tw_path(path);
  struct tw_on_info i = {.path = name, .error = TW_NO_PATH};
  if (name) tw_call(tw_info_outside, &i);
  int error = i.error;
  struct stat info = i.info;
  tw_ref status = tw_done(error, name);
  tw_ref r = tw_new_array(error ? 1 : 4);
  tw_put(r, 0, status);
  if (error) return r;
  char number[24];
  tw_put(r, 1, tw_new_text(S_ISREG(info.st_mode) ? "f" : S_ISDIR(info.st_mode) ? "d" : "o"));
  snprintf(number, sizeof number, "%lld", (long long)info.st_size);
  tw_put(r, 2, tw_new_text(number));
  snprintf(number, sizeof number, "%lld", (long long)info.st_mtime);
  tw_put(r, 3, tw_new_text(number));
  return r;
}
static int32_t host_twinkle_runtime_exists(tw_ref path) {
  char *name = tw_path(path);
  int32_t found = name && !tw_with_paths(tw_look_outside, name, 0);
  free(name);
  return found;
}
// The status, then each entry.
static tw_ref host_twinkle_runtime_read_dir(tw_ref path) {
  char *name = tw_path(path);
  struct tw_on_folder f = {.path = name, .error = TW_NO_PATH};
  if (name) tw_call(tw_list_outside, &f);
  char **entries = f.entries;
  size_t count = f.count;
  int error = f.error;
  if (error) {
    tw_ref r = tw_new_array(1);
    tw_put(r, 0, tw_failure(error));
    free(name);
    return r;
  }
  free(name);
  tw_ref r = tw_new_array((int32_t)count + 1);
  tw_put(r, 0, tw_new_text(""));
  for (size_t i = 0; i < count; i++) {
    tw_put(r, (int32_t)i + 1, tw_new_text(entries[i]));
    free(entries[i]);
  }
  free(entries);
  return r;
}

#include "twinkle_host_temporary.h"

// Files that go straight to and from the linear memory, in two calls for reading: the first
// gives the size or a negative number, the second one the content.
static char *tw_memory_range(int64_t at, uint64_t length) {
  if (at < 0 || (uint64_t)at > TW_SHARED(tw_memory_size) || length > TW_SHARED(tw_memory_size) - (uint64_t)at) {
    tw_trap("memory access out of bounds");
  }
  return tw_memory + at;
}
static int64_t host_twinkle_runtime_read_buffer_open(tw_ref path) {
  char *name = tw_path(path);
  int error = tw_read_whole(name, &TW_STATE->open_file, &TW_STATE->open_size);
  free(name);
  if (!error) return (int64_t)TW_STATE->open_size;
  return error == ENOENT ? -1 : error == EACCES || error == EPERM ? -2 : -3;
}
static void host_twinkle_runtime_read_buffer_take(int64_t at) {
  struct tw_state *state = TW_STATE;
  memcpy(tw_memory_range(at, state->open_size), state->open_file, state->open_size);
  free(state->open_file);
  state->open_file = 0;
}
static tw_ref host_twinkle_runtime_write_buffer_raw(tw_ref path, int64_t at, int64_t length) {
  return tw_write_whole(path, tw_memory_range(at, (uint64_t)length), (size_t)length);
}

// ── Input ─────────────────────────────────────────────────────────────────────────────────

// Other tasks run in the meantime. A negative time is no limit.
static tw_ref tw_input(int64_t most, int64_t ms) {
  if (most <= 0 || __atomic_load_n(&tw_input_ended, __ATOMIC_ACQUIRE)) {
    // As with a read that has to wait, the others get their turn.
    tw_yield();
    return tw_new_bytes("", 0);
  }
  size_t length = 0;
  char *bytes = tw_read_input(most < 1 << 24 ? most : 1 << 24, ms, &length);
  if (!bytes) return tw_new_bytes("", 0);
  if (!length) __atomic_store_n(&tw_input_ended, true, __ATOMIC_RELEASE);
  tw_ref r = tw_new_bytes(bytes, length);
  free(bytes);
  return r;
}
static tw_ref host_twinkle_runtime_stdin_read_chunk(int64_t most) { return tw_input(most, -1); }
static tw_ref host_twinkle_runtime_stdin_read_timeout(int64_t most, int64_t ms) {
  return tw_input(most, ms < 0 ? 0 : ms);
}
static int32_t host_twinkle_runtime_stdin_eof(void) { return __atomic_load_n(&tw_input_ended, __ATOMIC_ACQUIRE); }
#ifdef TW_RENDERER
static tw_ref host_twinkle_runtime_trace_part(int64_t part) {
  size_t size;
  const void *at = tw_trace_part(part, &size);
  return tw_new_bytes(at, size);
}
#endif

#include "twinkle_host_net.h"

// ── Other programs ────────────────────────────────────────────────────────────────────────

// How many of the bytes at `p` are one character, or how many are none, as a negative number: those that
// could be the start of one, or a single byte. So JavaScript divides them.
static int tw_character(const unsigned char *p, size_t length) {
  if (*p < 0x80) return 1;
  int more = *p >= 0xC2 && *p <= 0xDF ? 1 : *p >= 0xE0 && *p <= 0xEF ? 2 : *p >= 0xF0 && *p <= 0xF4 ? 3 : 0;
  unsigned char low = *p == 0xE0 ? 0xA0 : *p == 0xF0 ? 0x90 : 0x80;
  unsigned char high = *p == 0xED ? 0x9F : *p == 0xF4 ? 0x8F : 0xBF;
  if (!more) return -1;
  for (int i = 1; i <= more; i++) {
    if ((size_t)i == length || p[i] < low || p[i] > high) return -i;
    low = 0x80, high = 0xBF;
  }
  return more + 1;
}

// The same, as text. Bytes that are none become U+FFFD.
static tw_ref tw_text_of_bytes(const char *bytes, size_t have) {
  size_t size = 0;
  char *text = tw_buffer(0, 3 * have);
  for (size_t at = 0; at < have;) {
    int n = tw_character((const unsigned char *)bytes + at, have - at);
    memcpy(text + size, n > 0 ? bytes + at : "\xEF\xBF\xBD", n > 0 ? (size_t)n : 3);
    size += n > 0 ? (size_t)n : 3;
    at += (size_t)(n > 0 ? n : -n);
  }
  tw_ref r = tw_new_string(text, size);
  free(text);
  return r;
}
// All that is in the file, which is closed.
static tw_ref tw_text_of(int fd) {
  tw_need_room();
  struct tw_on_rest rest = {.fd = fd};
  tw_call(tw_take_all_outside, &rest);
  tw_ref r = tw_text_of_bytes(rest.bytes, rest.length);
  free(rest.bytes);
  return r;
}

// A list that ends with null.
static char **tw_c_strings(tw_ref strings) {
  int32_t count = (int32_t)TW_LENGTH(strings);
  char **out = tw_buffer(0, ((size_t)count + 1) * sizeof *out);
  for (int32_t i = 0; i < count; i++) out[i] = tw_c_string(((struct rt_types__Array *)strings)->at[i]);
  out[count] = 0;
  return out;
}
static void tw_free_strings(char **strings) {
  for (char **s = strings; *s; s++) free(*s);
  free(strings);
}

// The failure, or "", the exit code and what the program wrote. Its output goes to files without a name, so
// nobody has to read it in time.
// Waits for the end of a program that has started, if there is no error. The result of `run_process`.
static tw_ref tw_finished(int error, tw_ref status, pid_t process, int out, int err) {
  tw_ref r = tw_new_array(error ? 1 : 4);
  tw_put(r, 0, status);
  if (!error) {
    char code[12];
    snprintf(code, sizeof code, "%d", tw_wait_for_process(process));
    tw_put(r, 1, tw_new_text(code));
    tw_put(r, 2, tw_text_of(out));
    tw_put(r, 3, tw_text_of(err));
  }
  // Otherwise the texts have closed them.
  if (error && out >= 0) close(out);
  if (error && err >= 0) close(err);
  return r;
}
static tw_ref host_twinkle_runtime_run_process(tw_ref command, tw_ref in, tw_ref variables) {
  char **words = tw_c_strings(command), **env = tw_c_strings(variables), *folder = tw_path(in);
  int error;
  int out = tw_new_file_without_name(&error), err = error ? -1 : tw_new_file_without_name(&error);
  bool have_place = !error;
  pid_t process;
  if (have_place) error = tw_start_process(words, folder, env, out, err, &process);
  tw_ref status = !have_place ? tw_new_text("there is no place for a temporary file with the output")
      : error ? tw_spawn_failure(error, words[0]) : tw_new_text("");
  tw_free_strings(words);
  tw_free_strings(env);
  free(folder);
  return tw_finished(error, status, process, out, err);
}

static tw_ref host_twinkle_runtime_become_program(tw_ref path, tw_ref arguments) {
  char *name = tw_c_string(path), **words = tw_c_strings(arguments);
  int error = tw_become_program(name, words);
  tw_ref failure = tw_spawn_failure(error, name);
  tw_free_strings(words);
  free(name);
  return failure;
}

// This program starts once more, with an image that it runs in place of its own program, and has these as `proc.args()`. Only comes back if that does not
// work, with what has failed.
static struct tw_image_memory tw_memory_with(tw_ref image) {
  size_t size = image ? (size_t)TW_LENGTH(image) : 0;
  struct tw_image_memory memory = tw_new_image_memory(size);
  if (memory.at) memcpy(memory.at, ((tw_byte_array *)image)->at, size);
  return memory;
}
static tw_ref tw_problem_of_memory(const struct tw_image_memory *memory) {
  const struct tw_known_error *known = tw_known(memory->error);
  char text[200];
  if (known) snprintf(text, sizeof text, "%s: %s", memory->failed, known->text);
  else snprintf(text, sizeof text, "%s: system error %d", memory->failed, memory->error);
  return tw_new_text(text);
}
static tw_ref host_twinkle_runtime_start_image(tw_ref image, tw_ref arguments) {
  if (TW_LENGTH(arguments) < 1) return tw_new_text("a program needs a name");
  char **words = tw_c_strings(arguments);
  struct tw_image_memory memory = tw_memory_with(image);
  if (memory.at) tw_start_with_image(&memory, words);
  tw_free_strings(words);
  return tw_problem_of_memory(&memory);
}
// The same in another process, with an empty input. Gives what `run_process` gives.
static tw_ref host_twinkle_runtime_run_image(tw_ref image, tw_ref arguments) {
  if (TW_LENGTH(arguments) < 1) return tw_finished(EINVAL, tw_new_text("a program needs a name"), 0, -1, -1);
  int error;
  int out = tw_new_file_without_name(&error), err = error ? -1 : tw_new_file_without_name(&error);
  if (error) return tw_finished(error, tw_new_text("there is no place for a temporary file with the output"), 0, out, err);
  char **words = tw_c_strings(arguments);
  struct tw_image_memory memory = tw_memory_with(image);
  pid_t process = 0;
  error = memory.at ? tw_start_process_with_image(&memory, words, out, err, &process) : memory.error;
  tw_free_strings(words);
  return tw_finished(error, error ? tw_problem_of_memory(&memory) : tw_new_text(""), process, out, err);
}
static tw_ref host_twinkle_runtime_write_program(tw_ref path, tw_ref image, int32_t starts_images) {
  char *name = tw_path(path);
  if (!image) return tw_done(EINVAL, name);
  int error = name ? tw_write_program(name, ((tw_byte_array *)image)->at, (size_t)TW_LENGTH(image), starts_images) : TW_NO_PATH;
  return tw_done(error, name);
}
static int32_t host_twinkle_runtime_linux_images(void) {
#ifdef __linux__
  return TW_RUNS_IMAGES;
#else
  return 0;
#endif
}
static int32_t host_twinkle_runtime_x64_images(void) {
#if defined(__linux__) && defined(__x86_64__)
  return 1;
#else
  return 0;
#endif
}
static int32_t host_twinkle_runtime_runs_images(void) { return TW_RUNS_IMAGES; }

#include "twinkle_host_tests.h"

// ── Tasks and channels ────────────────────────────────────────────────────────────────────

static tw_ref host_task_task_create(tw_ref function) { return tw_task_create(function); }
static tw_ref host_task_suspend_await(tw_ref task) { return tw_task_await(task); }
static tw_ref host_task_suspend_try_await(tw_ref task) { return tw_task_try_await(task); }
static int32_t host_task_try_await_is_ok(tw_ref r) { return tw_is_value(r); }
static tw_ref host_task_try_await_ok_value(tw_ref r) { return r; }
static tw_ref host_task_try_await_err_message(tw_ref r) {
  const struct tw_failure *f = (const void *)r;
  return tw_new_string(((const struct tw_bytes *)f->message)->at, f->length);
}
static void host_task_suspend_yield(void) { tw_yield(); }
static tw_ref host_task_channel_new(void) { return tw_channel_new(0); }
static tw_ref host_task_channel_bounded(int32_t capacity) {
  if (capacity < 1) tw_trap("Channel.bounded: capacity must be >= 1");
  return tw_channel_new(capacity);
}
static int32_t host_task_channel_send(tw_ref channel, tw_ref v) { return tw_channel_send(channel, v); }
static tw_ref host_task_channel_recv(tw_ref channel) { return tw_channel_receive(channel); }
static int32_t host_task_channel_recv_is_value(tw_ref r) { return tw_is_value(r); }
static tw_ref host_task_channel_recv_value(tw_ref r) { return r; }
static void host_task_channel_close(tw_ref channel) { tw_channel_close(channel); }
static int32_t host_task_is_same_host_object(tw_ref a, tw_ref b) { return a == b; }

// ── Math ──────────────────────────────────────────────────────────────────────────────────

// These are the functions of the system. The last digit can differ from JavaScript's.
#define TW_MATH(name)                                                                          \
  static double host_Math_##name(double x) { return name(x); }
TW_MATH(acos)
TW_MATH(acosh)
TW_MATH(asin)
TW_MATH(asinh)
TW_MATH(atan)
TW_MATH(atanh)
TW_MATH(cbrt)
TW_MATH(cos)
TW_MATH(cosh)
TW_MATH(exp)
TW_MATH(expm1)
TW_MATH(log)
TW_MATH(log10)
TW_MATH(log1p)
TW_MATH(log2)
TW_MATH(sin)
TW_MATH(sinh)
TW_MATH(tan)
TW_MATH(tanh)
static double host_Math_abs(double x) { return fabs(x); }
static double host_Math_ceil(double x) { return ceil(x); }
static double host_Math_floor(double x) { return floor(x); }
static double host_Math_sqrt(double x) { return sqrt(x); }
static double host_Math_trunc(double x) { return trunc(x); }
static double host_Math_atan2(double y, double x) { return atan2(y, x); }
static double host_Math_hypot(double x, double y) { return hypot(x, y); }
static double host_Math_fround(double x) { return (double)(float)x; }
static double host_Math_sign(double x) { return x > 0 ? 1 : x < 0 ? -1 : x; }
// JavaScript has no answer where C says 1.
static double host_Math_pow(double base, double exponent) {
  if (exponent != exponent || (isinf(exponent) && fabs(base) == 1)) return NAN;
  return pow(base, exponent);
}
static uint32_t tw_low_bits(double x) {
  return isfinite(x) ? (uint32_t)(int64_t)fmod(trunc(x), 0x1p32) : 0;
}
static double host_Math_imul(double a, double b) {
  return (double)(int32_t)(tw_low_bits(a) * tw_low_bits(b));
}
static double host_Math_clz32(double x) {
  uint32_t bits = tw_low_bits(x);
  int zeros = 0;
  for (uint32_t bit = 0x80000000u; bit != 0 && (bits & bit) == 0; bit >>= 1) zeros++;
  return (double)zeros;
}
// Nearest integer, with a half toward +∞, and -0 for -0.5 and larger negative values that round to 0.
static double host_Math_round(double x) {
  if (x != x || isinf(x) || x == 0) return x;
  double below = floor(x);
  double rounded = x - below >= 0.5 ? below + 1 : below;
  if (rounded == 0 && x < 0) return -0.0;
  return rounded;
}
static double host_Math_min(double a, double b) { return tw_min(a, b); }
static double host_Math_max(double a, double b) { return tw_max(a, b); }
static double host_Math_random(void) {
  return (double)((uint64_t)host_twinkle_runtime_random_i64() >> 11) * 0x1p-53;
}

TW_KEEP_CALLS_APART_END
