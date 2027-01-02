// Other programs that this one starts. Waiting for them is in twinkle_wait.c, since other tasks go on
// in the meantime.
#pragma once

#include "twinkle_start_image.h"

#include <stdbool.h>
#include <sys/types.h>

// Starts a program with an empty input, whose output goes to the files with these two numbers. Both lists end with null, and `env`
// has a name and a value in turn. The error, or 0.
int tw_start_process(char *const words[], const char *folder, char *const env[], int out, int err, pid_t *process);
// The same for a new start of this program, which gets the memory with an image, and the folder and the variables of this process. The memory is gone after
// that, and says what has failed.
int tw_start_process_with_image(struct tw_image_memory *image, char *const words[], int out, int err, pid_t *process);

// The program at `path` takes the place of this one, with its input and output. Returns the error if it does not.
int tw_become_program(const char *path, char *const words[]);

// Whether it has ended, and then its exit code, or 128 and the signal that ended it. Has to be asked until it
// has, and not again.
bool tw_process_has_ended(pid_t process, int *status);

// Something to read arrives here whenever a process ends. It says no more than that, and may be about several.
int tw_ended_processes(void);
void tw_forget_ended_processes(void);

// Until it has ended. In twinkle_wait.c.
int tw_wait_for_process(pid_t process);
