// What the C that `twk build x.tw --c-files DIR` writes is made of: values, objects, allocation,
// checks and the operations of Wasm. Clang only. See docs/design/native-backend.md.
//
// The program can be compiled with
//   -DTW_NO_CHECKS     null, bounds and casts are not checked. Only to measure what checks cost
//   -DTW_TRACES        with the tables that `twk` makes for traces (its build does both)
//   -DTW_COUNTING      nothing is random, so that a program does the same work each time. Only to count it
//   -DTW_NEVER_FREE    without the collector: no memory is ever used again
//   -DTW_ALLOC_MALLOC  each object comes from malloc, and none is ever freed
//   -DTW_COUNT         prints the number and the size of the allocations at the end
//   -DTW_DEBUG         each access checks that the object has the type that the code expects
//   -DTW_TASK_SEED     a turn never ends because of the time, and TW_TASK_SEED in the environment makes the order of
//                      tasks random, see twinkle_turns.h
//   -DTW_TASK_CHECK    looks at each value that another task can get, see twinkle_task_check.h. The C has to be written
//                      with TWINKLE_TASK_CHECK=1 in the environment
// What can be chosen when the program runs is in twinkle_heap.c.
#pragma once

// All of C's library for all files, whatever they need. GNU's hides much of it otherwise, and musl and macOS do not, so
// a file that forgets to ask would only fail with GNU's. This comes before the first header of the system.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

// The program that shows errors, boot/native_trace_renderer.tw, is a part of each program with traces, see
// twinkle_trace.c. The compiler puts a prefix in front of its names. These here are the other ones that both
// have. It never frees anything, and does without all that is for finding mistakes in a program. So its objects are
// the same whatever the options of the program are, and build.sh makes them once for all programs.
#ifdef TW_RENDERER
#undef TW_TRACES
#undef TW_DEBUG
#undef TW_COUNT
#undef TW_TASK_CHECK
#undef TW_ALLOC_MALLOC
#undef TW_NEVER_FREE
#define TW_NEVER_FREE
#define main tw_start_renderer
#define tw_main tw_run_renderer
#endif

#include <inttypes.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#pragma clang diagnostic ignored "-Wunused-function"
#pragma clang diagnostic ignored "-Wunused-variable"
#pragma clang diagnostic ignored "-Wunused-label"
#pragma clang diagnostic ignored "-Wparentheses-equality"
#pragma clang diagnostic ignored "-Wstatic-in-inline"

#include "twinkle_processor.h"
#include "twinkle_system.h"

#define TW_INLINE static inline __attribute__((always_inline))
#define TW_LIKELY(c) __builtin_expect(!!(c), 1)
#define TW_UNLIKELY(c) __builtin_expect(!!(c), 0)

// A function with several results returns up to four values in registers this way. Without
// it, a struct of more than 16 bytes goes through memory.
#define TW_RESULTS __attribute__((swiftcall))
// The call gives up the frame, at every optimization level, or does not compile.
#define TW_TAIL __attribute__((musttail))

// An error shows where it happened, and so do the calls that led there. So each call has to stay on its own: clang
// would make one out of two that end in the same way. A call that `KEEP_CALLS_APART` cannot reach, since it
// goes through a value, is a statement with TW_APART.
// A function with TW_KEEPS_FRAME is still on the stack while something runs that it calls at its end, except with TW_TAIL.
// It belongs to the declaration, since clang does not look at the definition any more after the first call.
#ifdef TW_TRACES
#define TW_KEEP_CALLS_APART \
  _Pragma("clang attribute push(__attribute__((nomerge)), apply_to = function)")
#define TW_KEEP_CALLS_APART_END _Pragma("clang attribute pop")
#define TW_APART [[clang::nomerge]]
#define TW_KEEPS_FRAME __attribute__((disable_tail_calls))
#else
#define TW_KEEP_CALLS_APART
#define TW_KEEP_CALLS_APART_END
#define TW_APART
#define TW_KEEPS_FRAME
#endif

// A program comes in several C files. This is for what they share.
#define TW_LOCAL __attribute__((visibility("hidden")))
// A copy of a function of another file, which clang can put in place of a call. It never becomes a
// function of its own: calls that stay go to the other file.
#define TW_COPY extern inline __attribute__((gnu_inline, visibility("hidden")))

TW_KEEP_CALLS_APART

// ── Traps ─────────────────────────────────────────────────────────────────────────────────

// An error of the task that runs. It ends the program if it is the top level, or if nobody waits for the
// task. Output that was printed before comes out first.
_Noreturn __attribute__((cold, noinline)) void tw_trap(const char *message);
// The same with a message that can contain zeros.
_Noreturn __attribute__((cold, noinline)) void tw_fail(const char *message, size_t length);
// Ends the program with an error, whoever runs: there is no memory, or something is broken.
_Noreturn __attribute__((cold, noinline)) void tw_die(const char *message);
_Noreturn __attribute__((noinline)) void tw_die_with(const char *message, size_t length);
// The common ones, each with its message. Every check has a call of its own, which is a single instruction this way.
_Noreturn __attribute__((cold, noinline)) void tw_trap_null(void);
_Noreturn __attribute__((cold, noinline)) void tw_trap_bounds(void);
_Noreturn __attribute__((cold, noinline)) void tw_trap_cast(void);
_Noreturn __attribute__((cold, noinline)) void tw_trap_data(void);

#ifdef TW_NO_CHECKS
#define TW_CHECK(ok, trap) ((void)0)
#else
#define TW_CHECK(ok, trap) (TW_LIKELY(ok) ? (void)0 : trap())
#endif

// ── Objects ───────────────────────────────────────────────────────────────────────────────

// Each object starts with one word: the id of its type (24 bits), 8 bits for a collector, and
// the length of an array (32 bits). The program defines a struct T for each type, and the
// constants ID_T and LAST_T. The subtypes of T have the ids after ID_T up to LAST_T.
struct tw_object {
  uint64_t header;
};

// An object, null, or an i31: a number of 31 bits with the lowest bit set.
typedef struct tw_object *tw_ref;
typedef void (*tw_func)(void);

#define TW_HEADER(id, length) ((uint64_t)(id) | (uint64_t)(uint32_t)(length) << 32)
#define TW_TYPE(r) ((uint32_t)(r)->header & 0xFFFFFF)
#define TW_LENGTH(r) ((int32_t)((r)->header >> 32))

TW_INLINE bool tw_is_i31(tw_ref r) { return (uintptr_t)r & 1; }

TW_INLINE bool tw_in(tw_ref r, uint32_t first, uint32_t last) {
  return TW_TYPE(r) - first <= last - first;
}

#ifdef TW_DEBUG
void tw_check_object(tw_ref r, uint32_t first, uint32_t last);
TW_INLINE tw_ref tw_checked(tw_ref r, uint32_t first, uint32_t last) {
  tw_check_object(r, first, last);
  return r;
}
#define TW_OBJECT(T, r) ((struct T *)tw_checked(r, ID_##T, LAST_##T))
#else
#define TW_OBJECT(T, r) ((struct T *)(r))
#endif

// All reads and writes of objects go through these.
#define TW_FIELD(T, r, field) (TW_OBJECT(T, r)->field)
#define TW_SET_FIELD(T, r, field, v) ((void)(TW_OBJECT(T, r)->field = (v)))

// Fields that can change while other threads read the object (`WhileRead` in boot/compiler/codegen/wasm_ir.tw). Each value that
// such a field ever has is right for a reader. Who gives it a new object stores that with release, so that nobody sees the
// address before the content. A reader only follows the address, and every processor keeps that order, so an
// ordinary load does, which clang can take out of loops. The thread sanitizer wants to be told.
#if defined(__has_feature)
#if __has_feature(thread_sanitizer)
#define TW_TSAN
#endif
#endif
#ifdef TW_TSAN
#define TW_SHARED_FIELD(T, r, field) __atomic_load_n(&TW_OBJECT(T, r)->field, __ATOMIC_CONSUME)
#define TW_SET_SHARED_NUMBER(T, r, field, v) __atomic_store_n(&TW_OBJECT(T, r)->field, v, __ATOMIC_RELAXED)
#else
#define TW_SHARED_FIELD TW_FIELD
#define TW_SET_SHARED_NUMBER TW_SET_FIELD
#endif
#define TW_PUBLISH_IN_FIELD(T, r, field, v) __atomic_store_n(&TW_OBJECT(T, r)->field, v, __ATOMIC_RELEASE)

#define TW_AT(T, r, i)                                                                         \
  ({                                                                                           \
    tw_ref r_ = (r);                                                                           \
    uint32_t i_ = (uint32_t)(i);                                                               \
    TW_CHECK(i_ < (uint32_t)TW_LENGTH(r_), tw_trap_bounds);                                    \
    TW_OBJECT(T, r_)->at[i_];                                                                  \
  })
#define TW_SET_AT(T, r, i, v)                                                                  \
  ({                                                                                           \
    tw_ref r_ = (r);                                                                           \
    uint32_t i_ = (uint32_t)(i);                                                               \
    TW_CHECK(i_ < (uint32_t)TW_LENGTH(r_), tw_trap_bounds);                                    \
    TW_OBJECT(T, r_)->at[i_] = (v);                                                            \
    (void)0;                                                                                   \
  })

TW_INLINE tw_ref tw_nonnull(tw_ref r) {
  TW_CHECK(r, tw_trap_null);
  return r;
}
TW_INLINE tw_func tw_nonnull_func(tw_func f) {
  TW_CHECK(f, tw_trap_null);
  return f;
}

// Tests and casts. The forms with `any` are for references that can be an i31.
#define TW_IS(T, r) tw_is(r, ID_##T, LAST_##T)
#define TW_ANY_IS(T, r) tw_any_is(r, ID_##T, LAST_##T)
#define TW_CAST(T, r) tw_cast(r, ID_##T, LAST_##T)
#define TW_ANY_CAST(T, r) tw_any_cast(r, ID_##T, LAST_##T)
#define TW_CAST_NULL(T, r) tw_cast_null(r, ID_##T, LAST_##T)
#define TW_ANY_CAST_NULL(T, r) tw_any_cast_null(r, ID_##T, LAST_##T)

TW_INLINE int32_t tw_is(tw_ref r, uint32_t first, uint32_t last) {
  return r && tw_in(r, first, last);
}
TW_INLINE int32_t tw_any_is(tw_ref r, uint32_t first, uint32_t last) {
  return r && !tw_is_i31(r) && tw_in(r, first, last);
}
TW_INLINE tw_ref tw_cast(tw_ref r, uint32_t first, uint32_t last) {
  TW_CHECK(tw_is(r, first, last), tw_trap_cast);
  return r;
}
TW_INLINE tw_ref tw_any_cast(tw_ref r, uint32_t first, uint32_t last) {
  TW_CHECK(tw_any_is(r, first, last), tw_trap_cast);
  return r;
}
TW_INLINE tw_ref tw_cast_null(tw_ref r, uint32_t first, uint32_t last) {
  TW_CHECK(!r || tw_in(r, first, last), tw_trap_cast);
  return r;
}
TW_INLINE tw_ref tw_any_cast_null(tw_ref r, uint32_t first, uint32_t last) {
  TW_CHECK(!r || (!tw_is_i31(r) && tw_in(r, first, last)), tw_trap_cast);
  return r;
}

TW_INLINE tw_ref tw_i31(int32_t v) { return (tw_ref)(uintptr_t)((uint32_t)v << 1 | 1); }
TW_INLINE int32_t tw_i31_get_s(tw_ref r) { return (int32_t)(uint32_t)(uintptr_t)r >> 1; }
TW_INLINE int32_t tw_i31_get_u(tw_ref r) {
  return (int32_t)((uint32_t)(uintptr_t)r >> 1);
}
TW_INLINE tw_ref tw_cast_i31(tw_ref r) {
  TW_CHECK(tw_is_i31(r), tw_trap_cast);
  return r;
}
TW_INLINE tw_ref tw_cast_i31_null(tw_ref r) {
  TW_CHECK(!r || tw_is_i31(r), tw_trap_cast);
  return r;
}
TW_INLINE tw_ref tw_cast_none(tw_ref r) {
  TW_CHECK(!r, tw_trap_cast);
  return r;
}

// With -DTW_CHECK_STOPS, a test ends with a message where a thread could stand still and has a lock that others need, whether anybody
// asks it to or not. See twinkle_threads.h.
#if defined(TW_CHECK_STOPS) && !defined(TW_RENDERER)
void tw_check_free(void);
#else
#define tw_check_free() ((void)0)
#endif

// ── The state at the end of the stack ─────────────────────────────────────────────────────

// What the code that runs needs all the time or keeps between two calls, and what must not be in variables, as soon as
// several threads run tasks. All code of the program and nearly all of the runtime runs on stacks
// of our own (twinkle_stacks.c), and each has this at its end, found from the stack pointer.
//
// There are no variables of a thread (`_Thread_local`): clang may keep the address of one, and a task can go on in another
// thread. The address of this state never changes for a task.
struct tw_state {
#ifdef TW_TASK_SEED
  // The check at which the turn ends. First, since the code that shows errors is compiled without this and finds all others from the end.
  uint64_t checks_left;
#endif
  // Second results of functions for dicts, by the names in boot/compiler/codegen/runtime/dict.tw. What is before them must not move the rest.
  _Alignas(16) int32_t was_replace, dict_order_index, dict_removed_index;
  // The cells that the task is updating, see boot/compiler/codegen/emit/cell_update.tw.
  tw_ref cells_in_update;
  // Between the two calls that read a file into the linear memory.
  char *open_file;
  size_t open_size;
  struct task *task; // that runs here. Null for the loop that gives turns
  // Everything above belongs to the task, and the rest to the thread.
  // What the thread is asked for at its next check, see `tw_check`. Others write it.
  uint32_t asked;
  // This goes along at a switch. New objects lie one after the other from `next` to `limit`. The two are not next to each other:
  // clang would load both with one instruction, and the processor has to wait if half of what it loads was stored just before.
  struct tw_room {
    char *next;
    struct tw_thread *thread; // whose it is, see twinkle_threads.h
    char *limit;
  } room;
} __attribute__((aligned(16)));
#define TW_STATE ((struct tw_state *)tw_end_of_memory() - 1)

#include "twinkle_shared.h"

// ── Checks ────────────────────────────────────────────────────────────────────────────────

// Code that can run for long passes a check again and again, so that the thread can be asked to stop there: because its
// turn is over, or because another thread collects. The compiler puts them into loops and into functions that lead to themselves
// (boot/compiler/codegen/c/checks.tw), only in programs with tasks. At a check
//
// - every object is complete, and every reference that is needed later is on the stack or in a register, as at an allocation;
// - other tasks may run, and the task may go on in another thread.
//
// All that asks for something sets a bit in the same word, so that a check costs one load and one jump. `tw_stop_here`
// (twinkle_turns.c) does what was asked. That one saves the registers that it uses, so the code around a check
// can keep its values where they are.
enum { TW_END_TURN = 1, TW_STAND_STILL = 2 };
__attribute__((preserve_most, cold, noinline)) void tw_stop_here(void);
TW_INLINE void tw_check(void) {
  tw_check_free();
#ifdef TW_TASK_SEED
  if (TW_UNLIKELY(!--TW_STATE->checks_left)) __atomic_fetch_or(&TW_STATE->asked, TW_END_TURN, __ATOMIC_RELAXED);
#endif
  if (TW_UNLIKELY(__atomic_load_n(&TW_STATE->asked, __ATOMIC_RELAXED))) tw_stop_here();
}

// A loop that counts from `at` up to `end` runs in pieces with a check in between. This is the end of the next one, where
// `at` is below `end`.
#define TW_PIECE 4096
TW_INLINE int64_t tw_piece(int64_t at, int64_t end) {
  int64_t next = (uint64_t)end - (uint64_t)at > TW_PIECE ? at + TW_PIECE : end;
  __builtin_assume(next <= end);
  return next;
}
// These two change nothing. They tell clang what it does not see in the pieces, but does see in the loop as a whole: that
// `at` stays between where it was `first` and the end. So it leaves out the same tests of an index, and puts the
// same rounds together. Assumptions alone are not enough for it, at least up to clang 21.
TW_INLINE int64_t tw_counted(int64_t at, int64_t first) {
  __builtin_assume(at >= first);
  return at;
}
TW_INLINE int64_t tw_at_most(int64_t at, int64_t end) { return at < end ? at : end; }

// ── Allocation ────────────────────────────────────────────────────────────────────────────

// **What the collector needs from all code here, in twinkle_host.h and in the C of the program.** Any
// allocation can start a collection. At that point:
//
// - Every object is complete: it has its header, and each reference in it has a value. An array that
//   gets its elements one by one, with allocations in between, has to be cleared first.
// - Whoever needs an object later has a reference to it, or an address inside of it, in a local
//   variable. A pointer to the elements of an array is one. Memory from malloc is not looked at.
//
// An object to which such a word leads never moves, so pointers into it stay valid. All others can move in a collection, and then the collector changes
// every place that holds a reference. So a reference outside of an object, a stack and a global has to be one that `tw_each_task_place` gives.
#if !defined(TW_NEVER_FREE) && !defined(TW_ALLOC_MALLOC)
#define TW_COLLECTOR
#endif

// More memory, if the range is full. Not inline: clang must not know that it leaves an object alone
// that is not complete.
__attribute__((cold, noinline)) void *tw_allocate_slowly(size_t size);
_Noreturn void tw_out_of_memory(void);

#ifdef TW_COUNT
extern uint64_t tw_allocations;
extern uint64_t tw_allocated;
#define TW_COUNTED(size)                                                                       \
  (__atomic_fetch_add(&tw_allocations, 1, __ATOMIC_RELAXED), __atomic_fetch_add(&tw_allocated, size, __ATOMIC_RELAXED))
#else
#define TW_COUNTED(size) ((void)0)
#endif

// `size` is a multiple of 8.
TW_INLINE tw_ref tw_allocate(size_t size, uint64_t header) {
  tw_check_free();
  TW_COUNTED(size);
#ifdef TW_ALLOC_MALLOC
  char *p = malloc(size);
  if (TW_UNLIKELY(!p)) tw_out_of_memory();
#else
  struct tw_room *room = &TW_STATE->room;
  char *p = room->next;
  if (TW_LIKELY(size <= (size_t)(room->limit - p))) {
    room->next = p + size;
  } else {
    p = tw_allocate_slowly(size);
  }
#endif
  tw_ref r = (tw_ref)p;
  r->header = header;
  return r;
}

// The fields of a new object have to be written before anything else happens.
#define TW_NEW(T) tw_allocate(sizeof(struct T), TW_HEADER(ID_##T, 0))
#define TW_ARRAY_SIZE(T, n) \
  ((sizeof(struct T) + (size_t)(uint32_t)(n) * sizeof(((struct T *)0)->at[0]) + 7) & ~(size_t)7)
#define TW_NEW_ARRAY(T, n)                                                                     \
  ({                                                                                           \
    int32_t n_ = (n);                                                                          \
    if (TW_UNLIKELY(n_ < 0)) tw_trap("requested new array is too large");                      \
    tw_allocate(TW_ARRAY_SIZE(T, n_), TW_HEADER(ID_##T, n_));                                  \
  })
#define TW_INIT_AT(T, r, i, v) ((void)(((struct T *)(r))->at[i] = (v)))

#define TW_ARRAY_FILLED(T, v, n)                                                               \
  ({                                                                                           \
    __auto_type v_ = (v);                                                                      \
    int32_t c_ = (n);                                                                          \
    tw_ref a_ = TW_NEW_ARRAY(T, c_);                                                           \
    for (uint32_t k_ = 0; k_ < (uint32_t)c_; k_++) ((struct T *)a_)->at[k_] = v_;              \
    a_;                                                                                        \
  })
#define TW_ARRAY_ZERO(T, n)                                                                    \
  ({                                                                                           \
    int32_t c_ = (n);                                                                          \
    tw_ref a_ = TW_NEW_ARRAY(T, c_);                                                           \
    memset(((struct T *)a_)->at, 0, (size_t)(uint32_t)c_ * sizeof(((struct T *)0)->at[0]));    \
    a_;                                                                                        \
  })
// Of the constant `data`, `n` elements that start at the byte `from`.
#define TW_ARRAY_DATA(T, data, size, from, n)                                                  \
  ({                                                                                           \
    uint32_t f_ = (uint32_t)(from);                                                            \
    int32_t c_ = (n);                                                                          \
    size_t b_ = (size_t)(uint32_t)c_ * sizeof(((struct T *)0)->at[0]);                         \
    TW_CHECK(f_ + b_ <= (size), tw_trap_data);                                                 \
    tw_ref a_ = TW_NEW_ARRAY(T, c_);                                                           \
    memcpy(((struct T *)a_)->at, (data) + f_, b_);                                             \
    a_;                                                                                        \
  })
// The two arrays have elements of the same C type, and may be the same.
#define TW_ARRAY_COPY(T, to, at_to, U, from, at_from, n)                                       \
  ({                                                                                           \
    tw_ref d_ = (to), s_ = (from);                                                             \
    uint32_t i_ = (uint32_t)(at_to), j_ = (uint32_t)(at_from), c_ = (uint32_t)(n);             \
    TW_CHECK((uint64_t)i_ + c_ <= (uint32_t)TW_LENGTH(d_) &&                                   \
                 (uint64_t)j_ + c_ <= (uint32_t)TW_LENGTH(s_),                                 \
             tw_trap_bounds);                                                                  \
    memmove(TW_OBJECT(T, d_)->at + i_, TW_OBJECT(U, s_)->at + j_,                              \
            (size_t)c_ * sizeof(((struct T *)0)->at[0]));                                      \
    (void)0;                                                                                   \
  })

// ── Numbers ───────────────────────────────────────────────────────────────────────────────

// Integers wrap and shifts use the low bits of the count. Both are undefined for signed
// numbers in C.
#define TW_ADD32(a, b) ((int32_t)((uint32_t)(a) + (uint32_t)(b)))
#define TW_SUB32(a, b) ((int32_t)((uint32_t)(a) - (uint32_t)(b)))
#define TW_MUL32(a, b) ((int32_t)((uint32_t)(a) * (uint32_t)(b)))
#define TW_SHL32(a, b) ((int32_t)((uint32_t)(a) << ((b) & 31)))
#define TW_SHR32_U(a, b) ((int32_t)((uint32_t)(a) >> ((b) & 31)))
#define TW_ADD64(a, b) ((int64_t)((uint64_t)(a) + (uint64_t)(b)))
#define TW_SUB64(a, b) ((int64_t)((uint64_t)(a) - (uint64_t)(b)))
#define TW_MUL64(a, b) ((int64_t)((uint64_t)(a) * (uint64_t)(b)))
#define TW_SHL64(a, b) ((int64_t)((uint64_t)(a) << ((b) & 63)))
#define TW_SHR64_S(a, b) ((int64_t)(a) >> ((b) & 63))
#define TW_SHR64_U(a, b) ((int64_t)((uint64_t)(a) >> ((b) & 63)))

// Results that have to fit. `stop` never returns. After an addition or a subtraction it gets the result and the right operand, and not
// the left one, which would have to be kept for it: see boot/compiler/codegen/runtime/int_overflow.tw.
#define TW_ADD64_CHECKED(a, b, stop) TW_SUM64_CHECKED(add, a, b, stop)
#define TW_SUB64_CHECKED(a, b, stop) TW_SUM64_CHECKED(sub, a, b, stop)
#define TW_SUM64_CHECKED(op, a, b, stop)                                                       \
  ({                                                                                           \
    int64_t b_ = (b), result_;                                                                 \
    if (TW_UNLIKELY(__builtin_##op##_overflow((int64_t)(a), b_, &result_))) {                  \
      stop(result_, b_);                                                                       \
      __builtin_unreachable();                                                                 \
    }                                                                                          \
    result_;                                                                                   \
  })
#define TW_MUL64_CHECKED(a, b, stop)                                                           \
  ({                                                                                           \
    int64_t a_ = (a), b_ = (b), result_;                                                       \
    if (TW_UNLIKELY(__builtin_mul_overflow(a_, b_, &result_))) {                               \
      stop(a_, b_);                                                                            \
      __builtin_unreachable();                                                                 \
    }                                                                                          \
    result_;                                                                                   \
  })

// These checks are part of what the operation means, so TW_NO_CHECKS leaves them in.
// The only division of an Int whose result does not fit. The runtime, which has the one of 32 bits, never divides by -1.
#define TW_QUOTIENT_TOO_LARGE "-9223372036854775808 / -1 does not fit an `Int`"
#define TW_DIVISION(bits)                                                                      \
  TW_INLINE int##bits##_t tw_div##bits(int##bits##_t a, int##bits##_t b) {                     \
    if (TW_UNLIKELY(b == 0)) tw_trap("divide by zero");                                        \
    if (TW_UNLIKELY(b == -1 && a == INT##bits##_MIN)) tw_trap(TW_QUOTIENT_TOO_LARGE); \
    return a / b;                                                                              \
  }                                                                                            \
  TW_INLINE int##bits##_t tw_rem##bits(int##bits##_t a, int##bits##_t b) {                     \
    if (TW_UNLIKELY(b == 0)) tw_trap("remainder by zero");                                     \
    return b == -1 ? 0 : a % b;                                                                \
  }
TW_DIVISION(32)
TW_DIVISION(64)

TW_INLINE double tw_min(double a, double b) {
  if (a != a || b != b) return __builtin_nan("");
  if (a == b) return __builtin_signbit(a) ? a : b;
  return a < b ? a : b;
}
TW_INLINE double tw_max(double a, double b) {
  if (a != a || b != b) return __builtin_nan("");
  if (a == b) return __builtin_signbit(a) ? b : a;
  return a > b ? a : b;
}
TW_INLINE int64_t tw_trunc(double x) {
  // False for NaN too.
  if (TW_UNLIKELY(!(x >= -0x1p63 && x < 0x1p63))) tw_trap("float unrepresentable in integer range");
  return (int64_t)x;
}
TW_INLINE int64_t tw_bits(double x) {
  int64_t n;
  memcpy(&n, &x, 8);
  return n;
}
TW_INLINE double tw_from_bits(int64_t n) {
  double x;
  memcpy(&x, &n, 8);
  return x;
}

// ── Linear memory ─────────────────────────────────────────────────────────────────────────

// All 4 GB that 32 bits can address are reserved, so it never moves.
extern char *tw_memory;
extern uint64_t tw_memory_size;
int32_t tw_memory_grow(int32_t pages);

TW_INLINE char *tw_address(int32_t address, uint32_t offset, uint32_t size) {
  uint64_t at = (uint64_t)(uint32_t)address + offset;
  if (TW_UNLIKELY(at + size > TW_SHARED(tw_memory_size))) tw_trap("memory access out of bounds");
  return tw_memory + at;
}
#define TW_LOAD(type, address, offset)                                                         \
  ({                                                                                           \
    type m_;                                                                                   \
    memcpy(&m_, tw_address(address, offset, sizeof(type)), sizeof(type));                      \
    m_;                                                                                        \
  })
#define TW_STORE(type, address, offset, v)                                                     \
  ({                                                                                           \
    type m_ = (type)(v);                                                                       \
    memcpy(tw_address(address, offset, sizeof(type)), &m_, sizeof(type));                      \
    (void)0;                                                                                   \
  })

// ── Raw memory ────────────────────────────────────────────────────────────────────────────

// Memory by its address, for the collector and other code of the library: the functions of
// boot/compiler/codegen/runtime/raw.tw for a native program. Nothing is checked.
#define TW_RAW_ACCESS(bits)                                                                    \
  TW_INLINE int64_t twinkle_raw__load##bits(int64_t at) {                                      \
    uint##bits##_t n;                                                                          \
    memcpy(&n, (const void *)at, sizeof n);                                                    \
    return (int64_t)n;                                                                         \
  }                                                                                            \
  TW_INLINE void twinkle_raw__store##bits(int64_t at, int64_t value) {                         \
    uint##bits##_t n = (uint##bits##_t)value;                                                  \
    memcpy((void *)at, &n, sizeof n);                                                          \
  }
TW_RAW_ACCESS(8)
TW_RAW_ACCESS(32)
TW_RAW_ACCESS(64)
TW_INLINE void twinkle_raw__copy(int64_t to, int64_t from, int64_t n) {
  memcpy((void *)to, (const void *)from, (size_t)n);
}
TW_INLINE void twinkle_raw__clear(int64_t at, int64_t n) { memset((void *)at, 0, (size_t)n); }
TW_INLINE void twinkle_raw__fill(int64_t at, int64_t n, int64_t byte) { memset((void *)at, (int)(byte & 255), (size_t)n); }
// Several threads may do this at the same time, and none needs to know what else the others have done: no order is asked for.
TW_INLINE int64_t twinkle_raw__load_bits(int64_t at) { return __atomic_load_n((int64_t *)at, __ATOMIC_RELAXED); }
TW_INLINE int64_t twinkle_raw__set_bits(int64_t at, int64_t bits) { return __atomic_fetch_or((int64_t *)at, bits, __ATOMIC_RELAXED); }
// The zeros below the lowest one of `n`, which is not 0.
TW_INLINE int64_t twinkle_raw__zeros_below(int64_t n) { return __builtin_ctzll((uint64_t)n); }
TW_INLINE int64_t twinkle_raw__count_ones(int64_t n) { return __builtin_popcountll((uint64_t)n); }
TW_INLINE void twinkle_raw__fetch(int64_t at) { __builtin_prefetch((const void *)at); }
// Address space for `n` bytes that are 0. It takes memory only where it is written to.
int64_t twinkle_raw__reserve(int64_t n);
// The bytes are 0 again and take no memory until they are written to.
void twinkle_raw__give_back(int64_t at, int64_t size);
_Noreturn void twinkle_raw__stop(int64_t reason);

// ── The program ───────────────────────────────────────────────────────────────────────────

// The results of a function with several, named after their C types. The program defines the
// others that it needs.
typedef struct {
  double r0;
  int32_t r1;
} tw_results_di;

// What the host functions remember about the program.
extern uint64_t tw_start_time;
extern bool tw_input_ended;

// Random bytes that are fit for secrets, at most 256 at once.
void tw_random_bytes(void *to, size_t size);

// How a program runs: as it is, as one test as a whole, or once for each of its test blocks. See twinkle_tests.h.
enum tw_start { TW_IS_NO_TEST, TW_IS_A_TEST, TW_HAS_TEST_BLOCKS };

// boot/collector/object.tw describes the table of these. Behind it are the offsets.
struct tw_type {
  uint32_t size, element, references, offsets;
};

// What the runtime has to know about a program. It has the same fields with all options, and 0 for what is not there. TW_TABLES in
// twinkle_types.h fills in those with tables.
struct tw_program {
  void (*run)(void);
  // Calls a function of a task. 0 if there are no tasks.
  tw_ref (*run_task)(tw_ref);
  // How many pages the linear memory has at the start and at most. 0 for a program without one.
  uint32_t first_pages, most_pages;
  enum tw_start start;
  int64_t test_blocks;
  // The ids of types are below `type_count`, and none is 0. Not all numbers below it are the id of a type: these have no name, and a size of 0.
  const char *const *type_names;
  const struct tw_type *types;
  uint32_t type_count, global_count;
  // Where the globals with references are.
  tw_ref *const *globals;
  // Written by the compiler: a table for each file of the program, with a 0 behind the last one, and where its C comes from. See
  // boot/lib/debug/native_calls.tw and native_positions.tw.
  const unsigned char *const *call_tables;
  const char *positions;
  size_t positions_size;
};
// The one that runs. `tw_main` sets it, before anything else. The program that shows errors has one too, which never comes here.
extern struct tw_program tw_program;

#ifdef TW_COLLECTOR
// The functions of boot/collector/program.tw, for twinkle_heap.c. An address is an `Int` there. The file with the collector
// sees this as well, so clang refuses it if a function has other parameters.
int64_t tw_collector_create(int64_t addresses, int64_t most_memory, int64_t types, int64_t type_count, int64_t least_allowance);
int64_t tw_collector_new_thread(void);
int64_t tw_collector_allocate_own(int64_t heap, int64_t thread, int64_t next, int64_t limit, int64_t size);
int64_t tw_collector_allocate(int64_t heap, int64_t thread, int64_t next, int64_t limit, int64_t size);
void tw_collector_close_ranges(int64_t heap, int64_t thread, int64_t next, int64_t limit);
void tw_collector_begin(int64_t heap);
void tw_collector_add_root(int64_t heap, int64_t reference);
void tw_collector_add_words(int64_t heap, int64_t from, int64_t to);
int64_t tw_collector_most_markers(void);
int64_t tw_collector_marker(int64_t heap, int64_t n);
void tw_collector_begin_trace(int64_t heap);
int64_t tw_collector_trace_some(int64_t heap, int64_t marker, int64_t count);
void tw_collector_hand_over(int64_t from, int64_t to);
void tw_collector_end_trace(int64_t heap);
void tw_collector_give_up(int64_t heap);
int64_t tw_collector_sweep(int64_t heap);
void tw_collector_begin_move(int64_t heap);
int32_t tw_collector_look_at_blocks(int64_t heap, int64_t count);
int64_t tw_collector_choose(int64_t heap, int64_t most_at_once);
int32_t tw_collector_find_places(int64_t heap, int64_t count);
int32_t tw_collector_next_part(int64_t heap);
int64_t tw_collector_move(int64_t heap);
int64_t tw_collector_new_place(int64_t heap, int64_t reference);
void tw_collector_end_move(int64_t heap);
int64_t tw_collector_give_back_some(int64_t heap, int64_t most);
int64_t tw_collector_memory(int64_t heap);
int64_t tw_collector_empty_memory(int64_t heap);
void tw_collector_avoid_holes(int64_t heap);
void tw_collector_know_new_objects(int64_t heap);
int32_t tw_collector_is_sound_reference(int64_t heap, int64_t reference);
int64_t tw_collector_broken_object(int64_t heap);
int64_t tw_collector_left_over(int64_t heap);
int64_t tw_collector_unknown_object(int64_t heap);
void tw_collector_fill_dead(int64_t heap);
#endif

// Between the files of the runtime.
void tw_start_heap(void);
void tw_end_heap(void);
char *tw_reserve(size_t size);
void tw_leave_out_of_dumps(void *at, size_t size);

// Runs a program.
_Noreturn void tw_main(int argc, char **argv, const struct tw_program *program);
// Before the first module. What the runtime itself has asked for until then, such as the secrets of dicts, is the same in all tests.
void tw_tests_begin(void);
extern int tw_argc;
extern char **tw_argv;
// Generated code calls each function of the host through this, but for those that boot/compiler/codegen/c/host.tw names as harmless. In a program
// with tests, `what` may be the first thing outside of its memory. Then it splits here, see twinkle_tests.h.
extern bool tw_prepares_tests;
void tw_split_for_tests(const char *what);
TW_INLINE void tw_reaches_outside(const char *what) {
  if (TW_UNLIKELY(tw_prepares_tests)) tw_split_for_tests(what);
}
#define TW_OUTSIDE_CALL(f) (*(tw_reaches_outside(#f), f))
// Ends the program, whichever task calls it, after writing what was printed. If threads call it at the same time, the first one counts.
_Noreturn void tw_exit(int code);

// See twinkle_output.c. Everything that prints for the program uses the last one, and `line` adds the end of a line. All of
// them end the program if the output cannot be written.
void tw_start_output(void);
void tw_flush_output(void);
bool tw_output_is_left(void);
// For a thread that ends the program while others may hang: writes what was printed. If somebody has the lock for longer than this, the rest is lost.
void tw_take_output(int ms);
// After each call of a C library, which can print by itself.
void tw_others_print(void);
void tw_keep_output(void);
// The other way round, for one that wanted to end the program and came too late.
void tw_give_output(void);
void tw_write(FILE *stream, const char *bytes, size_t length, bool line);
// For files, and for messages when the program cannot go on. They wait for a reader or writer that is slower, also if the file is open in a way where the
// system does not do that. The first gives the error, or 0, and the second keeps it to itself.
int tw_write_all(int fd, const char *bytes, size_t length);
__attribute__((format(printf, 1, 2))) void tw_say(const char *format, ...);
// After the error EAGAIN: until the next try makes sense.
void tw_wait_for_file(int fd, bool writes);

// ── Tasks ─────────────────────────────────────────────────────────────────────────────────

// See twinkle_scheduler.h. A program without tasks is one as well. Before `program` it calls `prepare`, on a stack of
// our own as well.
_Noreturn void tw_run(void (*prepare)(void), void (*program)(void), tw_ref (*call)(tw_ref));
void tw_end_tasks(void);
// Gives the turn to the others, if there are any.
void tw_let_others_go(void);

// The bytes of each stack that can be used, up to its end and with the state. The rest before it is the guard, which cannot
// be touched. Only address space, until it is used. Each task can recurse as deep as on V8, which gives it 128 MB, also
// without optimization, where frames are larger.
#ifndef TW_STACK_SIZE
#define TW_STACK_SIZE (TW_SPAN - TW_BEHIND - TW_LEAST_GUARD)
#endif
// The guard is larger than any frame, so that no function steps over it, and a multiple of the page size of every system.
#define TW_LEAST_GUARD ((uintptr_t)16 << 20)
_Static_assert(TW_STACK_SIZE <= TW_SPAN - TW_BEHIND - TW_LEAST_GUARD, "the guard is too small");
TW_INLINE char *tw_start_of_stack(const struct tw_state *stack) { return (char *)(stack + 1) - TW_STACK_SIZE; }

// An overflow of the stack ends a task wherever it happens. Other tasks go on, so it must not happen in C code that
// has a lock, or changes something that others use, as the C library, the collector and the scheduler
// do. Such code calls this first, and then has more than enough.
#define TW_ROOM ((size_t)256 << 10)
TW_INLINE void tw_need_room(void) {
  if (TW_UNLIKELY((uintptr_t)__builtin_frame_address(0) + TW_STACK_SIZE < (uintptr_t)tw_end_of_memory() + TW_ROOM)) tw_trap("stack overflow");
}

// What a `Task` or a `Channel` of the program refers to, and what these need. TW_TYPES_OF_RUNTIME lists them.
struct task;
struct tw_queue {
  struct task *first, *last;
};
struct tw_task {
  uint64_t header;
  struct task *runs; // until it has ended
  tw_ref result;
  struct tw_failure *failure; // in place of a result
};
struct tw_failure {
  uint64_t header;
  tw_ref message;   // a `tw_bytes`, with the addresses of the trace behind the message
  uint64_t started; // the number of its task
  uint32_t length; // of the message alone
  bool asked; // whether somebody waited for the task, now or before
};
struct tw_bytes {
  uint64_t header;
  char at[];
};
struct tw_channel {
  uint64_t header;
  struct tw_values *values; // a ring, which starts at `from`. Its length is a power of two. Null while it has none
  uint32_t capacity, count, from;
  bool closed;
  struct tw_queue senders, receivers;
};
struct tw_values {
  uint64_t header;
  tw_ref at[];
};
// An address that a C library gave to the program, see twinkle_calls.h. The collector does not follow it.
struct tw_pointer {
  uint64_t header;
  void *at;
};

// **All types of objects that the runtime has.** This is the only place that lists them. Their ids, their names, and what
// the collector knows come from here, so a new type is one more line. A record says which of its fields hold references. For an
// array, clang sees that. The compiler does not know these types. It counts those of the program from 0, writes a list like
// this one, and C puts them behind.
#define TW_TYPES_OF_RUNTIME(RECORD, ARRAY)                                                       \
  RECORD(TW_FAILURE, tw_failure, TW_REFERENCE(tw_failure, message))                              \
  RECORD(TW_TASK, tw_task, TW_REFERENCE(tw_task, result) TW_REFERENCE(tw_task, failure))         \
  RECORD(TW_CHANNEL, tw_channel, TW_REFERENCE(tw_channel, values))                               \
  RECORD(TW_POINTER, tw_pointer, )                                                               \
  ARRAY(TW_BYTES, tw_bytes)                                                                      \
  ARRAY(TW_VALUES, tw_values)
#define TW_REFERENCE(T, field) offsetof(struct T, field),

// 0 is not the type of any object.
#define TW_ID_OF_TYPE(id, ...) id,
enum { TW_NO_TYPE, TW_TYPES_OF_RUNTIME(TW_ID_OF_TYPE, TW_ID_OF_TYPE) TW_FIRST_OF_PROGRAM };
// The id of a type of the program, by the number that the compiler gave it.
#define TW_ID(n) (TW_FIRST_OF_PROGRAM + (n))

tw_ref tw_task_create(tw_ref function);
tw_ref tw_task_await(tw_ref task);
tw_ref tw_task_try_await(tw_ref task);
void tw_yield(void);
// How many of them can run at once. A program without tasks can ask, and stays one.
int64_t rt_task__parallelism(void);
void tw_sleep(int64_t ms);
// What there is to read, at most `most` bytes, as soon as there is something. No bytes are the end, and null means that
// nothing came in time. A negative time is no limit. Freed by the caller.
char *tw_read_input(int64_t most, int64_t ms, size_t *length);
tw_ref tw_channel_new(int32_t capacity);
bool tw_channel_send(tw_ref channel, tw_ref v);
tw_ref tw_channel_receive(tw_ref channel);
void tw_channel_close(tw_ref channel);

// Waiting for a task or a channel may give no value, but a failure or that the channel is closed, which has no type.
TW_INLINE bool tw_is_value(tw_ref r) { return !r || tw_is_i31(r) || (TW_TYPE(r) != TW_FAILURE && TW_TYPE(r) != TW_NO_TYPE); }

// All that the scheduler has of objects: calls `place` with each place that holds a reference, `weak` with those that keep nothing alive,
// and `words` with the stack of each task that does not run. A place that nobody shows here is forgotten when an object moves, see
// docs/design/moving-objects.md.
void tw_each_task_place(void (*place)(tw_ref *), void (*weak)(tw_ref *), void (*words)(char *from, char *to));
// After marking.
void tw_forget_failures(bool (*is_alive)(tw_ref));

// ── Traces ────────────────────────────────────────────────────────────────────────────────

// See twinkle_trace.c. A trace has first where the stack ran out, or 0, and then what the calls on the stack return to, the
// innermost first.
// It is on the stack of whoever makes it, so that errors in several threads do not disturb each other.
struct tw_trace {
  size_t count;
  uint64_t at[1001];
};
// Write a trace of the calls that led to `frame`, or to where a signal came because the stack was full. The stack is that
// of the frame, and not always the one in use.
void tw_trace_calls(struct tw_trace *trace, const void *frame, const struct tw_state *stack);
void tw_trace_overflow(struct tw_trace *trace, const void *signal_context, const struct tw_state *stack);

// Several threads can want to end the program. The first one does, and this does not return for the others. From then on nobody
// but the first one prints. What it waits for is only that a line which is being printed is complete.
void tw_only_one_ends(void);
#ifdef TW_CHECK_STOPS
void tw_check_ends(void);
#else
#define tw_check_ends() ((void)0)
#endif
// Who does it, or null, and whether this thread does.
struct tw_thread;
extern struct tw_thread *tw_ends;
TW_INLINE bool tw_ends_program(const struct tw_thread *thread) { return thread && __atomic_load_n(&tw_ends, __ATOMIC_ACQUIRE) == thread; }

// The error that ends the program. Only for the thread that ends it.
extern struct tw_report {
  const char *message;
  size_t length;
  const struct tw_trace *trace;
  // In place of an error: where the tasks are (twinkle_where.h), and the name of the top level. The message is a note then, or empty.
  const struct tw_places *places;
  const char *top;
} tw_report;
extern bool tw_program_runs; // or is only about to start
// Shows the error and ends the program, which is not needed any more. Everything here stays as it is until then.
_Noreturn void tw_end_with(const char *message, size_t length, const struct tw_trace *trace);
// A `try` outside of functions met an error with this text, which nobody receives. The program goes on only for its
// `defer`s, and then ends with this error, whatever they do. `tw_end_after_try` returns if there is none.
void tw_try_failed(const char *message, size_t length);
void tw_end_after_try(void);
// Prints the message without its trace, and ends the program.
_Noreturn void tw_report_plainly(void);
// Prints it with its trace.
_Noreturn void tw_report_with_trace(void);
// Shows these places and ends the program, for who ends it already.
_Noreturn void tw_show_places(const struct tw_places *places, const char *top);
// What the renderer shows: 0 the message, 1 the addresses, 2 the positions, from 3 on each table of calls, and behind these the title of each place.
const void *tw_trace_part(int64_t part, size_t *size);
// Runs `f` on a stack of its own instead of the one in use. It must not return.
_Noreturn void tw_run_on_new_stack(void (*f)(void));

#ifdef TW_TRACES
// For `struct tw_program`. They are in a file of their own, which changes whenever a line moves.
extern const unsigned char *const tw_call_tables[];
extern const char tw_positions[];
extern const size_t tw_positions_size;
#endif

TW_KEEP_CALLS_APART_END
