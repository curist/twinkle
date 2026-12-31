// See twinkle_on_thread.h.
//
// `tw_call_below` puts the registers on the stack of the task, as at the end of a turn, and goes on below the loop. If the call is still that of the task when it is over,
// the way back is that of any function. If not, the results go into memory of their own, the task into the queue of those that are ready, and the thread back into its
// loop. The task then goes on like any other that has waited: where `tw_call_below` stopped.
#include "twinkle_on_thread.h"
#include "twinkle_scheduler.h"

#include <sched.h>

// ── From one stack to the other ───────────────────────────────────────────────────────────

// For the sanitizers. The functions that say it to them return on another stack than they began on, so nothing may be noted there.
#if defined(TW_TSAN)
#define ON_TWO_STACKS __attribute__((noinline, disable_sanitizer_instrumentation))
#elif defined(TW_ASAN)
#define ON_TWO_STACKS __attribute__((noinline, no_sanitize("address")))
#else
#define ON_TWO_STACKS
#endif

ON_TWO_STACKS static void now_on_thread(struct task *t, struct tw_thread *me) {
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(&t->sanitizer, me->loop_stack, me->loop_stack_size);
  __sanitizer_finish_switch_fiber(me->loop_sanitizer, 0, 0);
#endif
#ifdef TW_TSAN
  WITHOUT_SIGNALS(__tsan_switch_to_fiber(me->loop_fiber, 0));
#endif
}
ON_TWO_STACKS static void now_on_task(struct task *t, struct tw_thread *me) {
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(&me->loop_sanitizer, tw_start_of_stack(t->stack), TW_STACK_SIZE);
  __sanitizer_finish_switch_fiber(t->sanitizer, 0, 0);
#endif
#ifdef TW_TSAN
  WITHOUT_SIGNALS(__tsan_switch_to_fiber(t->fiber, 0));
#endif
}

// The call goes on without its task from now on, and is over. `t` may be somewhere else already.
ON_TWO_STACKS _Noreturn static void go_to_loop(struct tw_thread *me) {
#ifdef TW_ASAN
  // The loop says that it goes on.
  __sanitizer_start_switch_fiber(&me->loop_sanitizer, me->loop_stack, me->loop_stack_size);
#endif
#ifdef TW_TSAN
  // The loop says that it gets the lock from a task.
  __tsan_mutex_pre_unlock(&tw_tasks.lock, 0);
  __tsan_mutex_post_unlock(&tw_tasks.lock, 0);
#endif
  void *never;
  tw_switch(&never, me->loop);
  __builtin_unreachable();
}

// ── The call ──────────────────────────────────────────────────────────────────────────────

// What a thread and a task need for it is written down before the thread is outside. As long as nobody takes the task out of the call, all else stays as it is: the stack of the
// task is that of the thread, with the room for objects at its end, and the collector searches it from `place` on.
TW_INLINE void leave_task(struct task *t, struct tw_thread *me, void *c, size_t size, void *place) {
#ifdef TW_CHECK_STOPS
  if (me->lost_place) tw_wrong("a task runs, and its thread has no place");
  if (me->call.of) tw_wrong("a call begins in another one");
#endif
  tw_check_free();
  me->place = place;
  me->call.of = t;
  me->call.c = c;
  me->call.size = size;
  __atomic_store_n(&me->call.was_seen, false, __ATOMIC_RELAXED);
  tw_goes_outside(me);
#ifdef TW_LONG_CALLS
  // For tests: each call is long at once.
  tw_lock_tasks();
  // If the watcher was faster, the range can have another user already, and that one copies.
  if (tw_take_out_of_call(me)) tw_put_aside(t);
  tw_unlock_tasks();
#endif
}

// The collector reads all of this too, and nobody else who has the lock of the heap waits for that of the scheduler.
void tw_leave_call(struct tw_thread *t) {
  struct tw_state *loop = (struct tw_state *)(((uintptr_t)t->loop & -TW_SPAN) + TW_SPAN - TW_BEHIND) - 1;
  pthread_mutex_lock(&tw_heap_lock);
#ifdef TW_CHECK_STOPS
  if (t->doing != TW_HAS_LOST_PLACE) tw_wrong("a thread goes on before its task is out of the call");
#endif
  t->call.of->place = t->place;
  loop->room = t->stack->room;
  t->place = (char *)loop; // So there is nothing to search. The collector finds the task by itself.
  __atomic_store_n(&t->stack, loop, __ATOMIC_SEQ_CST);
  // Whoever stops all has asked the other stack.
  if (__atomic_load_n(&tw_stopper, __ATOMIC_SEQ_CST)) __atomic_fetch_or(&loop->asked, TW_STAND_STILL, __ATOMIC_RELAXED);
  pthread_mutex_unlock(&tw_heap_lock);
}

static __attribute__((noinline)) void give_to_queue(struct tw_thread *me, bool has_results) {
  struct task *t = me->call.of;
  void *results = has_results ? memcpy(resized(0, me->call.size + 1), me->call.c, me->call.size) : 0;
  me->call.of = 0;
  tw_lock_tasks();
  t->results = results;
  wake(t);
}

// False if the task does not go on here. Then this thread has the lock of the scheduler, and has to go to its loop.
TW_INLINE bool back_to_task(struct tw_thread *me, bool has_results) {
  if (TW_UNLIKELY(!tw_is_back(me))) {
    give_to_queue(me, has_results);
    return false;
  }
  me->call.of = 0;
  return true;
}

#if defined(TW_TSAN) || defined(TW_ASAN)
static __attribute__((noinline))
#else
TW_INLINE
#endif
bool call(struct task *t, void *c, void (*f)(void *), size_t size, struct tw_thread *me, void *place) {
  leave_task(t, me, c, size, place);
  f(c);
  return back_to_task(me, true);
}

ON_TWO_STACKS __attribute__((used)) static void *call_on_thread(struct task *t, void *c, void (*f)(void *), size_t size, struct tw_thread *me, void *place) {
  now_on_thread(t, me);
  if (TW_UNLIKELY(!call(t, c, f, size, me, place))) go_to_loop(me);
  now_on_task(t, me);
  return c;
}

// Goes on in `call_on_thread` on the other stack, from `c` down. `place` is that of the stack in use, as for `tw_switch`, and the registers there are only for whoever switches
// back: a function that returns has left them as they were.
#if defined(__aarch64__)
__attribute__((naked, noinline)) void *tw_call_below(struct task *t, void *c, void (*f)(void *), size_t size, struct tw_thread *me) {
  __asm__(
      "sub sp, sp, #160\n"
      "stp x19, x20, [sp]\n stp x21, x22, [sp, #16]\n stp x23, x24, [sp, #32]\n"
      "stp x25, x26, [sp, #48]\n stp x27, x28, [sp, #64]\n stp x29, x30, [sp, #80]\n"
      "stp d8, d9, [sp, #96]\n stp d10, d11, [sp, #112]\n stp d12, d13, [sp, #128]\n"
      "stp d14, d15, [sp, #144]\n"
      "mov x5, sp\n mov x19, x5\n mov sp, x1\n bl %c0\n mov sp, x19\n"
      "ldr x19, [sp]\n ldp x29, x30, [sp, #80]\n add sp, sp, #160\n ret\n" : : "S"(call_on_thread));
}
#else
__attribute__((naked, noinline)) void *tw_call_below(struct task *t, void *c, void (*f)(void *), size_t size, struct tw_thread *me) {
  __asm__(
      "pushq %%rbx\n pushq %%rbp\n pushq %%r12\n pushq %%r13\n pushq %%r14\n pushq %%r15\n"
      "movq %%rsp, %%r9\n movq %%r9, %%rbx\n movq %%rsi, %%rsp\n callq %c0\n movq %%rbx, %%rsp\n"
      "addq $40, %%rsp\n popq %%rbx\n ret\n" : : "i"(call_on_thread));
}
#endif

void tw_call_from_loop(void (*f)(void *), void *c) {
  tw_outside_begin();
  f(c);
  tw_outside_end();
}

// ── After it ──────────────────────────────────────────────────────────────────────────────

void tw_get_results(void *c, size_t size) {
  struct task *t = current;
  if (!t->results) tw_trap("stack overflow");
  tw_need_room();
  memcpy(c, t->results, size);
  free(t->results);
  t->results = 0;
}

// Whoever is out of its call has its stack where it was, or in a copy, and does not go on before the call has ended.
void tw_trace_task_of_call(struct tw_trace *trace) {
  struct tw_thread *me = TW_STATE->room.thread;
  struct task *t = me->call.of;
  if (!t || tw_ends_program(me)) return;
  tw_lock_tasks();
  char *place = t->place, *copy = 0;
  if (!place) {
    place = me->place;
  } else if (t->range->user) {
    // That one copies it aside first, without the lock.
    tw_unlock_tasks();
    while (!(copy = __atomic_load_n(&t->copy, __ATOMIC_ACQUIRE))) sched_yield();
    tw_lock_tasks();
  } else {
    copy = t->copy;
  }
  ptrdiff_t moved = copy ? copy - place : 0;
  tw_trace_more_calls(trace, TW_FRAME_OF_PLACE(place + moved), t->stack, moved);
  tw_unlock_tasks();
}

// The call used up the stack of the thread. That is an error of the task like any other, and it ends where it made the call. What C had begun stays as it is.
_Noreturn void tw_call_overflowed(void) {
  struct tw_thread *me = TW_STATE->room.thread;
  if (me->handles_fault) tw_die("internal: the handler of an overflow has not returned");
  if (me->has_tasks || me->has_output) tw_die("internal: code of the runtime ran out of stack while it had a lock");
  tw_empty_stack(TW_STATE);
  struct task *t = me->call.of;
  void *place = me->place;
  if (!back_to_task(me, false)) go_to_loop(me);
  now_on_task(t, me);
  void *never;
  tw_switch(&never, place);
  __builtin_unreachable();
}
