// The stacks of tasks: where they come from, and what happens when one is full.
#define _GNU_SOURCE // for the names of the registers in the context of a signal
#include "twinkle_scheduler.h"
#include "twinkle_turns.h"

#include <signal.h>
#include <sys/mman.h>
#include <sys/ucontext.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

// A stack is at the end of its range (TW_SPAN), with the guard before it. Behind it, a part of the range stays
// without memory: Linux may give 2 MB at once where so much fits into one piece of address space, which is far too much
// for most tasks. So stacks end in the middle between two such places, and the first half of that comes in small pages.
_Static_assert(TW_BEHIND % ((uintptr_t)2 << 20) == (uintptr_t)1 << 20, "a stack ends where a large page does");
// So many are kept for the next tasks, if no call went deeper than this. Others go back to the system, with the
// memory that they used, or a program would hold for ever what a deep recursion once needed.
#define KEPT_DEPTH ((size_t)256 << 10)

// Null if the system has no addresses for it.
struct tw_state *tw_new_stack(void) {
  // Only a hint. Two threads that ask at the same time get two pieces, wherever they are.
  static char *last_range;
  // Of so many addresses, some TW_SPAN start at a multiple of it. The others go back.
  size_t most = 2 * TW_SPAN;
  char *from = mmap(0, most, PROT_NONE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
  if (from == MAP_FAILED) return 0;
  char *range = (char *)(((uintptr_t)from + TW_SPAN - 1) & -TW_SPAN), *end = from + most;
  // If both halves would do: some systems go up and others go down, and there should be no hole between two stacks, which
  // nobody could use. Then the parts of both that cannot be touched are also only one piece for the system.
  if (range == from && end == __atomic_load_n(&last_range, __ATOMIC_RELAXED)) range += TW_SPAN;
  if (range > from && munmap(from, (size_t)(range - from))) return 0;
  if (end > range + TW_SPAN && munmap(range + TW_SPAN, (size_t)(end - range - TW_SPAN))) return 0;
  __atomic_store_n(&last_range, range, __ATOMIC_RELAXED);
  struct tw_state *stack = (struct tw_state *)(range + TW_SPAN - TW_BEHIND) - 1;
  return mprotect(tw_start_of_stack(stack), TW_STACK_SIZE, PROT_READ | PROT_WRITE) ? 0 : stack;
}

struct tw_state *tw_stack_from_system(void) {
  struct tw_state *stack = tw_new_stack();
  if (stack) return stack;
  tw_lock_tasks();
  uint32_t count = tw_tasks.count;
  tw_unlock_tasks();
  char message[160];
  snprintf(message, sizeof message, "the system gives no address space for the stack of another task (%u wait)", count);
  tw_die(count ? message : "no address space for the stack");
}

// A stack that was not used is full of zeros, and no function leaves so many in a row, except for large arrays.
#ifdef TW_ASAN
__attribute__((no_sanitize("address")))
#endif
bool tw_was_deep(const struct tw_state *stack) {
  const uint64_t *words = (const uint64_t *)((const char *)(stack + 1) - KEPT_DEPTH);
  uint64_t any = 0;
  for (int i = 0; i < 64; i++) any |= words[i];
  return any;
}

void tw_drop_stack(struct tw_state *stack) {
  tw_forget_stack();
  munmap((void *)((uintptr_t)stack & -TW_SPAN), TW_SPAN);
}

// ── Overflows ─────────────────────────────────────────────────────────────────────────────

#define FAULT_STACK ((size_t)64 << 10)

// The handler left the trace at the start of the stack.
static _Noreturn void overflowed(void) {
  // The system would not report the next fault, and the program would hang there.
  if (TW_STATE->room.thread->handles_fault) tw_die("internal: the handler of an overflow has not returned");
  // Code of ours asks for enough room before it takes one. Without this, all tasks would wait for the lock of one that has ended.
  if (TW_STATE->room.thread->has_tasks || TW_STATE->room.thread->has_output) tw_die("internal: code of the runtime ran out of stack while it had a lock");
  tw_fail_with("stack overflow", strlen("stack overflow"), (const struct tw_trace *)tw_start_of_stack(TW_STATE));
}

// The function that a signal interrupted does not go on. When the handler returns, `f` runs with another
// stack pointer. No call does this, and each system has its own names for these registers.
#if defined(__APPLE__) && defined(__aarch64__)
#define STACK_POINTER(context) (context)->uc_mcontext->__ss.__sp
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext->__ss.__pc
#elif defined(__APPLE__)
#define STACK_POINTER(context) (context)->uc_mcontext->__ss.__rsp
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext->__ss.__rip
#elif defined(__aarch64__)
#define STACK_POINTER(context) (context)->uc_mcontext.sp
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext.pc
#else
#define STACK_POINTER(context) (context)->uc_mcontext.gregs[REG_RSP]
#define NEXT_INSTRUCTION(context) (context)->uc_mcontext.gregs[REG_RIP]
#endif
static void continue_with(ucontext_t *context, uintptr_t stack_pointer, void (*f)(void)) {
  STACK_POINTER(context) = stack_pointer;
  NEXT_INSTRUCTION(context) = (uintptr_t)f;
}

static void end_by(int signal, const char *message, size_t length) {
  if (write(2, message, length) < 0) {}
  // Runs into the same fault again, now without this handler.
  sigaction(signal, &(struct sigaction){.sa_handler = SIG_DFL}, 0);
}

static void on_other_fault(int signal) {
  static const char message[] = "error: the program touched memory that it does not have\n";
  end_by(signal, message, sizeof message - 1);
}

static void on_fault_in_program(const struct tw_thread *thread, int signal, siginfo_t *info, void *context) {
  // The handler has a stack of its own, without a state. Whom it interrupted is found from that one's stack pointer, which can be
  // in the guard already. That is in the same range.
  uintptr_t range = (uintptr_t)STACK_POINTER((ucontext_t *)context) & -TW_SPAN;
  struct tw_state *stack = (struct tw_state *)(range + TW_SPAN - TW_BEHIND) - 1;
  uintptr_t at = (uintptr_t)info->si_addr;
  if (tw_ends_program(thread)) {
    // While an error is shown. Without its trace it still says something.
    continue_with(context, TW_EMPTY_STACK(stack), tw_report_plainly);
    return;
  }
  if (at >= range && at < (uintptr_t)tw_start_of_stack(stack) && stack->task) {
    // An overflow is an error of the task like any other, but this handler can do very little. It has to return:
    // macOS takes whoever leaves in another way to be still in the handler, and ends the program at the
    // next overflow. The stack is empty from now on, since nothing on it runs any more.
    // The trace goes where it ran out, which nobody reaches again so soon.
    struct tw_trace trace;
    tw_trace_overflow(&trace, context, stack);
    memcpy(tw_start_of_stack(stack), &trace, sizeof trace);
    continue_with(context, TW_EMPTY_STACK(stack), overflowed);
    return;
  }
  on_other_fault(signal);
}

// Each thread of the program has its handler on another stack. So this one shows which thread it is. Others, which a C library has
// started, do not run on stacks of ours, and nothing leads from them to a state.
static void on_fault(int signal, siginfo_t *info, void *context) {
  uintptr_t here = (uintptr_t)__builtin_frame_address(0);
  for (struct tw_thread *t = __atomic_load_n(&tw_threads, __ATOMIC_ACQUIRE); t; t = __atomic_load_n(&t->next, __ATOMIC_ACQUIRE)) {
    if (here - (uintptr_t)t->fault_stack >= FAULT_STACK) continue;
    if (t->handles_fault) {
      // Without this, macOS would run into it again and again.
      static const char message[] = "error: internal: the handler of faults touched memory that it does not have\n";
      end_by(signal, message, sizeof message - 1);
      return;
    }
    t->handles_fault = 1;
    on_fault_in_program(t, signal, info, context);
    t->handles_fault = 0;
    return;
  }
  on_other_fault(signal);
}

void tw_handle_faults(void) {
#ifndef TW_ASAN
  struct tw_thread *me = TW_STATE->room.thread;
  if (!me->fault_stack) me->fault_stack = tw_reserve(FAULT_STACK);
  if (!me->fault_stack || sigaltstack(&(stack_t){.ss_sp = me->fault_stack, .ss_size = FAULT_STACK}, 0)) tw_die("no stack for the handler of faults");
  struct sigaction action = {.sa_sigaction = on_fault, .sa_flags = SA_SIGINFO | SA_ONSTACK | SA_NODEFER};
  sigaction(SIGSEGV, &action, 0);
  sigaction(SIGBUS, &action, 0);
#endif
}

// ── Another stack for the end ─────────────────────────────────────────────────────────────

static void start_last_function(void) {
#ifdef TW_ASAN
  __sanitizer_finish_switch_fiber(0, 0, 0);
#endif
  TW_STATE->room.thread->last_function();
}

_Noreturn void tw_run_on_new_stack(void (*f)(void)) {
  TW_STATE->room.thread->last_function = f;
  // Whoever ends the program may have any of the locks, so this takes none.
  struct tw_state *stack = tw_new_stack();
  if (!stack) tw_report_plainly();
  tw_take_along(TW_STATE, stack);
#ifdef TW_ASAN
  __sanitizer_start_switch_fiber(0, tw_start_of_stack(stack), TW_STACK_SIZE);
#endif
  void *here;
  tw_switch(&here, tw_new_place((char *)stack, start_last_function));
  __builtin_unreachable();
}
