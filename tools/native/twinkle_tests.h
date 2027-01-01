// Programs that `twk test` builds, and how `twk` talks to them. The design is in docs/design/test-blocks.md, "Native tests".
//
// `tw_main` begins such a program with `tw_begin_as_test`, if `start` in `struct tw_program` says so. It makes the values of its modules as any program does, until it reaches outside of its own memory for
// the first time. There it splits, once for each test, and that process waits for the tests. Each of them goes on where the program was.
//
// Its input is a connection to `twk`, to which it writes a `struct tw_result` for each test that has ended, in any order, with the texts behind it. If the
// other end closes, nobody wants to know any more, and the tests that run are ended.
#pragma once

#include "twinkle.h"
#include "twinkle_start_image.h"

// ── For the program ───────────────────────────────────────────────────────────────────────

// How many tests run at the same time, and share what one program may use. 1 for any other program.
extern uint32_t tw_tests_at_once;
bool tw_is_test(void);
// The number of the test block, or -1 for a whole program.
int64_t tw_chosen_test(void);
// The numbers of a test program, and a text about the times of its tests. False if nobody wants them.
bool tw_test_tells(int64_t passed, int64_t failed, int64_t left_out, const char *times, size_t size);

// What a test has to say about its end. All of these do nothing in other programs.
//
// All that the program does is done. No other way to end is one of a test that is right.
void tw_test_reaches_end(void);
// Before the first module.
void tw_begin_as_test(void);
// For `proc.exit`. Does not return if that is a mistake.
void tw_check_exit_of_test(int64_t code);
// What is printed from now on tells why the program ends. For who ends it, when all else was printed.
void tw_test_report_begins(void);

// ── For `twk` ─────────────────────────────────────────────────────────────────────────────

struct tw_result {
  int64_t test; // -1 for a test program
  // It was ended because it took too long, or because somebody interrupted all while it was running. Then the report says where it was.
  int32_t was_stopped, was_interrupted;
  // 0 only for a test that is right.
  int32_t code;
  int32_t has_counts;
  int64_t counts[3];
  // Microseconds from its start to its end, and those in which it worked, with the processes that it has waited for.
  int64_t took, worked;
  // The bytes of the texts behind this: what a test block printed, or what a test program says about times, and the report of a failure.
  uint64_t printed, report;
};

// Starts such a program, and gives the error of the system, or 0. Only one can run at a time. Whoever interrupts `twk` meanwhile interrupts the tests.
int tw_start_tests(const char *program, char *const words[]);
// The same with this program in another process, which gets the image. Either way the memory is gone here. What did not work is in it.
int tw_start_tests_from_memory(struct tw_image_memory *image, char *const words[]);
// The next result with its texts one behind the other, freed by the caller. False if there is no more, and then `code` is how the program has ended.
bool tw_next_result(struct tw_result *result, char **texts, int *code);
