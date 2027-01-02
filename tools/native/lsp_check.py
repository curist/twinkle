#!/usr/bin/env python3
"""The language server, wherever a turn ends.

    tools/native/lsp_check.py [--seeds N]

A client that types without waiting: it changes a file, asks about it, cancels some of its questions, and goes on while
the server is checking. Built with -DTW_TASK_SEED, so that each seed ends turns at other checks. Each answer has to fit
the text at the time of the question, each question gets one answer, and the last diagnostics fit the last text.

Another client has files that change on disk, and tells the server of them. That one also talks to the server on Node.

Needs about 100 s of processor time, most of it to build the server.
"""
import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from check import HERE, ON_NODE, ROOT, jobs, natively

# A server that says nothing for so long has failed.
FAR_AWAY = 600
SERVER = f'{ROOT}/boot/tests/language_server.tw'
ROUNDS = 24
# With many open files, the server has something to do between reading and writing its state.
HELPERS = ['helper.tw', *(f'helper_{k}.tw' for k in range(30))]
HELPER = 'pub fn one(n: Int) Int {\n  n + 1\n}\n'
# Codes of the protocol.
CANCELLED = -32800
CONTENT_MODIFIED = -32801


def frame(message):
    text = json.dumps({'jsonrpc': '2.0', **message}).encode()
    return b'Content-Length: %d\r\n\r\n' % len(text) + text


def text_of(n, is_wrong):
    """The text after change `n`: a function with its number, an error or none, and something to format."""
    argument = f'"{n}"' if is_wrong else n
    others = ''.join(f'\nfn other_{k}(n: Int) Int {{\n  helper.one(n + {n}) * {k}\n}}\n' for k in range(40))
    return f'use helper\n\npub fn number_{n}() Int {{\n  helper.one( {argument} )\n}}\n{others}'


def messages_of(p, take):
    """Gives each message of the server to `take`, until the output ends."""
    while line := p.stdout.readline():
        name, value = line.split(b':')
        assert name == b'Content-Length', line
        assert p.stdout.readline() == b'\r\n'
        take(json.loads(p.stdout.read(int(value))))


def changed_on_disk(folder, *names):
    return {'method': 'workspace/didChangeWatchedFiles',
            'params': {'changes': [{'uri': f'file://{folder}/{name}', 'type': 2} for name in names]}}


def stop(p):
    """Ends a server that is still there. Closing its input is enough to end the language server, also in a container,
    where killing its client does not end the process that it started."""
    try:
        p.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()


def with_files_that_change(command, folder, files_in_target):
    """What is wrong with a server, or nothing, when files change that the client does not have open.

    When the server runs in another system, the files are written there too: a file written on the host can
    take a moment to look different there, and the server reads it before the end of its pause.
    """
    uri = f'file://{folder}/main.tw'
    text = 'use lib\n\nx: Int = lib.twice(4)\n'

    def write(name, text):
        path = f'{folder}/{name}'
        if files_in_target:
            subprocess.run(natively(['sh', '-c', 'cat > "$1"', 'sh', path]), input=text.encode(), check=True)
        else:
            with open(path, 'w') as f:
                f.write(text)

    def remove(name):
        path = f'{folder}/{name}'
        if files_in_target:
            subprocess.run(natively(['rm', '-f', path]), check=True)
        else:
            os.remove(path)

    write('twinkle.toml', '')
    write('main.tw', text)
    write('lib.tw', 'pub fn twice(n: Int) Int { n * 2 }\n')
    # What becomes of `lib.tw`, and what `main.tw` then shows. That is always something else than before, so the server has
    # to send it.
    steps = [
        ('pub fn twice(n: Int) String { "" }\n', 'type mismatch'),
        ('pub fn double(n: Int) Int { n * 2 }\n', 'twice'),
        (None, 'lib'),
        # The error is in that file, and `main.tw` says so.
        ('pub fn twice(n: Int) Int { "" }\n', '`lib` has an error'),
        ('pub fn twice(n: Int) Int { n * 2 }\n', None),
    ]
    with subprocess.Popen(command, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        limit = threading.Timer(FAR_AWAY, lambda: stop(p))
        limit.start()

        def send(**message):
            p.stdin.write(frame(message))
            p.stdin.flush()

        def received():
            while line := p.stdout.readline():
                p.stdout.readline()
                yield json.loads(p.stdout.read(int(line.split(b':')[1])))

        messages = received()

        def next_of(method):
            for message in messages:
                if message.get('method') == method:
                    return message
            raise EOFError(f'the server ends without {method}')

        def diagnostics(name='main.tw'):
            while True:
                found = next_of('textDocument/publishDiagnostics')['params']
                if found['uri'] == f'file://{folder}/{name}':
                    return [d['message'] for d in found['diagnostics']]

        def write_without_a_pause(is_enough):
            while not is_enough.wait(0.01):
                send(**changed_on_disk(folder, 'a.tw'))

        try:
            send(id=1, method='initialize', params={'capabilities': {'workspace': {'didChangeWatchedFiles': {'dynamicRegistration': True}}}})
            send(method='initialized', params={})
            asked = next_of('client/registerCapability')
            send(id=asked['id'], error={'code': -32601, 'message': 'not today'})
            if 'not today' not in next_of('window/logMessage')['params']['message']:
                return 'the error of the client is not told'
            send(method='textDocument/didOpen', params={'textDocument': {'uri': uri, 'languageId': 'twinkle', 'version': 1, 'text': text}})
            if found := diagnostics():
                return f'at the start: {found}'
            for content, expected in steps:
                if content is None:
                    remove('lib.tw')
                else:
                    write('lib.tw', content)
                # As several messages, each about another file too.
                for name in ('a.tw', 'b.tw', 'c.tw'):
                    send(**changed_on_disk(folder, 'lib.tw', name))
                found = diagnostics()
                if len(found) != (expected is not None) or expected and expected not in found[0]:
                    return f'with lib.tw as {content!r}: {found}'
                if expected and 'has an error' in expected:
                    if 'type mismatch' not in str(found := diagnostics('lib.tw')):
                        return f'for lib.tw, which has an error: {found}'
            # The check has to come all the same.
            write('lib.tw', steps[0][0])
            is_enough = threading.Event()
            writer = threading.Thread(target=write_without_a_pause, args=(is_enough,))
            writer.start()
            try:
                if steps[0][1] not in str(found := diagnostics()):
                    return f'while files change without a pause: {found}'
            finally:
                is_enough.set()
                writer.join()
            send(id=2, method='shutdown')
            send(method='exit')
            if more := [message for message in messages if 'method' in message]:
                return f'more than one check for a change: {more}'
            return None
        except (EOFError, BrokenPipeError) as e:
            return f'{e or "the server has ended"}'
        finally:
            limit.cancel()
            stop(p)


def talk(server, folder, seed):
    """What is wrong with a conversation, or nothing."""
    choose = random.Random(seed)
    uri = f'file://{folder}/main.tw'
    p = subprocess.Popen(natively([server]), cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env={**os.environ, 'TW_TASK_SEED': str(seed)})
    limit = threading.Timer(FAR_AWAY, lambda: stop(p))
    limit.start()
    wrong, answers, progress, published = [], {}, [], []
    # Released at each answer, and when there will be no more.
    said, has_ended = threading.Semaphore(0), threading.Event()
    # By the number of a question: the function that the answer has to name, and the codes of errors that are right.
    asked = {}

    def judge(id, answer):
        name, allowed = asked[id]
        if answer['error']['code'] not in allowed if 'error' in answer else name not in json.dumps(answer['result']):
            wrong.append(f'the answer to {id} is {answer.get("error", answer.get("result"))}')
            # What it does from here on does not matter.
            p.kill()

    def take(message):
        method = message.get('method')
        if method is None:
            if message['id'] in answers:
                wrong.append(f'two answers to {message["id"]}')
            answers[message['id']] = message
            if message['id'] in asked:
                judge(message['id'], message)
            said.release()
        elif method == '$/progress':
            progress.append((message['params']['token'], message['params']['value']['kind']))
        elif method == 'textDocument/publishDiagnostics' and message['params']['uri'] == uri:
            published.append((message['params'].get('version'), message['params']['diagnostics']))

    def is_final(diagnostics):
        return len(diagnostics) == 1 and 'type mismatch' in diagnostics[0]['message']

    def read():
        try:
            messages_of(p, take)
        except (AssertionError, ValueError) as e:
            wrong.append(f'a message in pieces: {e}')
        has_ended.set()
        said.release()

    reader = threading.Thread(target=read)
    reader.start()

    def send(*messages):
        try:
            p.stdin.write(b''.join(map(frame, messages)))
            p.stdin.flush()
        except BrokenPipeError:
            pass

    def question(id, method, n, *allowed, **params):
        asked[id] = f'number_{n}', allowed
        return {'id': id, 'method': f'textDocument/{method}', 'params': {'textDocument': {'uri': uri}, **params}}

    def formatting(id, n, *allowed):
        return question(id, 'formatting', n, *allowed, options={'tabSize': 2, 'insertSpaces': True})

    # The client only waits for answers to questions that the server can always answer at once. So what the server
    # forgets shows as a wrong answer, and not as silence.
    def wait_for(id):
        while id not in answers and not has_ended.is_set():
            said.acquire()

    send({'id': 'start', 'method': 'initialize', 'params': {'rootUri': f'file://{folder}', 'capabilities': {'window': {'workDoneProgress': True}}}},
         {'method': 'initialized', 'params': {}},
         *({'method': 'textDocument/didOpen', 'params': {'textDocument': {'uri': name, 'languageId': 'twinkle', 'version': 0, 'text': text}}}
           for name, text in [(uri, text_of(0, False)), *((f'file://{folder}/{name}', HELPER) for name in HELPERS)]))
    for n in range(1, ROUNDS + 1):
        batch = [{'method': 'textDocument/didChange', 'params': {'textDocument': {'uri': uri, 'version': n},
                                                               'contentChanges': [{'text': text_of(n, n == ROUNDS or choose.random() < 0.5)}]}}]
        is_saved = n == ROUNDS or choose.random() < 0.4
        if is_saved:
            batch.append({'method': 'textDocument/didSave', 'params': {'textDocument': {'uri': uri}}})
        is_cancelled = choose.random() < 0.3
        batch.append(formatting(n, n, *([CANCELLED] if is_cancelled else [])))
        # This needs the checked file, so the server may say that it has changed.
        batch.append(question(f'symbols {n}', 'documentSymbol', n, CONTENT_MODIFIED))
        if is_cancelled:
            batch.append({'method': '$/cancelRequest', 'params': {'id': n}})
        # About a file that is not open. Nothing is different there, but the server has to look. It waits a moment before that,
        # so at the end this comes before the file is saved, or the input would end first.
        if choose.random() < 0.5:
            batch.insert(0 if n == ROUNDS else choose.randrange(len(batch)), changed_on_disk(folder, 'closed.tw'))
        if choose.random() < 0.5:
            send(*batch)
        else:
            for message in batch:
                send(message)
        # Checks begin, are outdated, and end meanwhile, and none may bring back an older text.
        for k in range(choose.randrange(12)):
            send(formatting(f'again {n}, {k}', n))
            wait_for(f'again {n}, {k}')
    # The last change is saved, so its check is due, and the server does that before it ends.
    try:
        p.stdin.close()
    except BrokenPipeError:
        pass
    reader.join()
    errors = p.stderr.read().decode(errors='replace')
    code = p.wait()
    limit.cancel()
    if wrong:
        return wrong

    if code or errors:
        wrong.append(f'ends with {code}: {errors[-600:]}')
    missing = [id for id in asked if id not in answers]
    if missing:
        wrong.append(f'no answer to {missing}')
    if not published or published[-1][0] != ROUNDS or not is_final(published[-1][1]):
        wrong.append(f'the last diagnostics are {published[-1:]}')
    tokens = [token for token, kind in progress if kind == 'begin']
    if len(set(tokens)) != len(tokens) or sorted(tokens) != sorted(token for token, kind in progress if kind == 'end'):
        wrong.append(f'progress that does not begin and end once: {progress}')
    return wrong


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--twk', default=os.environ.get('TWK', f'{ROOT}/target/twk'))
    p.add_argument('--seeds', type=int, default=120)
    p.add_argument('--server', help='a language server that is built already')
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        folder = os.path.realpath(folder)
        server = args.server and os.path.abspath(args.server)
        if not server:
            server = f'{folder}/server'
            subprocess.run([f'{HERE}/build.sh', SERVER, '-o', server, '-O1', '-DTW_TASK_SEED'], check=True,
                           env={**os.environ, 'TWK': args.twk})
        project = f'{folder}/project'
        os.mkdir(project)
        for name, text in (('twinkle.toml', ''), ('main.tw', text_of(0, False)), *((name, HELPER) for name in HELPERS)):
            with open(f'{project}/{name}', 'w') as f:
                f.write(text)
        failed = [(seed, wrong) for seed, wrong in enumerate(pool.map(lambda seed: talk(server, project, seed + 1), range(args.seeds)), 1) if wrong]
        told = {}
        for name, command in (('native', natively([server])), ('on Node', [ON_NODE, 'lsp'])):
            place = f'{folder}/files of {name}'.replace(' ', '_')
            os.mkdir(place)
            told[name] = with_files_that_change(command, place, name == 'native' and bool(os.environ.get('NATIVE_RUN')))
    for name, wrong in told.items():
        if wrong:
            print(f'FAILED {name}, files that change on disk: {wrong}')
    for seed, wrong in failed[:5]:
        print(f'FAILED seed {seed}: ' + '\n  '.join(wrong[:4]))
    print(f'{len(failed)} of {args.seeds} seeds failed' if failed else f'ok     the language server with {args.seeds} seeds')
    return 1 if failed or any(told.values()) else 0


if __name__ == '__main__':
    sys.exit(main())
