// What new objects have in them, and that nobody hides one from the collector (twinkle.h, twinkle_host.h), for direct_check.py. That one puts
// this text behind the C of an empty program, which has the types that arrays and results are made of.
//
//     memory CASE     prints `ok`, or the first thing that is wrong
#include "twinkle_host.h"

#include <stdarg.h>

static _Noreturn __attribute__((format(printf, 1, 2))) void wrong(const char *form, ...) {
  va_list values;
  va_start(values, form);
  fputs("error: ", stderr);
  vfprintf(stderr, form, values);
  va_end(values);
  fputc('\n', stderr);
  _exit(1);
}

// ── New arrays ────────────────────────────────────────────────────────────────────────────

// All memory that new objects get has something in it, as after a collection. Memory that comes from the system is empty, so there a
// program does not notice that nobody has cleared it.
#define DIRTY 0xA5
static char *first, *limit;
static void use_dirty_memory(void) {
  struct tw_room *room = &TW_STATE->room;
  // Enough for the largest ones here.
  while (room->limit - room->next < 1000) tw_new_bytes("", 0);
  memset(room->next, DIRTY, (size_t)(room->limit - room->next));
  first = room->next, limit = room->limit;
}
// It came from there, its elements are all 0, and behind it nothing has changed.
static void look_at(const char *what, tw_ref r, const void *elements, int32_t n, size_t size) {
  if ((char *)r != first) wrong("%s with %d elements is not where the memory was prepared", what, n);
  if (TW_LENGTH(r) != n) wrong("%s with %d elements says that it has %d", what, n, TW_LENGTH(r));
  const char *at = elements, *end = at + (size_t)n * size;
  for (const char *p = at; p < end; p++) {
    if (*p) wrong("%s with %d elements is not empty at %d", what, n, (int)((size_t)(p - at) / size));
  }
  if (TW_STATE->room.next < end) wrong("the end of %s with %d elements belongs to the next object", what, n);
  for (const char *p = TW_STATE->room.next; p < end + 64 && p < limit; p++) {
    if (*p != (char)DIRTY) wrong("%s with %d elements changes what is behind it", what, n);
  }
}

#define LOOK_AT(what, make, T, n)                                                 \
  do {                                                                            \
    use_dirty_memory();                                                           \
    tw_ref r_ = (make);                                                           \
    look_at(what, r_, ((struct T *)r_)->at, n, sizeof(((struct T *)0)->at[0]));   \
  } while (0)
static void new_arrays(void) {
  for (int32_t n = 0; n <= 70; n++) {
    LOOK_AT("an array of the program", TW_ARRAY_ZERO(rt_types__Array, n), rt_types__Array, n);
    LOOK_AT("an array of bytes", TW_ARRAY_ZERO(rt_types__ArrayByte, n), rt_types__ArrayByte, n);
    LOOK_AT("an array of integers", TW_ARRAY_ZERO(rt_types__ArrayI64, n), rt_types__ArrayI64, n);
    LOOK_AT("an array of numbers of 32 bits", TW_ARRAY_ZERO(rt_types__I32Array, n), rt_types__I32Array, n);
    LOOK_AT("an array of a host function", tw_new_array(n), rt_types__Array, n);
  }
}

// ── References that only the function has ─────────────────────────────────────────────────

// With a collection at every allocation, and memory that is filled when it is freed. What a function gets is nowhere else, so if it hides
// that while it makes another object, it is gone.
#define TEXT "a text that nobody else has"
static __attribute__((noinline)) tw_ref new_text(void) { return tw_new_text(TEXT); }
// The calls that made it leave copies on the stack below, where the frames of the next calls are and the collector looks. They would keep it
// by chance.
static __attribute__((noinline)) void clear_stack(void) {
  volatile char room[1 << 14];
  for (size_t i = 0; i < sizeof room; i++) room[i] = 0;
}
static void look_at_text(const char *what, tw_ref s) {
  if (!tw_in(s, ID_rt_types__String, LAST_rt_types__String) || tw_string_length(s) != strlen(TEXT)
      || memcmp(tw_string_bytes(s), TEXT, strlen(TEXT))) wrong("%s has lost its value", what);
}
static __attribute__((noinline)) void results(void) {
  for (int i = 0; i < 2; i++) {
    tw_ref value = new_text();
    // The place where the next object goes counts for the last one before it, and somebody always has that in a register.
    tw_new_bytes("", 0);
    uintptr_t text = ~(uintptr_t)value;
    clear_stack();
    tw_ref r = tw_new_result(i, (tw_ref)~text);
    if (((struct rt_types__Variant *)r)->f_variant_id != i) wrong("a result is another variant");
    look_at_text("a result", ((struct rt_types__Array *)((struct rt_types__Variant *)r)->f_payload)->at[0]);
  }
}
// `tw_new_string` itself makes two objects.
static __attribute__((noinline)) void strings(void) { look_at_text("a string", new_text()); }

// ── All of them ───────────────────────────────────────────────────────────────────────────

#define CASE(name) {#name, name}
static const struct {
  const char *name;
  void (*run)(void);
} cases[] = {CASE(new_arrays), CASE(results), CASE(strings)};
static void (*chosen)(void);
static void run_case(void) {
  chosen();
  puts("ok");
}

int main(int argc, char **argv) {
  for (size_t i = 0; argc == 2 && i < sizeof cases / sizeof *cases; i++) {
    if (strcmp(argv[1], cases[i].name)) continue;
    chosen = cases[i].run;
    struct tw_program all = with_tables(run_case, 0);
    tw_main(argc, argv, &all);
  }
  return 2;
}
