// The limits of a test block, and how a test that reaches one says where it hangs. See docs/design/test-blocks.md, "Tests that do not end".
//
// Each test has a thread that sleeps until a limit is near, or until the process that waits for the tests asks. So nothing that the test does can keep it from that: an endless loop,
// a lock, or a call that does not come back. It ends the test itself. What it cannot end, the system does (`alarm`), and the process that waits as the last one.
#pragma once

#include "twinkle.h"

// **The limits.** There is no other way to set them: tests of ours build the runtime with others. tools/js_runtime/test_limits.mjs has the same ones for Wasm.
//
// Of processor time, with the programs that the test has started and waited for, so a busy machine does not matter.
#ifndef TW_TEST_WORK_MS
#define TW_TEST_WORK_MS 10000
#endif
// By the clock. Only for tests that wait, so a busy machine has much room.
#ifndef TW_TEST_CLOCK_MS
#define TW_TEST_CLOCK_MS 60000
#endif
// So long a test may take to say where it is.
#ifndef TW_TEST_SAYS_S
#define TW_TEST_SAYS_S 10
#endif

enum tw_why { TW_NOT_STOPPED, TW_WORKED_LONG, TW_TOOK_LONG, TW_WAS_ASKED };
// In memory that the test shares with the process that waits.
struct tw_stopped {
  enum tw_why why;
  int64_t took, worked; // microseconds
};

// Starts that thread. `has_limits` is only for blocks. When nobody has the other end of `asks` open any more, the test is asked.
void tw_watch_test(struct tw_stopped *stopped, int asks, bool has_limits);
// The clock for the limits. It stands still while the machine sleeps.
uint64_t tw_nanoseconds_awake(void);
// The first line of the report of such a test.
void tw_say_why_stopped(const struct tw_stopped *stopped, char *text, size_t size);
