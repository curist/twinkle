"""Models of `@std.date`, `@std.time_of_day` and `@std.timestamp`, with the `datetime` of Python, which has the same calendar and the same years.

    python3 tools/checks/library/dates.py [--compiler TWK]     compares every single day of the years 1 to 9999
"""
import calendar
import re
from datetime import date, datetime, time, timedelta, timezone
from email.utils import format_datetime

from values import *
from web import changed, need, result, texts

FIRST, LAST = (date.min - date(1970, 1, 1)).days, (date.max - date(1970, 1, 1)).days
DAY = 86400000
FIRST_MS, LAST_MS = FIRST * DAY, (LAST + 1) * DAY - 1
UTC_1970 = datetime(1970, 1, 1)
NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


# ── Values ──────────────────────────────────────────────────────────────────
def in_range(first, last, *special):
    """Mostly numbers in the range, often near its ends, and some that are far outside."""
    ends = [first, first + 1, first - 1, last, last - 1, last + 1, 0, -1, 1, *special]
    return variant(Int, lambda r, e: r.choice([lambda: r.randint(first, last), lambda: r.choice(ends), lambda: r.choice(ends), lambda: some_int(r)])())


def inside(first, last, *special):
    ends = [first, first + 1, last, last - 1, 0, -1, 1, *special]
    return variant(Int, lambda r, e: r.randint(first, last) if r.random() < .7 else r.choice(ends))


def few(*numbers):
    return variant(Int, lambda r, e: some_int(r) if r.random() < .05 else r.choice(numbers))


AnyDay, AnyMs = in_range(FIRST, LAST), in_range(FIRST_MS, LAST_MS, -DAY, DAY - 1)
# The ends of February are where most mistakes are.
Day = inside(FIRST, LAST, *((date(y, m, d) - date(1970, 1, 1)).days for y in (4, 100, 400, 1900, 2000, 2024, 2026) for m, d in ((2, 28), (3, 1), (1, 31), (12, 31))))
Ms = inside(FIRST_MS, LAST_MS, -DAY, DAY - 1)
Year = few(0, 1, 2, 4, 100, 400, 1582, 1600, 1900, 1999, 2000, 2024, 2026, 2100, 9999, 10000, -1)
Month = few(*range(0, 14))
DayOfMonth = few(0, 1, 2, 15, 27, 28, 29, 30, 31, 32)
Step = variant(Int, lambda r, e: r.choice([lambda: r.randint(-40, 40), lambda: r.randint(-20000, 20000), lambda: r.randint(-4 * 10**6, 4 * 10**6), lambda: some_int(r),
                                          lambda: r.choice([2**62, 2**60, -2**62, MAX, MIN])])())


def just_over(r, n, unit):
    """A step from day `n` that ends about where the calendar does."""
    d, near = day_of(n), r.randint(-2, 2)
    first, last = {'days': (FIRST - n, LAST - n), 'months': (13 - d.year * 12 - d.month, 9999 * 12 + 12 - d.year * 12 - d.month), 'years': (1 - d.year, 9999 - d.year)}[unit]
    return r.choice([first, last]) + near


def step_of(unit):
    return variant(Int, lambda r, e: just_over(r, e[0], unit) if r.random() < .3 else Step.make(r, e))


StepMs = variant(Int, lambda r, e: r.choice([lambda: r.randint(-10**4, 10**4), lambda: r.randint(-4 * 10**14, 4 * 10**14), lambda: some_int(r)])())
MsOfDay = in_range(0, DAY - 1, DAY, 3600000, 3599999, 59999)

PIECES_OF_TEXT = ['0', '9', '6', '1', '-', '+', ':', '.', ',', ' ', 'T', 't', 'Z', 'z', '\0', 'é', '\uff12', '👍', '00', '-31', ':60', 'GMT', 'Mon', '/']


def two(r, most):
    return f'{r.choice([r.randint(0, most), r.randint(0, most), r.randint(0, most), most + 1, 60, 99]) if r.random() < .1 else r.randint(0, most):02}'


def date_text(r):
    if r.random() < .15:
        return r.choice(['0001-01-01', '9999-12-31'])
    return f'{r.choice([r.randint(1, 9999), r.randint(1, 9999), 0, 1, 9999, 2000, 2024]):04}-{r.randint(1, 12):02}-{r.choice([r.randint(1, 28), r.randint(1, 28), 0, 29, 30, 31, 32]):02}'


def time_text(r, least=1):
    parts = r.randint(least, 3)
    fraction = '.' + ''.join(r.choice('0123456789') for _ in range(r.choice([1, 2, 3, 4, 9, 30])))
    return f'{two(r, 23)}:{two(r, 59)}' + (f':{two(r, 59)}' if parts > 1 else '') + (fraction if parts > 2 else '')


def moment_text(r):
    zone = r.choice(['Z', 'Z', 'z', f'{r.choice("+-")}{two(r, 23)}:{two(r, 59)}', f'{r.choice("+-")}{two(r, 23)}:{two(r, 59)}'])
    return date_text(r) + r.choice('TTTTt') + (time_text(r, 2) if r.random() < .85 else time_text(r)[:5]) + zone


def http_text(r):
    day = date.fromordinal(r.randint(1, date.max.toordinal()))
    name = NAMES[day.weekday() if r.random() < .8 else r.randrange(7)][:3]
    return f'{name}, {day.day:02} {calendar.month_abbr[day.month]} {day.year:04} {two(r, 23)}:{two(r, 59)}:{two(r, 59)} GMT'


def bent(r, text):
    """The same text with one mistake, as people and programs make them."""
    signs = [i for i, c in enumerate(text) if not c.isdigit()]
    k = r.random()
    if k < .15:                                                # it ends before or after a sign
        return text[:r.choice(signs) + r.randint(0, 1)]
    if k < .25:                                                # it goes on
        return text + r.choice(PIECES_OF_TEXT)
    if k < .4:                                                 # a part is missing, with its sign or without
        at = r.choice(signs)
        end = next((i for i in range(at + 1, len(text)) if not text[i].isdigit()), len(text))
        return text[:at + r.randint(0, 1)] + text[end:]
    if k < .6:                                                 # as many bytes, and another letter
        piece = r.choice(['é', '日', '👍'])
        at = r.randint(0, max(len(text) - len(piece.encode()), 0))
        return text[:at] + piece + text[at + len(piece.encode()):]
    at = r.choice(r.choice([signs, [i for i, c in enumerate(text) if c.isdigit()]]))
    return text[:at] + r.choice([p for p in PIECES_OF_TEXT if len(p) == 1]) + text[at + 1:]


def often_changed(make):
    return texts(lambda r: bent(r, make(r)) if r.random() < .6 else changed(r, make(r), PIECES_OF_TEXT))


# ── What Python says ────────────────────────────────────────────────────────
def or_error(make):
    def model(*args):
        try:
            return 'ok', make(*args)
        except (ValueError, OverflowError):
            return 'err', ''
    return model


def or_trap(make):
    def model(*args):
        try:
            return make(*args)
        except (ValueError, OverflowError):
            raise Trap()
    return model


def day_of(n):
    return date(1970, 1, 1) + timedelta(n)


def days_of(d):
    return (d - date(1970, 1, 1)).days


def moment(ms):
    return UTC_1970 + timedelta(milliseconds=ms)


def ms_of(t):
    return (t - UTC_1970) // timedelta(milliseconds=1)


def shown(t):
    return t.isoformat(timespec='milliseconds') + 'Z'


def add_months(n, months):
    d = day_of(n)
    year, month = divmod(d.year * 12 + d.month - 1 + months, 12)
    need(1 <= year <= 9999)
    return str(date(year, month + 1, min(d.day, calendar.monthrange(year, month + 1)[1])))


def matched(pattern, text):
    m = re.fullmatch(pattern, text, re.ASCII)
    if not m:
        raise ValueError
    return m.groups()


def read_date(text):
    return date(*map(int, matched(r'(\d{4})-(\d\d)-(\d\d)', text)))


def read_time(text, pattern=r'(\d\d):(\d\d)(?::(\d\d)(?:\.(\d+))?)?'):
    h, m, s, fraction = matched(pattern, text)
    return time(int(h), int(m), int(s or 0), int(((fraction or '') + '000')[:3]) * 1000)


def read_moment(text):
    day, clock, zone = matched(r'(.{10})[Tt](\d\d:\d\d:\d\d(?:\.\d+)?)([Zz]|[-+]\d\d:\d\d)', text)
    there = datetime.combine(read_date(day), read_time(clock))
    if zone in 'Zz':
        return shown(there)
    ahead = datetime.combine(date.min, read_time(zone[1:])) - datetime.min
    return shown(there - ahead if zone[0] == '+' else there + ahead)


def http(t):
    # It wants to know that this is UTC.
    return format_datetime(t.replace(microsecond=0, tzinfo=timezone.utc), usegmt=True)


def read_http(text):
    day, month, year, clock = matched(r'[A-Z][a-z]{2}, (\d\d) ([A-Z][a-z]{2}) (\d{4}) (\d\d:\d\d:\d\d) GMT', text)
    t = datetime.combine(date(int(year), list(calendar.month_abbr).index(month), int(day)), read_time(clock))
    if http(t) != text:
        raise ValueError
    return shown(t)


# ── Many days at once ───────────────────────────────────────────────────────
def facts(d):
    week = d.isocalendar()
    return (f'{d} {days_of(d)} {d.year} {d.month} {d.day} {NAMES[d.weekday()]} {d.timetuple().tm_yday} {week.year} {week.week} '
            f'{str(calendar.isleap(d.year)).lower()} {calendar.monthrange(d.year, d.month)[1]}')


FACTS = '''{
  d := date.from_unix_days(n).unwrap()
  if date.new(d.year(), d.month(), d.day()) != .Ok(d) or date.parse(d.to_string()) != .Ok(d) { error("does not come back") }
  week := d.iso_week()
  out = .append("${d} ${d.to_unix_days()} ${d.year()} ${d.month()} ${d.day()} ${d.weekday()} ${d.day_of_year()} ${week.year} ${week.week} ${d.is_leap_year()} ${d.days_in_month()}")
}'''
OF_A_DAY = ['date.new', 'date.parse', 'to_unix_days', 'year', 'month', 'day', 'weekday', 'day_of_year', 'iso_week', 'is_leap_year', 'days_in_month']


def every_nth(first, step):
    """The facts of one day in `step`, over the whole calendar."""
    count = (LAST - FIRST) // step + 1
    return f'{{\n out: Vector<String> = []\n for i in 0..{count} {{\n n := {FIRST} + {first} + i * {step}\n if n <= {LAST} {FACTS}\n }}\n out }}'


def facts_of_every_nth(first, step):
    return [facts(day_of(n)) for n in range(FIRST + first, LAST + 1, step)]


def rules(F):
    uses = ['date', 'date.weekday', 'time_of_day', 'timestamp']
    D, W, C, T = '@std.date.', '@std.date.weekday.', '@std.time_of_day.', '@std.timestamp.'
    a_day, b_day = 'date.from_unix_days(a).unwrap()', 'date.from_unix_days(b).unwrap()'
    a_time, a_moment, b_moment = 'time_of_day.from_ms(a).unwrap()', 'timestamp.from_unix_ms(a).unwrap()', 'timestamp.from_unix_ms(b).unwrap()'
    text_of = '.map(fn(x) { x.to_string() })'

    F(D + 'date.new', f'date.new(a, b, c){text_of}', [Year, Month, DayOfMonth], result(Text), or_error(lambda y, m, d: str(date(y, m, d))), uses=uses)
    F(D + 'date.parse', f'date.parse(a){text_of}', [often_changed(date_text)], result(Text), or_error(lambda s: str(read_date(s))), uses=uses)
    F(D + 'date.parse', f'date.parse(a){text_of}', [Text], result(Text), or_error(lambda s: str(read_date(s))), uses=uses)
    F(D + 'date.from_unix_days', f'date.from_unix_days(a){text_of}', [AnyDay], result(Text), or_error(lambda n: str(day_of(n))), uses=uses)
    F(D + 'to_string', every_nth('a', 9973), [variant(Int, lambda r, e: r.randrange(9973))], Vec(Text), lambda first: facts_of_every_nth(first, 9973), uses=uses)
    for name in OF_A_DAY:
        F(D + name, f'{{ n := a\n out: Vector<String> = []\n {FACTS}\n out }}', [Day], Vec(Text), lambda n: [facts(day_of(n))], uses=uses)
    F(D + 'first_of_month', f'{a_day}.first_of_month().to_string()', [Day], Text, lambda n: str(day_of(n).replace(day=1)), uses=uses)
    F(D + 'last_of_month', f'{a_day}.last_of_month().to_string()', [Day], Text,
      lambda n: str(day_of(n).replace(day=calendar.monthrange(day_of(n).year, day_of(n).month)[1])), uses=uses)
    F(D + 'add_days', f'{a_day}.add_days(b).to_string()', [Day, step_of('days')], Text, or_trap(lambda n, k: str(day_of(n) + timedelta(k))), uses=uses)
    F(D + 'add_months', f'{a_day}.add_months(b).to_string()', [Day, step_of('months')], Text, add_months, uses=uses)
    F(D + 'add_years', f'{a_day}.add_years(b).to_string()', [Day, step_of('years')], Text, lambda n, k: add_months(n, 12 * k), uses=uses)
    F(D + 'days_until', f'{a_day}.days_until({b_day})', [Day, Day], Int, lambda a, b: b - a, uses=uses)
    F('Operators.compare dates', f'{a_day}.compare({b_day})', [Day, Day], Order, lambda a, b: a - b, uses=uses)

    F(W + 'weekday.from_int', f'weekday.from_int(a){text_of}', [few(*range(-1, 10))], Opt(Text), lambda n: (NAMES[n - 1],) if 1 <= n <= 7 else None, uses=uses)
    F(W + 'to_int', 'weekday.from_int(a).unwrap().to_int()', [few(*range(1, 8))], Int, lambda n: need(1 <= n <= 7) or n, uses=uses)
    F(W + 'to_string', f'{a_day}.weekday().to_string()', [Day], Text, lambda n: calendar.day_name[day_of(n).weekday()], uses=uses)

    Hour, Sixty = few(0, 1, 12, 22, 23, 24, -1), few(0, 1, 30, 58, 59, 60, 61, -1)
    F(C + 'time_of_day.new', f'time_of_day.new(a, b, c, d){text_of}', [Hour, Sixty, Sixty, few(0, 1, 9, 10, 99, 100, 999, 1000, -1)], result(Text),
      or_error(lambda h, m, s, ms: time(h, m, s, ms * 1000).isoformat('milliseconds')), uses=uses)
    F(C + 'time_of_day.midnight', 'time_of_day.midnight().to_ms()', [], Int, lambda: 0, uses=uses)
    for t in often_changed(time_text), Text:
        F(C + 'time_of_day.parse', f'time_of_day.parse(a){text_of}', [t], result(Text), or_error(lambda s: read_time(s).isoformat('milliseconds')), uses=uses)
    F(C + 'time_of_day.from_ms', f'time_of_day.from_ms(a){text_of}', [MsOfDay], result(Text),
      lambda n: ('ok', moment(n).time().isoformat('milliseconds')) if 0 <= n < DAY else ('err', ''), uses=uses)
    Time = variant(Int, lambda r, e: r.randrange(DAY))
    F(C + 'to_string', f'{a_time}.to_string()', [Time], Text, lambda n: moment(n).time().isoformat('milliseconds'), uses=uses)
    F(C + 'to_ms', f'{a_time}.to_ms()', [Time], Int, lambda n: n, uses=uses)
    F('Operators.compare times', f'{a_time} < time_of_day.from_ms(b).unwrap()', [Time, Time], Bool, lambda a, b: a < b, uses=uses)
    for name, get in [('hour', lambda t: t.hour), ('minute', lambda t: t.minute), ('second', lambda t: t.second), ('millisecond', lambda t: t.microsecond // 1000)]:
        F(C + name, f'{a_time}.{name}()', [Time], Int, lambda n, get=get: get(moment(n)), uses=uses)

    for t in often_changed(moment_text), texts(moment_text), Text:
        F(T + 'timestamp.parse', f'timestamp.parse(a){text_of}', [t], result(Text), or_error(read_moment), uses=uses)
    for t in often_changed(http_text), texts(http_text), Text:
        F(T + 'timestamp.parse_http', f'timestamp.parse_http(a){text_of}', [t], result(Text), or_error(read_http), uses=uses)
    F(T + 'timestamp.from_unix_ms', f'timestamp.from_unix_ms(a){text_of}', [AnyMs], result(Text), or_error(lambda n: shown(moment(n))), uses=uses)
    F(T + 'to_string', f'{a_moment}.to_string()', [Ms], Text, lambda n: shown(moment(n)), uses=uses)
    F(T + 'to_string', 'timestamp.parse(timestamp.from_unix_ms(a).unwrap().to_string()).unwrap().to_unix_ms()', [Ms], Int, lambda n: n, uses=uses)
    F(T + 'to_unix_ms', f'timestamp.parse(a).map(fn(t) {{ t.to_unix_ms() }})', [texts(moment_text)], result(Int),
      or_error(lambda s: ms_of(datetime.fromisoformat(read_moment(s)[:-1]))), uses=uses)
    F(T + 'timestamp.from_utc', f'timestamp.from_utc({a_day}, time_of_day.from_ms(b).unwrap()).to_unix_ms()', [Day, Time], Int,
      lambda n, ms: ms_of(datetime.combine(day_of(n), moment(ms).time())), uses=uses)
    F(T + 'utc_date', f'{a_moment}.utc_date().to_string()', [Ms], Text, lambda n: str(moment(n).date()), uses=uses)
    F(T + 'utc_time', f'{a_moment}.utc_time().to_string()', [Ms], Text, lambda n: moment(n).time().isoformat('milliseconds'), uses=uses)
    F(T + 'add_ms', f'{a_moment}.add_ms(b).to_string()', [Ms, StepMs], Text, or_trap(lambda n, k: shown(moment(n) + timedelta(milliseconds=k))), uses=uses)
    F(T + 'ms_until', f'{a_moment}.ms_until({b_moment})', [Ms, Ms], Int, lambda a, b: b - a, uses=uses)
    F(T + 'to_http', f'{a_moment}.to_http()', [Ms], Text, lambda n: http(moment(n)), uses=uses)
    F('Operators.compare moments', f'{a_moment} < {b_moment}', [Ms, Ms], Bool, lambda a, b: a < b, uses=uses)


def main():
    import argparse
    import tempfile
    from concurrent.futures import ThreadPoolExecutor

    import run
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--compiler', default=f'{run.ROOT}/tools/build/twk_on_node.sh')
    args = p.parse_args()
    step = 40                                                  # so many parts, each over the whole calendar
    entry = run.models.Entry('every day', every_nth('a', step), [Int], Vec(Text), None, uses=['date'])
    # Each part is a program with one case.
    parts = [(n, entry, [([n], entry.result.printed(facts_of_every_nth(n, step)))]) for n in range(step)]
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda part: run.run(args.compiler, [part], folder), parts))
    wrong = [n for (n, _, cases), out in zip(parts, got) if out.get((str(n), '0')) != cases[0][1]]
    print(f'every day from {date.min} to {date.max}: ' + (f'parts {wrong} differ' if wrong else 'the same'))
    raise SystemExit(bool(wrong))


if __name__ == '__main__':
    main()
