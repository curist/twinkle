#!/usr/bin/env python3
"""That a program without tasks starts no thread.

    tools/native/no_threads_check.py

Whoever forks a program relies on it, since only the thread that forks goes on in the new process. The runtime here has another `pthread_create`, which ends the program with a
message. One exception is not in the program: a name of a computer that is looked up needs a thread, since the system has no call for it that can be given up.
A program with tasks shows that the message comes. Needs a few seconds of processor time.
"""
import subprocess
import sys
import tempfile

from check import HERE, change_file, copy_of_runtime, natively, outcome

# As programs are built, but with a certain number of threads. A build whose tasks have a certain order has no others anyway.
OPTIONS = ['-O2', '-DTW_THREADS=4']
SAYS = 'a thread is started'
INSTEAD = f"""
#undef pthread_create
int tw_no_thread(pthread_t *thread, const pthread_attr_t *how, void *(*f)(void *), void *data) {{
  static const char says[] = "error: {SAYS}\\n";
  if (write(2, says, sizeof says - 1) < 0) {{}}
  _exit(71);
}}
"""
# 0 to 199999 as text, then what the program reads and hears.
WANTED = b'begin\n1088890\ntext\nfrom a program\n\n[104, 101, 108, 108, 111]\nend\n'
TASK = 'println("${Task.spawn(fn() { 1 }).await()}")\n'


def main():
    failed = 0

    def report(name, got, wanted):
        nonlocal failed
        failed += got != wanted
        print(f'{"ok" if got == wanted else "FAILED":7}{name}' + ('' if got == wanted else f': {got}, wanted {wanted}'), flush=True)

    with tempfile.TemporaryDirectory() as folder:
        def build(name, source, *change):
            here = f'{folder}/{name}'
            if problem := copy_of_runtime(here):
                raise RuntimeError(problem)
            if change and (problem := change_file(here, *change)):
                raise RuntimeError(problem)
            with open(f'{here}/twinkle_threads.c', 'a') as f:
                f.write(INSTEAD)
            subprocess.run([f'{here}/build.sh', source, '-o', f'{here}/program', *OPTIONS, '-Dpthread_create=tw_no_thread'], check=True, stdout=subprocess.DEVNULL)
            return [f'{here}/program']

        def end_of(program, *arguments):
            printed, error, code = outcome(natively([*program, *arguments]))
            return printed, error, code

        program = f'{HERE}/system/no_threads.tw'
        with open(f'{folder}/task.tw', 'w') as f:
            f.write(TASK)
        report('a program without tasks', end_of(build('without', program), f'{folder}/new'), (WANTED, None, 0))
        lines = b'first\nsecond\nthird\n' + b'fourth\n' * 20000 + b'fifth\n'
        report('a program without tasks that calls C', end_of(build('calls', f'{HERE}/calls/prints/main.tw'), 'in order'), (lines, None, 0))
        report('a program with a task is noticed', end_of(build('with', f'{folder}/task.tw'))[1:], (SAYS, 71))
        early = 'twinkle_loop.c', r'\n  tw_prepare_turns\(\);', '\n  tw_prepare_turns();\n  tw_watch_turns();'
        report('mistake noticed: somebody looks after turns from the start', end_of(build('early', program, *early), f'{folder}/early'), (b'', SAYS, 71))
    print(f'{failed} failed')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
