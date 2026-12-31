#!/usr/bin/env python3
"""Checks that the tests of dates and times notice mistakes in `@std.date`, `@std.time_of_day` and `@std.timestamp`.

    python3 tools/dates_mistakes.py [--compiler TWK] [--jobs N] [NAME ...]

Each mistake is one change in a copy of these modules. The suites and the models of tools/library_check then use the copy, and each of the two has to
notice it by itself. The texts of errors are an exception, which only the suites know. Without a mistake, both have to pass.
"""
import argparse
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, f'{ROOT}/tools/library_check')
import models
import run

DATE, TIME, MOMENT, DIGITS, DAYS = 'date.tw', 'time_of_day.tw', 'timestamp.tw', 'date/digits.tw', 'date/weekday.tw'
FILES = [DATE, TIME, MOMENT, DIGITS, DAYS]
SUITES = ['stdlib_date_suite', 'stdlib_time_of_day_suite', 'stdlib_timestamp_suite']
OUR_MODULES = re.compile(r'^use @std\.(date|time_of_day|timestamp)\b', re.M)
ONLY_TEXT = object()

# Name, file, the text to change, what it becomes, and ONLY_TEXT if values stay right.
MISTAKES = [
    ('every fourth year is a leap year', DATE, '(year % 100 != 0 or year % 400 == 0)', 'true'),
    ('no year of 100 is a leap year', DATE, '(year % 100 != 0 or year % 400 == 0)', 'year % 100 != 0'),
    ('months have the wrong length after July', DATE, '(month + month / 8) % 2', 'month % 2'),
    ('the calendar forgets the 400 years', DATE, ' - y / 100 + y / 400 +', ' - y / 100 +'),
    ('the last day of 400 years is in the next', DATE, ' - day_of_era / 146096', ''),
    ('the last day of 100 years is in the next', DATE, ' + day_of_era / 36524', ''),
    ('the last day of 4 years is in the next', DATE, 'day_of_era - day_of_era / 1460', 'day_of_era'),
    ('January is in the year before', DATE, '(y + 1, m - 9, day)', '(y, m - 9, day)'),
    ('the range begins a day late', DATE, 'days < first_DAY', 'days <= first_DAY'),
    ('the range ends a day late', DATE, 'days > last_DAY', 'days > last_DAY + 1'),
    ('there is a year 0', DATE, 'year < 1 or', 'year < 0 or'),
    ('there is a year 10000', DATE, 'year > 9999', 'year > 10000'),
    ('there is a month 0', DATE, 'month < 1 or', 'month < 0 or'),
    ('there is a day 0', DATE, 'day < 1 or', 'day < 0 or'),
    ('a month has one day more', DATE, 'day > length', 'day > length + 1'),
    ('any sign is between the parts of a date', DATE, " or text[7] != '-'", ''),
    ('a date may go on', DATE, 'text.len() != 10', 'text.len() < 10'),
    ('the week begins on Sunday', DATE, '(d.days - first_DAY) % 7 + 1', '(d.days - first_DAY + 1) % 7 + 1'),
    ('weekdays before 1970', DATE, '(d.days - first_DAY) % 7 + 1', '((d.days + 3) % 7).abs() + 1'),
    ('a week belongs to the year of its Monday', DATE, 'd.days + 4 -', 'd.days + 1 -'),
    ('a week belongs to the year of the day', DATE, 'year: thursday.year()', 'year: d.year()'),
    ('weeks begin with the year', DATE, '(thursday.day_of_year() - 1) / 7 + 1', 'thursday.day_of_year() / 7 + 1'),
    ('days of the year count from 0', DATE, 'on(d.year(), 1, 1).days + 1', 'on(d.year(), 1, 1).days'),
    ('a month without that day goes on in the next', DATE, 'day.min(month_length(y, m))', 'day'),
    ('a month always ends with its last day', DATE, 'day.min(month_length(y, m))', 'month_length(y, m)'),
    ('months leave the range at its end', DATE, 'months >= 9999 * 12', 'months > 9999 * 12'),
    ('months leave the range at its start', DATE, 'months < 0 or', 'months < -12 or'),
    ('years wrap', DATE, 'n < -9999 or n > 9999', 'false'),
    ('days until are days since', DATE, 'other.days - d.days', 'd.days - other.days'),
    ('later days are less', DATE, 'a.days.compare(b.days)', 'b.days.compare(a.days)'),
    ('the last of the month is a day early', DATE, 'd.day() + d.days_in_month()', 'd.day() + d.days_in_month() - 1'),
    ('the first of the month is a day late', DATE, 'd.days - d.day() + 1', 'd.days - d.day() + 2'),
    ('Monday is 0', DAYS, '.Monday => 1,', '.Monday => 0,'),
    ('there is a day 8', DAYS, '7 => .Some(.Sunday),', '7 => .Some(.Sunday),\n    8 => .Some(.Monday),'),
    ('a letter is a digit', DIGITS, 'if !b.is_digit() {', 'if b.is_space() {'),
    ('numbers have no zeros in front', DIGITS, '"${n}".pad_start(count, "0")', '"${n}"'),
    ('there is an hour 24', TIME, 'within(hour, 23,', 'within(hour, 24,'),
    ('there is a minute 60', TIME, 'within(minute, 59,', 'within(minute, 60,'),
    ('there is a second 61', TIME, 'within(second, 59,', 'within(second, 61,'),
    ('a leap second is the next one', TIME, 'if second == 60 {', 'if false {', ONLY_TEXT),
    ('there is a millisecond 1000', TIME, 'within(millisecond, 999,', 'within(millisecond, 1000,'),
    ('numbers below 0 are in a time', TIME, 'n < 0 or n > last', 'n > last'),
    ('any sign is before the minutes', TIME, "text.get(2) != .Some(':')", 'text.len() < 3'),
    ('any sign is before the seconds', TIME, "text[5] != ':'", 'false'),
    ('any sign is before the fraction', TIME, "text[8] != '.' or", ''),
    ('a fraction may be empty', TIME, ' or text.len() == 9', ''),
    ('.5 is 5 milliseconds', TIME, '.pad_end(3, "0")', '.pad_start(3, "0")'),
    ('only the first digits of a fraction are looked at', TIME, 'for i in 9..text.len()', 'for i in 9..text.len().min(12)'),
    ('a day has a millisecond more', TIME, 'ms >= ms_of_DAY', 'ms > ms_of_DAY'),
    ('minutes go on after 59', TIME, 't.ms / 60000 % 60', 't.ms / 60000'),
    ('seconds go on after 59', TIME, 't.ms / 1000 % 60', 't.ms / 1000'),
    ('later times are less', TIME, 'a.ms.compare(b.ms)', 'b.ms.compare(a.ms)'),
    ('days before 1970 round up', MOMENT, '(t.ms - first_MS) / ms_of_DAY + first_MS / ms_of_DAY', 't.ms / ms_of_DAY'),
    ('times before 1970 are negative', MOMENT, '(t.ms - first_MS) % ms_of_DAY', '(t.ms % ms_of_DAY).abs()'),
    ('moments begin a millisecond late', MOMENT, 'ms < first_MS', 'ms <= first_MS'),
    ('moments end a millisecond late', MOMENT, 'ms > last_MS', 'ms > last_MS + 1'),
    ('an offset goes the wrong way', MOMENT, 'there.ms - ahead', 'there.ms + ahead'),
    ('an offset below 0 is one above', MOMENT, "'-' => .Ok(-(try", "'-' => .Ok((try"),
    ('an offset may lead out of the range', MOMENT, 'from_unix_ms(there.ms - ahead)', '.Ok(.{ ms: there.ms - ahead })'),
    ('any letter is before an offset', MOMENT, '_ => .Err(not_a_MOMENT),', '_ => .Ok(0),'),
    ('a moment needs no seconds', MOMENT, 'if clock.len() < 8 {', 'if false {'),
    ('a small z is no zone', MOMENT, 'text.ends_with("Z") or text.ends_with("z")', 'text.ends_with("Z")'),
    ('a small t is not between day and time', MOMENT, '!"Tt".contains', '!"T".contains'),
    ('anything is between day and time', MOMENT, ' or !"Tt".contains(text[10..11])', ''),
    ('letters of several bytes are cut', MOMENT, 'text.len() < 20 or !is_ascii(text) or', 'text.len() < 20 or'),
    ('the day of the week may be wrong', MOMENT, 'text == right => .Ok(t),', 'text[3..29] == right[3..29] => .Ok(t),'),
    ('the rest of the form for HTTP may be wrong', MOMENT, 'text == right => .Ok(t),', 'true => .Ok(t),'),
    ('any word is a day of the week', MOMENT, 'and is_day_of_http(text[0..3])', '', ONLY_TEXT),
    ('letters of several bytes are cut in the form for HTTP', MOMENT, '!is_ascii(text) or text.len() != 29', 'text.len() != 29'),
    ('months are one too early for HTTP', MOMENT, '[on.month() - 1]', '[on.month() % 12]'),
    ('milliseconds until are milliseconds since', MOMENT, 'other.ms - t.ms', 't.ms - other.ms'),
    ('later moments are less', MOMENT, 'a.ms.compare(b.ms)', 'b.ms.compare(a.ms)'),
]


def of_the_copy(text):
    return OUR_MODULES.sub(r'use \1', text)


def write_project(folder):
    """The modules, the suites and the program of the models, as a project in `folder`."""
    for name in FILES:
        os.makedirs(os.path.dirname(f'{folder}/{name}'), exist_ok=True)
        shutil.copy(f'{ROOT}/boot/stdlib/{name}', f'{folder}/{name}')
    open(f'{folder}/twinkle.toml', 'w').close()
    for suite in SUITES:
        with open(f'{ROOT}/boot/tests/suites/{suite}.tw', encoding='utf-8') as f, open(f'{folder}/{suite}.tw', 'w', encoding='utf-8') as out:
            out.write(of_the_copy(f.read()))
    with open(f'{folder}/suites.tw', 'w') as f:
        f.write('use @std.testing as runner\n' + ''.join(f'use {s}\n' for s in SUITES) + f'runner.run_all([{", ".join(f"{s}.suite()" for s in SUITES)}])\n')


def model_cases(cases):
    ours = [e for e in models.ENTRIES if 'timestamp' in e.uses]
    return [(n, e, run.cases_of(e, random.Random(f'1 {n}'), 4 if 'i * 9973' in e.code else cases)) for n, e in enumerate(ours)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--compiler', default=f'{ROOT}/target/twk')
    p.add_argument('--jobs', type=int, default=4)
    p.add_argument('names', nargs='*', metavar='NAME')
    args = p.parse_args()
    entries = model_cases(120)
    program = of_the_copy(run.program(entries))
    wanted = {(str(n), str(i)): want for n, _, cases in entries for i, (_, want) in enumerate(cases)}

    def outcome(mistake):
        """What the suites and the models say: 'passes', 'notices', or why they do not run."""
        with tempfile.TemporaryDirectory() as folder:
            write_project(folder)
            with open(f'{folder}/models.tw', 'w', encoding='utf-8') as f:
                f.write(program)
            if mistake:
                _, file, text, instead = mistake[:4]
                with open(f'{folder}/{file}', encoding='utf-8') as f:
                    source = f.read()
                if source.count(text) != 1:
                    return [f'the text to change is there {source.count(text)} times'] * 2
                with open(f'{folder}/{file}', 'w', encoding='utf-8') as f:
                    f.write(source.replace(text, instead))

            def started(name):
                return subprocess.run([args.compiler, 'run', f'{folder}/{name}.tw'], capture_output=True, text=True, errors='replace', timeout=600,
                                      env={**os.environ, 'NO_COLOR': '1'})
            suites, compared = started('suites'), started('models')
            total = re.search(r'^Ran \d+ tests: \d+ passed(, \d+ failed)?', suites.stdout, re.M)
            # A failure outside of a task ends the run with its message and its place, which nobody overlooks.
            stopped = suites.stderr.startswith('error: ') and '\n  at <script> ' in suites.stderr
            first = 'notices' if stopped or total and total[1] else 'passes' if total else 'does not run: ' + (suites.stderr or suites.stdout)[-600:]
            got = {tuple(parts[:2]): parts[2] for line in compared.stdout.split('\n') if len(parts := line.split(' ', 2)) == 3}
            second = 'does not run: ' + compared.stderr[-600:] if compared.returncode or not got else 'passes' if got == wanted else 'notices'
            return [first, second]

    chosen = [m for m in MISTAKES if not args.names or m[0] in args.names]
    failed = 0
    if outcome(None) != ['passes', 'passes']:
        sys.exit(f'without a mistake: {outcome(None)}')
    with ThreadPoolExecutor(args.jobs) as pool:
        for mistake, (suites, compared) in zip(chosen, pool.map(outcome, chosen)):
            right = suites == 'notices' and (compared == 'notices' or mistake[4:] == (ONLY_TEXT,) and compared == 'passes')
            failed += not right
            print(f'{"ok" if right else "FAILED":7}{mistake[0]}' + ('' if right else f'\n  suites: {suites}\n  models: {compared}'), flush=True)
    print(f'{len(chosen)} mistakes, {failed} not noticed as they should be')
    sys.exit(bool(failed))


if __name__ == '__main__':
    main()
