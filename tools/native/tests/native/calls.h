#pragma once

#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <unistd.h>

static inline int64_t process_id(void) { return getpid(); }
static inline int64_t group_id(void) { return getpgrp(); }
static inline void end_by_signal(void) { raise(SIGKILL); }
static inline void end_by_abort(void) { abort(); }
static inline void end_in_c(void) { _exit(0); }
// It has the output of the test, and waits until somebody writes to `gate`.
static inline int64_t leave_a_process(void) { return system("(read line < gate; echo late; echo $line > said) &"); }
