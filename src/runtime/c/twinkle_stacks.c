// The stacks of tasks: where they come from, and what happens when one is full.
#include "twinkle_on_thread.h"
#include "twinkle_scheduler.h"
#include "twinkle_turns.h"

#include <signal.h>
#ifdef TW_TSAN
#include <sys/syscall.h>
#endif
#include <sys/mman.h>
#include <sys/ucontext.h>
#include <unistd.h>
#undef errno
#pragma GCC poison errno // tw_errno is the way to it

// A stack is at the end of its range (TW_SPAN), with the guard before it. Behind it, a part of the range stays
// without memory: Linux may give 2 MB at once where so much fits into one piece of address space, which is far too much
// for most tasks. So stacks end in the middle between two such places, and the first half of that comes in small pages.
_Static_assert(TW_BEHIND % ((uintptr_t)2 << 20) == (uintptr_t)1 << 20, "a stack ends where a large page does");

// Ranges come in groups, since asking for one alone takes as long as for many. This is the first of a group that nobody has got yet, and in the
// bits that are 0 in such an address how many there are from it on. Whoever ends the program may have any of the locks, so there is none here.
#define GROUP 64
static uintptr_t unused_ranges;

// The start of a new range that nobody may touch yet, or 0.
static uintptr_t new_range(void) {
  uintptr_t unused = __atomic_load_n(&unused_ranges, __ATOMIC_RELAXED), next;
  do {
    next = (unused & (TW_SPAN - 1)) > 1 ? unused + TW_SPAN - 1 : 0;
  } while (unused && !__atomic_compare_exchange_n(&unused_ranges, &unused, next, true, __ATOMIC_RELAXED, __ATOMIC_RELAXED));
  if (unused) return unused & -TW_SPAN;
  // Some processors and limits leave fewer addresses than for a whole group. Then one at a time, or nothing would be left for objects and threads.
  for (uintptr_t count = GROUP; count; count = count > 1 ? 1 : 0) {
    // Of one more than wanted, the others start at a multiple of TW_SPAN. The rest goes back.
    size_t most = (count + 1) * TW_SPAN;
    char *from = mmap(0, most, PROT_NONE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE, -1, 0);
    if (from == MAP_FAILED) continue;
    tw_leave_out_of_dumps(from, most);
    char *first = (char *)(((uintptr_t)from + TW_SPAN - 1) & -TW_SPAN), *end = first + count * TW_SPAN;
    if (first > from) munmap(from, (size_t)(first - from));
    if (from + most > end) munmap(end, (size_t)(from + most - end));
    if (count == 1) return (uintptr_t)first;
    uintptr_t none = 0;
    // Two threads can ask at the same time, and one of them is late.
    if (!__atomic_compare_exchange_n(&unused_ranges, &none, (uintptr_t)first + TW_SPAN + count - 1, false, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {
      munmap(first + TW_SPAN, (count - 1) * TW_SPAN);
    }
    return (uintptr_t)first;
  }
  return 0;
}

// Null if the system has no addresses for it.
struct tw_state *tw_new_stack(void) {
  uintptr_t range = new_range();
  if (!range) return 0;
#ifdef TW_CHECK_STOPS
  static uintptr_t last;
  if (__atomic_exchange_n(&last, range, __ATOMIC_RELAXED) == range) tw_wrong("a range is given out twice");
#endif
  struct tw_state *stack = (struct tw_state *)(range + TW_SPAN - TW_BEHIND) - 1;
  return mprotect(tw_start_of_stack(stack), TW_STACK_SIZE, PROT_READ | PROT_WRITE) ? 0 : stack;
}

// A stack that was not used is full of zeros, and no function leaves so many in a row, except for large arrays.
#ifdef TW_ASAN
__attribute__((no_sanitize("address")))
#endif
bool tw_was_deep(const struct tw_state *stack) {
  // The last ones that `tw_empty_stack` gives back, or it would be done again for each task from then on.
  const uint64_t *words = (const uint64_t *)((const char *)(stack + 1) - TW_KEPT_DEPTH) - 64;
  uint64_t any = 0;
  for (int i = 0; i < 64; i++) any |= words[i];
  return any;
}

// New memory at the same addresses takes the place of the old one, or a program would hold for ever what a deep recursion once needed. The
// page tables go too.
static void empty_up_to(struct tw_state *stack, char *to) {
  char *from = tw_start_of_stack(stack);
  if (mmap(from, (size_t)(to - from), PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_NORESERVE | MAP_FIXED, -1, 0) != from) {
    tw_die("the system gives no new memory for a stack");
  }
  tw_leave_out_of_dumps(from, (size_t)(to - from));
}
void tw_empty_stack(struct tw_state *stack) { empty_up_to(stack, (char *)(stack + 1) - TW_KEPT_DEPTH); }
void tw_empty_unused_stack(struct tw_state *stack) { empty_up_to(stack, (char *)((uintptr_t)stack & -(uintptr_t)sysconf(_SC_PAGESIZE))); }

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

// A fault can be inside of the thread sanitizer. Then nothing on the way to the end of the program may need it, or that runs into the same fault, which no signal
// can end: they are held back in a handler. The sanitizer puts nothing into functions with this, and `write` and `sigaction` are its own.
#ifdef TW_TSAN
#define WITHOUT_SANITIZER __attribute__((disable_sanitizer_instrumentation))
#else
#define WITHOUT_SANITIZER
#endif

WITHOUT_SANITIZER static void end_by(int signal, const char *message, size_t length) {
#ifdef TW_TSAN
  syscall(SYS_write, 2, message, length);
  syscall(SYS_exit, 70);
#endif
  tw_write_all(2, message, length);
  // Runs into the same fault again, now without this handler.
  sigaction(signal, &(struct sigaction){.sa_handler = SIG_DFL}, 0);
}

WITHOUT_SANITIZER static void on_other_fault(int signal) {
  static const char message[] = "error: the program touched memory that it does not have\n";
  end_by(signal, message, sizeof message - 1);
}

WITHOUT_SANITIZER static void on_fault_in_program(const struct tw_thread *thread, int signal, siginfo_t *info, void *context) {
  // The handler has a stack of its own, without a state. Whom it interrupted is found from that one's stack pointer, which can be
  // in the guard already. That is in the same range.
  uintptr_t range = (uintptr_t)STACK_POINTER((ucontext_t *)context) & -TW_SPAN;
  struct tw_state *stack = (struct tw_state *)(range + TW_SPAN - TW_BEHIND) - 1;
  uintptr_t at = (uintptr_t)info->si_addr;
  // Only one thread ever does that. If it faults even then, that is all there is to say.
  static bool reports_plainly;
  if (tw_ends_program(thread) && !reports_plainly) {
    reports_plainly = true;
    // While an error is shown. Without its trace it still says something.
    continue_with(context, TW_EMPTY_STACK(stack), tw_report_plainly);
    return;
  }
  bool ran_out = at >= range && at < (uintptr_t)tw_start_of_stack(stack);
  if (ran_out && thread->call.of && (uintptr_t)thread->loop - range < TW_SPAN) {
    // In a call (twinkle_on_thread.c), so what ran out is the stack of the thread. Its task has a trace of its own.
    continue_with(context, TW_EMPTY_STACK((uintptr_t)thread->loop & -(uintptr_t)16), tw_call_overflowed);
    return;
  }
  if (ran_out && stack->task) {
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
WITHOUT_SANITIZER static struct tw_thread *thread_of_handler(void) {
  uintptr_t here = (uintptr_t)__builtin_frame_address(0);
  for (struct tw_thread *t = __atomic_load_n(&tw_threads, __ATOMIC_ACQUIRE); t; t = __atomic_load_n(&t->next, __ATOMIC_ACQUIRE)) {
    if (here - (uintptr_t)t->fault_stack < FAULT_STACK) return t;
  }
  return 0;
}
WITHOUT_SANITIZER static void on_fault(int signal, siginfo_t *info, void *context) {
  struct tw_thread *t = thread_of_handler();
  if (!t) {
    on_other_fault(signal);
  } else if (t->handles_fault) {
    // Without this, macOS would run into it again and again.
    static const char message[] = "error: internal: the handler of faults touched memory that it does not have\n";
    end_by(signal, message, sizeof message - 1);
  } else {
    t->handles_fault = 1;
    on_fault_in_program(t, signal, info, context);
    t->handles_fault = 0;
  }
}
WITHOUT_SANITIZER struct tw_thread *tw_interrupted_thread(const void *signal_context) {
  struct tw_thread *t = thread_of_handler();
  // A library of C can use a stack of its own.
  uintptr_t at = (uintptr_t)STACK_POINTER((const ucontext_t *)signal_context);
  return t && !(((uintptr_t)t->stack ^ at) & -TW_SPAN) ? t : 0;
}

void tw_handle_faults(void) {
#ifndef TW_ASAN
  struct tw_thread *me = TW_STATE->room.thread;
  if (!me->fault_stack) me->fault_stack = tw_reserve(FAULT_STACK);
  if (!me->fault_stack || sigaltstack(&(stack_t){.ss_sp = me->fault_stack, .ss_size = FAULT_STACK}, 0)) tw_die("no stack for the handler of faults");
  me->system = pthread_self();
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
