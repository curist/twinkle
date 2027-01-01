#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how the language server takes files that change on disk.

    python3 tools/changed_files_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of the compiler. One of the suites below has to fail with it. NAME chooses the mistakes whose
name contains it. See `compiler_mistakes.py`.
"""
import sys

sys.dont_write_bytecode = True
import compiler_mistakes

SERVER = 'lib/lsp/server_core.tw'
CAPABILITIES = 'lib/lsp/client_capabilities.tw'
DISK = 'lib/source/disk.tw'
FILES = 'compiler/query/files.tw'

SUITES = ['lsp_changed_files', 'disk']

# Name, file, the text to change, and what it becomes.
MISTAKES = [
    ('the message is ignored', SERVER,
     '"workspace/didChangeWatchedFiles" => state.handle_changed_files(note)', '"workspace/didChangeWatchedFiles" => .{ state, outgoing: [] }'),
    ('open files count as changed', SERVER,
     'open.is_empty() or changed.all(fn(uri) { open.contains(path_of_uri(uri)) })', 'open.is_empty() or changed.is_empty()'),
    ('one open file hides the others', SERVER,
     'changed.all(fn(uri) { open', 'changed.any(fn(uri) { open'),
    ('the check runs though nothing is open', SERVER,
     'open.is_empty() or changed.all', 'changed.all'),
    ('a URI is compared as it is written', SERVER,
     'open.contains(path_of_uri(uri))', 'open.contains(uri.slice(7, uri.len()))'),
    ('the text on disk wins', FILES,
     '  case reader.overlay.documents[id.path] {\n    .Some(doc) => .Ok(',
     '  case reader.overlay.documents[id.path].filter(fn(_) { files.read(id.path).is_err() }) {\n    .Some(doc) => .Ok('),
    ('there is no time for more messages', SERVER,
     'state.diagnostics_deadline_ms = time.now() + files_pause_ms', 'state.diagnostics_deadline_ms = time.now()'),
    ('the files take the place of an edit', SERVER,
     'if state.diagnostics_pending and state.diagnostics_tier.is_parse() {\n    state.diagnostics_tier', 'if false {\n    state.diagnostics_tier'),
    ('an edit takes the place of the files', SERVER,
     '(true, .Full, .Parse) => .ParseFirst', '(true, .Full, .Parse) => .Parse'),
    ('a syntax error keeps the errors of the files back', SERVER,
     'state.publish_parse_diagnostics(true)', 'state.publish_parse_diagnostics(false)'),
    ('a syntax error has the types checked each time', SERVER,
     'state.publish_parse_diagnostics(false)', 'state.publish_parse_diagnostics(true)'),
    ('a check that runs is not outdated', SERVER,
     '''  state = .mark_diagnostics_pending(.Full, .None).state
  state.diagnostics_deadline_ms = time.now() + files_pause_ms''',
     '''  before := state.diagnostics_round
  state = .mark_diagnostics_pending(.Full, .None).state
  state.diagnostics_round = before
  state.diagnostics_deadline_ms = time.now() + files_pause_ms'''),
    ('a search does not look at the disk', SERVER,
     'state.full_dirty or !state.query_cache.disk.is_current()', 'state.full_dirty'),
    ('a rename does not look at the disk', SERVER,
     'if state.is_outdated() {\n    .None', 'if state.full_dirty {\n    .None'),
    ('references do not look at the disk', SERVER,
     'if state.is_outdated() {\n    state = .with_checked_workspace()', 'if false {\n    state = .with_checked_workspace()'),
    ('a search takes the errors from the client', SERVER,
     '  state.last_published = published\n', ''),
    ('a deleted file is not missed', DISK,
     'known.hash == found.hash,\n        _ => false', 'known.hash == found.hash,\n        _ => true'),
    ('a changed file is not noticed', DISK,
     'known.hash == found.hash', 'known.hash == found.hash or true'),
    ('all clients are asked', SERVER,
     'if state.client.watches_files {', 'if true {'),
    ('no client is asked', CAPABILITIES,
     '["workspace", "didChangeWatchedFiles", "dynamicRegistration"]', '["workspace", "didChangeWatchedFiles"]'),
    ('the project file is not watched', SERVER,
     '["**/*.tw", "**/twinkle.toml"]', '["**/*.tw"]'),
    ('an error of the client is not told', SERVER,
     'outgoing: watch_files_answer(response)', 'outgoing: []'),
    ('each error of the client is about the files', SERVER,
     'if id == watch_files_id {', 'if id != "" {'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
