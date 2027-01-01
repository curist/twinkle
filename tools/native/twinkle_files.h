// New files, sockets and pipes, which no program gets that this one starts.
//
// A program that starts gets all files that are open and not marked. POSIX can open a file that is marked from the start, but a socket or a
// pipe is there first and marked afterwards. In between another thread could start a program. So one lock is for both: making and
// marking such a file, and starting a program. Whoever waits for the lock is outside, and nobody who has it waits for anything
// but the start of a program.
//
// All of these are for a thread without the lock of the scheduler, and give -1 with an error.
#pragma once

#include "twinkle.h"

int tw_new_socket(int family, int type, int protocol, int *error);
// The next one that waits there. `listener` must be one that does not block.
int tw_new_connection(int listener, int *error);
// Two of them. False with an error.
bool tw_new_pipe(int ends[2], int *error);
// For what is only needed while this program runs. It has no name any more, so nobody has to remove it.
int tw_new_file_without_name(int *error);

// Around the start of a program, outside.
void tw_lock_new_files(void);
void tw_unlock_new_files(void);
