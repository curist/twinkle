#!/usr/bin/env python3
"""The language server, wherever a turn ends.

    tools/native/lsp_check.py [--seeds N]

A client that types without waiting: it changes a file, asks about it, cancels some of its questions, and goes on while
the server is checking. Built with -DTW_TASK_SEED, so that each seed ends turns at other checks. Each answer has to fit
the text at the time of the question, each question gets one answer, and the last diagnostics fit the last text.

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

from check import HERE, ROOT, builder, jobs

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


def talk(server, folder, seed):
    """What is wrong with a conversation, or nothing."""
    choose = random.Random(seed)
    uri = f'file://{folder}/main.tw'
    p = subprocess.Popen([server], cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env={**os.environ, 'TW_TASK_SEED': str(seed)})
    limit = threading.Timer(FAR_AWAY, p.kill)
    limit.start()
    wrong, answers, progress, published = [], {}, [], []
    last_said, begun, ended = threading.Event(), threading.Semaphore(0), threading.Semaphore(0)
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
        elif method == '$/progress':
            progress.append((message['params']['token'], message['params']['value']['kind']))
            if message['params']['value']['kind'] == 'begin':
                begun.release()
            elif message['params']['value']['kind'] == 'end':
                ended.release()
        elif method == 'textDocument/publishDiagnostics' and message['params']['uri'] == uri:
            published.append((message['params'].get('version'), message['params']['diagnostics']))
            if message['params'].get('version') == ROUNDS and is_final(message['params']['diagnostics']):
                last_said.set()

    def is_final(diagnostics):
        return len(diagnostics) == 1 and 'type mismatch' in diagnostics[0]['message']

    def read():
        try:
            messages_of(p, take)
        except (AssertionError, ValueError) as e:
            wrong.append(f'a message in pieces: {e}')
        last_said.set()
        begun.release(ROUNDS)
        ended.release(ROUNDS)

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

    is_checking = False
    send({'id': 'start', 'method': 'initialize', 'params': {'rootUri': f'file://{folder}', 'capabilities': {'window': {'workDoneProgress': True}}}},
         {'method': 'initialized', 'params': {}},
         *({'method': 'textDocument/didOpen', 'params': {'textDocument': {'uri': name, 'languageId': 'twinkle', 'version': 0, 'text': text}}}
           for name, text in [(uri, text_of(0, False)), *((f'file://{folder}/{name}', HELPER) for name in HELPERS)]))
    for n in range(1, ROUNDS + 1):
        batch = [{'method': 'textDocument/didChange', 'params': {'textDocument': {'uri': uri, 'version': n},
                                                               'contentChanges': [{'text': text_of(n, n == ROUNDS or choose.random() < 0.5)}]}}]
        is_saved = choose.random() < 0.4
        if is_saved:
            batch.append({'method': 'textDocument/didSave', 'params': {'textDocument': {'uri': uri}}})
        is_cancelled = choose.random() < 0.3
        batch.append(formatting(n, n, *([CANCELLED] if is_cancelled else [])))
        # This needs the checked file, so the server may say that it has changed.
        batch.append(question(f'symbols {n}', 'documentSymbol', n, CONTENT_MODIFIED))
        if is_cancelled:
            batch.append({'method': '$/cancelRequest', 'params': {'id': n}})
        if choose.random() < 0.5:
            send(*batch)
        else:
            for message in batch:
                send(message)
        # The check of an earlier change is over now, and must not have brought back its text.
        if is_checking and (is_saved or n == ROUNDS or choose.random() < 0.4):
            ended.acquire()
            is_checking = False
            send(formatting(f'again {n}', n))
        # Saving starts a check. So the next messages arrive while that is under way.
        if is_saved:
            begun.acquire()
            is_checking = True
    last_said.wait()
    send(question('last', 'documentSymbol', ROUNDS),
         {'id': 'end', 'method': 'shutdown'}, {'method': 'exit'})
    reader.join()
    errors = p.stderr.read().decode(errors='replace')
    code = p.wait()
    limit.cancel()
    try:
        p.stdin.close()
    except BrokenPipeError:
        pass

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
    p.add_argument('--seeds', type=int, default=60)
    p.add_argument('--server', help='a language server that is built already')
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs(4)) as pool:
        folder = os.path.realpath(folder)
        server = args.server and os.path.abspath(args.server)
        if not server:
            server = f'{folder}/server'
            subprocess.run([f'{HERE}/build.sh', SERVER, '-o', server, '-O1', '-DTW_TASK_SEED'], check=True,
                           env={**os.environ, 'TWK_BUILDS': builder(args.twk)})
        project = f'{folder}/project'
        os.mkdir(project)
        for name, text in (('twinkle.toml', ''), ('main.tw', text_of(0, False)), *((name, HELPER) for name in HELPERS)):
            with open(f'{project}/{name}', 'w') as f:
                f.write(text)
        failed = [(seed, wrong) for seed, wrong in enumerate(pool.map(lambda seed: talk(server, project, seed + 1), range(args.seeds)), 1) if wrong]
    for seed, wrong in failed[:5]:
        print(f'FAILED seed {seed}: ' + '\n  '.join(wrong[:4]))
    print(f'{len(failed)} of {args.seeds} seeds failed' if failed else f'ok     the language server with {args.seeds} seeds')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
