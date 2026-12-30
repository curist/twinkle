// Other programs that this one starts. Waiting for them is in twinkle_tasks.c, since other tasks go on
// in the meantime.
#pragma once

#include <stdbool.h>
#include <stdio.h>
#include <sys/types.h>

// Starts a program with an empty input, whose output goes to the two files. Both lists end with null, and `env`
// has a name and a value in turn. The error, or 0.
int tw_start_process(char *const words[], const char *folder, char *const env[], FILE *out, FILE *err, pid_t *process);

// Whether it has ended, and then its exit code, or 128 and the signal that ended it. Has to be asked until it
// has, and not again.
bool tw_process_has_ended(pid_t process, int *status);

// Something to read arrives here whenever a process ends. It says no more than that, and may be about several.
int tw_ended_processes(void);
void tw_forget_ended_processes(void);

// Until it has ended. In twinkle_tasks.c.
int tw_wait_for_process(pid_t process);
