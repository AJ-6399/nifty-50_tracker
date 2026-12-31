"""Work out the answer to a Query. Every number comes from the saved options, never from a language service."""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from ..config import MarketCalendar
from ..options import (GREEKS, add_greeks, expiry_week, is_sideways, load_chain, pick, recorded_days,
                       recorded_expiries, session_change, use_one_source)
from .question import CLOSE, OPEN, Query

NAMES = {"premium": "premium", "iv": "implied volatility", "delta": "delta", "gamma": "gamma", "theta": "theta",
         "vega": "vega", "volume": "volume", "oi": "open interest", "spot": "NIFTY"}
DIGITS = {"premium": 2, "iv": 1, "delta": 2, "gamma": 5, "theta": 1, "vega": 2, "volume": 0, "oi": 0, "spot": 2}
MEANINGS = {
    "premium": "The premium is the price of an option, in rupees for one unit.",
    "iv": "Implied volatility (IV) is how much movement the option's price expects from NIFTY, in percent a year. A higher IV makes options dearer.",
    "delta": "Delta is how much the premium changes when NIFTY moves 1 point. Calls have a delta from 0 to 1, puts from -1 to 0.",
    "gamma": "Gamma is how much delta changes when NIFTY moves 1 point. It is highest at the money and grows sharply near expiry.",
    "theta": "Theta is what an option loses in a day from passing time alone, in rupees. It is negative, and time decay is its other name.",
    "vega": "Vega is how much the premium changes when implied volatility moves 1 point. It shrinks as expiry nears.",
    "volume": "Volume is the quantity traded. Here it is counted from the open.",
    "oi": "Open interest is the quantity in contracts that are still open. It rises when new positions are made and falls when they are closed.",
    "spot": "NIFTY is the index that these options follow. Here it is the index value saved with the option prices."}
MENU = [
    {"title": "Greeks", "items": [["Highest gamma", "When was the highest gamma?"], ["Greeks at 2 pm", "What were the Greeks at 2 pm?"],
                                  ["IV peak", "When was implied volatility highest?"], ["ATM and OTM theta", "Compare ATM and OTM theta"]]},
    {"title": "Decay and prices", "items": [["Fastest decay", "When did options decay the most?"], ["What moved the premium", "Why did the premium change?"],
                                            ["Biggest falls", "Which options fell the most?"], ["Calls or puts", "Compare calls and puts"]]},
    {"title": "Volume and open interest", "items": [["Highest open interest", "Top 3 open interest"], ["Busiest time", "When was volume highest?"],
                                                    ["Put-call ratio", "What was the put-call ratio?"]]},
    {"title": "Day and week", "items": [["Day summary", "Give me a summary of the day"], ["Decay in the week", "Which day of the week had the most decay?"],
                                        ["Recorded days", "Which days are recorded?"]]},
]


class NoData(Exception):
    pass


# Words and numbers

def num(v: float | None, digits: int = 2) -> str:
    """Indian grouping, as on the pages: 12,34,567.89"""
    if v is None:
        return "–"
    v = round(v, digits) + 0.0                       # + 0.0 turns -0.0 into 0.0
    whole, _, rest = f"{abs(v):.{digits}f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    while head:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    return ("-" if v < 0 else "") + tail + (f".{rest}" if rest else "")


def show(measure: str, v: float | None) -> str:
    if v is None:
        return "–"
    sign = "₹" if measure in ("premium", "theta") else ""
    text = num(v, DIGITS[measure])
    return (f"-{sign}{text[1:]}" if text.startswith("-") else sign + text) + ("%" if measure == "iv" else "")


def rupees(v: float | None) -> str:
    return show("premium", v)


def percent(v: float | None) -> str:
    return "–" if v is None else f"{num(v, 1)}%"


def day_name(d: date) -> str:
    return f"{d.day} {d:%b %Y}"


def name_of(measure: str) -> str:
    return NAMES[measure] if measure in ("spot",) else NAMES[measure][0].upper() + NAMES[measure][1:]


def listed(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


# One day of options

class Day:
    """All options saved on one day for one expiry, with Greeks from one source, so that they can be compared."""

    def __init__(self, db, day: date, expiry: date | None, conf: dict, cal: MarketCalendar):
        loaded = load_chain(db, day, expiry)
        if not loaded:
            raise NoData(f"No options are saved for {day_name(day)}" + (f" with expiry {day_name(expiry)}." if expiry else "."))
        self.day, (self.expiry, chain), opt = day, loaded, conf["options"]
        self.slots = list(chain)
        self.times = [f"{s:%H:%M}" for s in self.slots]
        opening = chain[self.slots[0]]
        self.labels = pick(sorted({r["strike"] for r in opening}), opening[0]["spot"], opt["compare_strikes"])  # as on the page
        self.spots = [rows[0]["spot"] for rows in chain.values()]
        self.sideways = is_sideways(self.spots, opt["sideways"])
        points = [{"at": at, "slot": slot, **r} for at, (slot, rows) in zip(self.times, chain.items())
                  for r in add_greeks(rows, {(r["strike"], r["right"]) for r in rows}, self.expiry, opt["risk_free_percent"] / 100, cal)]
        self.contracts = defaultdict(list)
        for p in use_one_source(points):
            self.contracts[p["strike"], p["right"]].append(p)
        for points in self.contracts.values():
            before = 0
            for p in points:                         # the saved volume counts from the open, so subtract to get each step
                p["traded"] = None if p["volume"] is None else max(0, p["volume"] - before)
                before = p["volume"] or before
                p["fresh"] = bool(p["bid"] and p["ask"]) or p["traded"] is None or p["traded"] > 0
        self.source = next((p["greeks_source"] for points in self.contracts.values() for p in points if p["greeks_source"]), None)

    def name(self, key: tuple[float, str]) -> str:
        label = self.labels.get(key)
        return f"{num(key[0], 0)} {key[1]}" + (f" ({label.split()[0]})" if label else "")

    def choose(self, q: Query, default: str | None = None) -> dict:
        """The contracts that the question names. `default` limits a question that names none: "ATM", "page" or all."""
        group = q.group or (default if q.strike is None else None)
        found = {k: v for k, v in sorted(self.contracts.items())
                 if (q.right in (None, k[1])) and (q.strike in (None, k[0]))
                 and (group is None or (k in self.labels and (group == "page" or self.labels[k].startswith(group))))}
        if not found:
            strikes = sorted({k for k, _ in self.contracts})
            raise NoData(f"That option isn't saved for {day_name(self.day)}. The saved strikes run from "
                         f"{num(strikes[0], 0)} to {num(strikes[-1], 0)}.")
        return found

    def window(self, q: Query) -> tuple[str, str]:
        return q.start or OPEN, q.end or CLOSE

    def within(self, q: Query, points: list[dict]) -> list[dict]:
        a, b = self.window(q)
        return [p for p in points if a <= p["at"] <= b]

    def period(self, q: Query) -> str:
        a, b = self.window(q)
        return "" if (a, b) == (OPEN, CLOSE) else f" between {a} and {b}"

    def moment(self, q: Query) -> tuple[str, str]:
        """The latest saved time that isn't after the one asked for, and a remark if the two differ."""
        earlier = [t for t in self.times if t <= q.start]
        if not earlier:
            raise NoData(f"Nothing is saved for {day_name(self.day)} before {self.times[0]}.")
        return earlier[-1], "" if earlier[-1] == q.start else f" The latest saved time before {q.start} is used."


def table(columns: list[str], rows: list[list[str]]) -> dict:
    return {"columns": columns, "rows": rows}


def value(p: dict, measure: str) -> float | None:
    return p["traded"] if measure == "volume" else p[measure]


# The topics. Each returns (text, table or None).

def extreme(d: Day, q: Query):
    m, down = q.measure or "premium", q.most == "lowest"
    word = q.most or "highest"
    if m == "spot":
        points = d.within(q, [{"at": t, "spot": s} for t, s in zip(d.times, d.spots)])
        if not points:
            raise NoData(f"Nothing is saved{d.period(q)}.")
        best = (min if down else max)(points, key=lambda p: p["spot"])
        return f"NIFTY was {word} at {best['at']}{d.period(q)}, at {num(best['spot'])}.", None
    chosen = d.choose(q)
    size = (lambda p: abs(value(p, m))) if m in ("theta", "delta") else (lambda p: value(p, m))
    best = []
    for key, points in chosen.items():
        known = [p for p in d.within(q, points) if value(p, m) is not None]
        if m not in ("oi", "volume") and len(chosen) > 1:
            known = [p for p in known if p["fresh"]]  # an old trade beside a new NIFTY price gives false extremes
        if known:
            best.append(((min if down else max)(known, key=size), key))
    if not best:
        raise NoData(f"No {NAMES[m]} is saved for that.")
    best.sort(key=lambda x: size(x[0]), reverse=not down)
    p, key = best[0]
    among = f", among {len(chosen)} saved options" if len(chosen) > 1 else ""
    if m == "volume":
        text = (f"Trading was {'busiest' if not down else 'quietest'} in the {d.name(key)}, with {num(p['traded'], 0)} traded "
                f"in the 15 minutes up to {p['at']}{among}.")
    else:
        text = f"{name_of(m)} was {word} at {p['at']}{d.period(q)}: {show(m, value(p, m))} in the {d.name(key)}{among}. NIFTY was at {num(p['spot'])}."
    if m == "theta":
        text += " Highest here means the fastest decay, whatever the minus sign." if not down else " Lowest here means the slowest decay, whatever the minus sign."
    if m == "delta" and q.right is None:
        text += " Calls and puts are compared by size, without the minus sign."
    rows = [[d.name(k), x["at"], show(m, value(x, m)), num(x["spot"])] for x, k in best[:max(q.count, 5)]]
    return text, table(["Option", "Time", "Traded in 15 min" if m == "volume" else name_of(m), "NIFTY"], rows) if len(rows) > 1 else None


def at_moment(d: Day, q: Query):
    at, remark = d.moment(q)
    if q.measure == "spot":
        return f"NIFTY was at {num(d.spots[d.times.index(at)])} at {at}.{remark}", None
    chosen = {k: p for k, points in d.choose(q, "ATM").items() for p in points if p["at"] == at}
    if not chosen:
        raise NoData(f"That option has no saved price at {at}.")
    if q.measure:
        m = q.measure
        said = [f"{show(m, p[m])} for the {d.name(k)}" for k, p in list(chosen.items())[:8]]
        extra = " from the open" if m == "volume" else ""
        return f"At {at}, {NAMES[m]}{extra} was {listed(said)}. NIFTY was at {num(d.spots[d.times.index(at)])}.{remark}", None
    measures = ("premium", *GREEKS)
    return (f"These are the values at {at}, with NIFTY at {num(d.spots[d.times.index(at)])}.{remark}",
            table(["Option", *map(name_of, measures)], [[d.name(k), *(show(m, p[m]) for m in measures)] for k, p in chosen.items()]))


def through_day(d: Day, q: Query):
    if q.measure == "spot":
        spots = [p["spot"] for p in d.within(q, [{"at": t, "spot": s} for t, s in zip(d.times, d.spots)])]
        if not spots:
            raise NoData(f"Nothing is saved{d.period(q)}.")
        return f"NIFTY went from {num(spots[0])} to {num(spots[-1])}{d.period(q)}, with a low of {num(min(spots))} and a high of {num(max(spots))}.", None
    chosen = {k: x for k, points in d.choose(q, "ATM").items() if (x := d.within(q, points))}
    if not chosen:
        raise NoData(f"Nothing is saved{d.period(q)}.")
    if q.measure is None:
        rows = []
        for k, points in chosen.items():
            for m in ("premium", *GREEKS):
                known = [p for p in points if p[m] is not None]
                if known:
                    rows.append([d.name(k), name_of(m), show(m, known[0][m]), show(m, known[-1][m])])
        return f"These are the first and last values{d.period(q)}. Ask about one of them, or name a time, for more detail.", table(["Option", "Value", "First", "Last"], rows)
    m, rows, said = q.measure, [], []
    for k, points in chosen.items():
        known = [p for p in points if value(p, m) is not None]
        if not known:
            continue
        low, high = min(known, key=lambda p: value(p, m)), max(known, key=lambda p: value(p, m))
        if m == "volume":
            said.append(f"{num(sum(p['traded'] for p in known), 0)} for the {d.name(k)}")
            rows.append([d.name(k), num(sum(p["traded"] for p in known), 0), f"{num(high['traded'], 0)} up to {high['at']}"])
        else:
            said.append(f"from {show(m, known[0][m])} to {show(m, known[-1][m])} for the {d.name(k)}")
            rows.append([d.name(k), show(m, known[0][m]), f"{show(m, low[m])} at {low['at']}", f"{show(m, high[m])} at {high['at']}",
                         show(m, known[-1][m]), show(m, sum(p[m] for p in known) / len(known))])
    if not rows:
        raise NoData(f"No {NAMES[m]} is saved for that.")
    columns = ["Option", "Traded", "Busiest 15 minutes"] if m == "volume" else ["Option", "First", "Lowest", "Highest", "Last", "Average"]
    return f"{name_of(m)}{d.period(q)} {'was' if m == 'volume' else 'went'} {listed(said[:4])}.", table(columns, rows)


def steps(points: list[dict]):
    return list(zip(points, points[1:]))


def decay(d: Day, q: Query):
    chosen = {k: x for k, points in d.choose(q, "page").items() if len(x := d.within(q, points)) > 1}
    by_time, rows = defaultdict(list), []
    for k, points in chosen.items():
        lost = 0.0
        for a, b in steps(points):
            if a["theta"] is not None:
                days = (b["time"] - a["time"]).total_seconds() / 86400
                lost += a["theta"] * days
                by_time[a["at"], b["at"]].append((a["theta"] * days, (b["slot"] - a["slot"]).total_seconds() / 900))
        first, last = points[0]["premium"], points[-1]["premium"]
        rows.append((lost, [d.name(k), rupees(lost), percent(100 * lost / first if first else None), rupees(last - first)]))
    if not by_time:
        raise NoData("There are no Greeks for that, so the decay can't be worked out.")
    pace = {t: sum(x for x, _ in xs) / sum(n for _, n in xs) for t, xs in by_time.items()}  # rupees per option in 15 minutes
    slow = q.most == "lowest"
    (a, b), rate = (max if slow else min)(pace.items(), key=lambda x: x[1])
    rows.sort(key=lambda r: r[0], reverse=slow)
    who = f"the {rows[0][1][0]}" if len(rows) == 1 else f"an option, averaged over {len(rows)},"
    usual = sum(pace.values()) / len(pace)
    text = (f"Time decay was {'slowest' if slow else 'fastest'} from {a} to {b}: {who} lost {rupees(-rate)} to time per 15 minutes. "
            f"The average{d.period(q) or ' for the day'} was {rupees(-usual)}.")
    if len(rows) > 1:
        text += f" The {rows[0][1][0]} lost the {'least' if slow else 'most'} to time, {rupees(-rows[0][0])}."
    return text, table(["Option", "From time decay", "Share of first premium", "Whole change in premium"], [r for _, r in rows])


def causes(d: Day, q: Query):
    rows, said = [], []
    names = {"index": "NIFTY's move", "time": "time decay", "volatility": "the change in volatility", "other": "things the Greeks don't explain"}
    for k, points in d.choose(q, "ATM").items():
        points = d.within(q, points)
        if len(points) < 2 or not (change := session_change(points))["moved_by"]:
            continue
        parts, total = change["moved_by"], points[-1]["premium"] - points[0]["premium"]
        main = max(parts, key=lambda x: abs(parts[x]))
        said.append(f"The {d.name(k)} {'rose' if total > 0 else 'fell'} by {rupees(abs(total))}, and the largest cause was {names[main]} ({rupees(parts[main])}).")
        rows.append([d.name(k), *(rupees(parts[x]) for x in names), rupees(total)])
    if not rows:
        raise NoData("There are no Greeks for that, so the change can't be split by cause.")
    return " ".join(said[:2]), table(["Option", "NIFTY's move", "Time decay", "Volatility", "Other", "Total"], rows)


def movers(d: Day, q: Query):
    rows = []
    for k, points in d.choose(q).items():
        points = d.within(q, points)
        if len(points) > 1 and points[0]["premium"]:
            first, last = points[0]["premium"], points[-1]["premium"]
            a, b = (max if q.most == "highest" else min)(steps(points), key=lambda s: s[1]["premium"] - s[0]["premium"])
            rows.append(((last / first - 1) * 100, k, first, last, a, b))
    if not rows:
        raise NoData(f"Nothing is saved{d.period(q)}.")
    up = q.most == "highest"
    rows.sort(key=lambda r: r[0], reverse=up)
    change, k, first, last, a, b = rows[0]
    if up == (change > 0) and change:
        lead = f"The {d.name(k)} {'rose' if up else 'fell'}{'' if len(rows) == 1 else ' the most'}{d.period(q)}: from {rupees(first)} to {rupees(last)}, or {percent(change)}."
    else:
        lead = f"{'It' if len(rows) == 1 else 'None of them'} {'did not rise' if up else 'did not fall'}{d.period(q)}. The {d.name(k)} went from {rupees(first)} to {rupees(last)}."
    step = b["premium"] - a["premium"]
    if step and up == (step > 0):
        lead += f" Its largest {'rise' if up else 'fall'} between two saved times was {rupees(abs(step))}, from {a['at']} to {b['at']}."
    return lead, table(["Option", "First", "Last", "Change"], [[d.name(k), rupees(f), rupees(x), percent(c)] for c, k, f, x, *_ in rows[:max(q.count, 5)]]) if len(rows) > 1 else None


def compare(d: Day, q: Query):
    measures = [q.measure] if q.measure and q.measure != "spot" else ["premium", "theta", "gamma", "vega", "iv"]
    q = q.model_copy(update={"right": None} if q.by == "right" else {"group": None, "strike": None})
    chosen = d.choose(q, "page")
    side = (lambda k: "calls" if k[1] == "CE" else "puts") if q.by != "distance" else (lambda k: "ATM" if d.labels[k].startswith("ATM") else "OTM")
    groups = defaultdict(list)
    for k, points in chosen.items():
        groups[side(k)].append(d.within(q, points))
    if len(groups) < 2 or not all(any(g) for g in groups.values()):
        raise NoData("There are not enough saved options for that comparison.")
    a, b = ("ATM", "OTM") if q.by == "distance" else ("calls", "puts")
    rows, said = [], ""
    for m in measures:
        means = {}
        for name, contracts in groups.items():
            values = [value(p, m) for points in contracts for p in points if value(p, m) is not None]
            means[name] = sum(values) / len(values) if values else None
        rows.append([f"{name_of(m)}{' in 15 minutes' if m == 'volume' else ''}, average", show(m, means[a]), show(m, means[b])])
        if q.measure and None not in means.values():
            more = max(means, key=lambda n: abs(means[n]))
            said = f"{name_of(m)} was larger in the {more} options: " if q.by == "distance" else f"{name_of(m)} was larger in {more}: "
            said += f"on average {show(m, means[a])} for {a} and {show(m, means[b])} for {b}{d.period(q)}."
    changes = {}
    for name, contracts in groups.items():
        first, last = (sum(points[i]["premium"] for points in contracts if points) for i in (0, -1))
        changes[name] = (last / first - 1) * 100 if first else None
    rows.append(["Change in total premium", percent(changes[a]), percent(changes[b])])
    if not said:
        said = f"{a[0].upper()}{a[1:]} changed by {percent(changes[a])} and {b} by {percent(changes[b])} in total premium{d.period(q)}."
    return f"{said} This compares {len(chosen)} options.", table(["", a[0].upper() + a[1:], b[0].upper() + b[1:]], rows)


def put_call(d: Day, q: Query):
    at, remark = d.moment(q.model_copy(update={"start": q.end or CLOSE}))
    sums = defaultdict(float)
    for (_, right), points in d.contracts.items():
        for p in points:
            if p["at"] == at:
                sums["oi", right] += p["oi"] or 0
                sums["volume", right] += p["volume"] or 0
    rows = [[name_of(m), num(sums[m, "PE"], 0), num(sums[m, "CE"], 0), num(sums[m, "PE"] / sums[m, "CE"]) if sums[m, "CE"] else "–"] for m in ("oi", "volume")]
    if not sums["oi", "CE"]:
        raise NoData("No open interest is saved for that.")
    strikes = sorted({k for k, _ in d.contracts})
    return (f"The put-call ratio was {rows[0][3]} by open interest at {at}. It counts only the saved strikes, {num(strikes[0], 0)} to "
            f"{num(strikes[-1], 0)}, so it can differ from the ratio for the whole market.{remark if q.end else ''}",
            table(["", "Puts", "Calls", "Ratio"], rows))


def summary(d: Day, q: Query):
    ask = lambda topic, **more: Query(topic=topic, **more)
    left = (d.expiry - d.day).days
    text = (f"NIFTY went from {num(d.spots[0])} to {num(d.spots[-1])}, between {num(min(d.spots))} and {num(max(d.spots))}"
            f"{', which counts as a sideways day' if d.sideways else ''}. "
            + ("It was expiry day." if not left else f"There {'was 1 day' if left == 1 else f'were {left} days'} left to expiry."))
    for topic, more in ((extreme, ask("extreme", measure="gamma")), (decay, ask("decay")), (extreme, ask("extreme", measure="oi"))):
        try:
            text += " " + topic(d, more)[0].split(". ")[0].rstrip(".") + "."  # the first sentence of each
        except NoData:
            pass
    try:
        return text, through_day(d, ask("day", measure="premium"))[1]
    except NoData:
        return text, None


def explain(d: Day, q: Query):
    text, detail = MEANINGS[q.measure], None
    try:
        now, detail = through_day(d, Query(topic="day", measure=q.measure))
        text += f" On {day_name(d.day)}: {now}"
    except NoData:
        pass
    return text, detail


TOPICS = {"extreme": extreme, "value": at_moment, "day": through_day, "decay": decay, "causes": causes, "movers": movers,
          "compare": compare, "pcr": put_call, "summary": summary, "explain": explain}


# Several days

def week(db, day: date, expiry: date | None, q: Query, conf: dict, cal: MarketCalendar):
    if expiry is None:
        if not (loaded := load_chain(db, day)):
            raise NoData(f"No options are saved for {day_name(day)}.")
        expiry = loaded[0]
    if q.measure in ("delta", "volume", "oi"):
        raise NoData(f"The weekly figures don't include {NAMES[q.measure]}. They cover premium, theta, gamma, vega, implied volatility and NIFTY.")
    if q.strike or q.start:
        raise NoData("The weekly figures are daily averages for the at-the-money or out-of-the-money options, not for one strike or time.")
    group = "otm" if (q.group or "").startswith("OTM") else "atm"
    m = q.measure or "theta_percent"
    of = (lambda r: r["spot_last"]) if m == "spot" else (lambda r: r[group][m])
    rows = [r for r in expiry_week(db, expiry, conf, cal) if of(r) is not None]
    if not rows:
        raise NoData(f"No days are saved for the week to {day_name(expiry)}.")
    size = (lambda r: abs(of(r))) if m in ("theta", "theta_percent") else of
    low = q.most == "lowest"
    best = (min if low else max)(rows, key=size)
    word, when = "lowest" if low else "highest", day_name(best["day"])
    options = "the at-the-money options" if group == "atm" else "the out-of-the-money options"
    if m == "theta_percent":
        text = f"Options decayed {'slowest' if low else 'fastest'} on {when}: time took {percent(abs(of(best)))} of the premium of {options} per day."
    elif m == "spot":
        text = f"NIFTY's last saved value was {word} on {when}, at {num(of(best))}."
    else:
        text = f"{name_of(m)} was {word} on {when}, on average {show(m, of(best))} for {options}."
    text += f" This covers the {len(rows)} saved {'day' if len(rows) == 1 else 'days'} of the week to expiry on {day_name(expiry)}"
    text += "." if m == "spot" else ", with calls and puts together."
    return text, table(["Day", "NIFTY", "Premium", "Theta", "Theta share", "Gamma", "Vega", "IV"], [
        [day_name(r["day"]), num(r["spot_last"], 0), *(show(x, r[group][x]) if x != "theta_percent" else percent(r[group][x])
                                                       for x in ("premium", "theta", "theta_percent", "gamma", "vega", "iv"))] for r in rows])


def recorded(db):
    days, expiries = recorded_days(db), recorded_expiries(db)
    if not days:
        raise NoData("No options are saved yet. They are fetched near the close of each trading day.")
    return (f"{len(days)} {'day is' if len(days) == 1 else 'days are'} saved, from {day_name(days[-1])} to {day_name(days[0])}. "
            f"The expiries are {listed([day_name(e) for e in expiries[:6]])}.", None)


def answer(db, q: Query, day: date, expiry: date | None, conf: dict, cal: MarketCalendar) -> dict:
    """The day in the question wins over the day that the page shows. Another day starts from its nearest expiry."""
    if q.day and q.day != day:
        day, expiry = q.day, None
    out = {"kind": "answer", "about": None, "note": None, "table": None, "menu": []}
    if q.topic == "help":
        return out | {"kind": "menu", "text": "I answer questions about the saved NIFTY options: prices, Greeks, decay, volume and open interest. Pick one, or type your own.", "menu": MENU}
    try:
        if q.topic == "recorded":
            out["text"], out["table"] = recorded(db)
        elif q.topic == "week":
            out["text"], out["table"] = week(db, day, expiry, q, conf, cal)
        else:
            d = Day(db, day, expiry, conf, cal)
            out["text"], out["table"] = TOPICS[q.topic](d, q)
            out["about"] = f"{day_name(d.day)}, expiry {day_name(d.expiry)}"
            if d.source == "model" and (q.measure in GREEKS or q.topic in ("decay", "causes", "compare", "summary") or q.measure is None and q.topic in ("value", "day")):
                out["note"] = "The Greeks are estimates from the option prices of that time."
    except NoData as e:
        saved = recorded_days(db)[:4]
        chips = [[day_name(x), f"Summary of {day_name(x)}"] for x in saved if x != day]
        return out | {"kind": "no_data", "text": str(e), "menu": [{"title": "Saved days", "items": chips}] if chips else []}
    return out


def out_of_bounds(words: list[str]) -> dict:
    """The reply to anything that isn't about the saved options."""
    text = "That question is out of bounds for me. I only answer from the saved NIFTY options data."
    if words:
        text += f" I couldn't place: {', '.join(words[:5])}."
    return {"kind": "out_of_bounds", "text": text + " You can ask one of these instead.", "about": None, "note": None, "table": None, "menu": MENU}
