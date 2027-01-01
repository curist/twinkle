#!/usr/bin/env python3
"""Checks that the tests notice mistakes in how the language server takes files that change on disk, and in what it says of errors in
files that are not open.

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
ANALYZE = 'compiler/query/analyze.tw'

SUITES = ['lsp_changed_files', 'lsp_errors_elsewhere', 'disk']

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
     'quiet := now + files_pause_ms', 'quiet := now'),
    ('there is no end to the wait', SERVER,
     'if state.diagnostics_pending and now >= state.diagnostics_latest_ms {', 'if false {'),
    ('each message moves the end of the wait', SERVER,
     'if !state.diagnostics_pending {\n    state.diagnostics_latest_ms', 'if true {\n    state.diagnostics_latest_ms'),
    ('a change during the last check is lost', SERVER,
     'if checked.files_told != state.files_told {', 'if false {'),
    ('each check is followed by another', SERVER,
     'if checked.files_told != state.files_told {', 'if true {'),
    ('late files do not count for somebody who types', SERVER,
     'if is_typing {\n    state.diagnostics_tier = .ParseFirst', 'if is_typing and now < state.diagnostics_latest_ms {\n    state.diagnostics_tier = .ParseFirst'),
    ('the files take the place of an edit', SERVER,
     'is_typing := state.diagnostics_pending and state.diagnostics_tier.is_parse()', 'is_typing := false'),
    ('an edit takes the place of the files', SERVER,
     '(true, .Full, .Parse) => .ParseFirst', '(true, .Full, .Parse) => .Parse'),
    ('a syntax error keeps the errors of the files back', SERVER,
     'state.publish_parse_diagnostics(true)', 'state.publish_parse_diagnostics(false)'),
    ('a syntax error has the types checked each time', SERVER,
     'state.publish_parse_diagnostics(false)', 'state.publish_parse_diagnostics(true)'),
    ('a check that runs is not outdated', SERVER,
     '''  state = .mark_diagnostics_pending(.Full, .None).state
  quiet := now''',
     '''  before := state.diagnostics_round
  state = .mark_diagnostics_pending(.Full, .None).state
  state.diagnostics_round = before
  quiet := now'''),
    ('a search does not look at the disk', SERVER,
     '  state.query_cache.disk = try state.query_cache.disk.still_current()\n', ''),
    ('a rename does not look at the disk', SERVER,
     'case state.still_current() {', 'case Option.Some(state).filter(fn(s) { !s.full_dirty }) {'),
    ('references do not look at the disk', SERVER,
     '  state = .still_current().unwrap_or_else(fn() { state.with_checked_workspace() })\n', ''),
    ('a search takes the errors from the client', SERVER,
     '  state.last_published = published\n', ''),
    ('a deleted file is not missed', DISK,
     'try disk.look_again(path, file).ok()', 'disk.look_again(path, file).unwrap_or(file)'),
    ('a changed file is not noticed', DISK,
     'found.hash != file.hash', 'false'),
    ('what a look at the files has learned is lost', DISK,
     'disk.files[path] = found', '_ := found'),
    ('a search does not keep what it has seen', SERVER,
     'state.query_cache.disk = try state.query_cache.disk.still_current()', '_ := try state.query_cache.disk.still_current()'),
    ('references do not keep what they have seen', SERVER,
     'state = .still_current().unwrap_or_else(', 'state = .still_current().map(fn(_) { state }).unwrap_or_else('),
    ('a rename does not keep what it has seen', SERVER,
     '      state = current\n', '      _ := current\n'),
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
    # Errors in files that are not open
    ('they are not shown', SERVER,
     'if found.is_empty() {\n      continue', 'if true {\n      continue'),
    ('warnings are shown too', SERVER,
     'group.diagnostics.filter(fn(d) { d.severity == .Error })', 'group.diagnostics'),
    ('they are not taken back', SERVER,
     'outgoing = .append(lsp_diagnostics.clear_diagnostics(uri, .None))\n    }\n  }', '{}\n    }\n  }'),
    ('they stay when nothing is open', SERVER,
     'outgoing: [cleared].concat(others)', 'outgoing: [cleared]'),
    ('only those of the last project count', SERVER,
     'elsewhere[group.uri] = .unwrap_or([]).concat(errors)', 'elsewhere = Dict.new().set(group.uri, errors)'),
    ('the open file says nothing', SERVER,
     'found[d.uri] = .unwrap_or([]).append(d)', '_ := d'),
    ('a file with its own error says more', ANALYZE,
     'or state.ill_typed.has(module) or has_error(module)', 'or state.ill_typed.has(module)'),
    ('a file that was checked says that it was not', ANALYZE,
     'or state.ill_typed.has(module) or has_error(module)', 'or has_error(module)'),
    ('only the next file is looked at', ANALYZE,
     'next = .concat(deps.map(fn(dep) { dep.canonical_path }))', '_ := deps'),
    ('the file with the error is not named', ANALYZE,
     '.Some(state.display_module_name(file))', '.None'),
]

if __name__ == '__main__':
    sys.exit(compiler_mistakes.main(__doc__, SUITES, MISTAKES))
