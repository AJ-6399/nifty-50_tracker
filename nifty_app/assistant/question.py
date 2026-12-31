"""Turn a question into a Query with fixed rules. Words that aren't understood are never skipped silently."""
from __future__ import annotations

import re
from datetime import date, timedelta
from difflib import get_close_matches
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Topic = Literal["extreme", "value", "day", "decay", "causes", "movers", "compare", "week", "summary", "pcr",
                "explain", "recorded", "help", "outside"]
Measure = Literal["premium", "iv", "delta", "gamma", "theta", "vega", "volume", "oi", "spot"]
CLOCK = r"^(09|1[0-5]):[0-5]\d$"


class Query(BaseModel):
    """Everything that can be asked. Whatever doesn't fit in here is out of bounds."""
    model_config = ConfigDict(extra="forbid")
    topic: Topic
    measure: Measure | None = None
    most: Literal["highest", "lowest"] | None = None
    right: Literal["CE", "PE"] | None = None
    group: Literal["ATM", "OTM", "OTM1", "OTM2", "OTM3"] | None = None  # distance from the first NIFTY price of the day
    strike: float | None = Field(None, ge=1000, le=200000)
    start: str | None = Field(None, pattern=CLOCK)  # the same start and end mean one moment
    end: str | None = Field(None, pattern=CLOCK)
    day: date | None = None                         # empty: the day that the page shows
    by: Literal["right", "distance"] | None = None  # what to compare: calls with puts, or ATM with OTM
    count: int = Field(1, ge=1, le=10)


class NotUnderstood(Exception):
    def __init__(self, words: list[str]):
        self.words = words


OPEN, CLOSE = "09:15", "15:30"
MONTHS = {m: n for n, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
WEEKDAYS = "monday tuesday wednesday thursday friday saturday sunday".split()

MEASURES = {  # tried in this order, so that "open interest" is taken before "open"
    "oi": r"open interests?|oi", "iv": r"implied volatility|volatility|ivs?|vol",
    "volume": r"volumes?|traded|active|activity|busiest", "gamma": r"gammas?", "delta": r"deltas?",
    "theta": r"thetas?", "vega": r"vegas?", "premium": r"premiums?|prices?|ltp", "spot": r"nifty(?: ?50)?|spot|index|underlying"}
HIGHEST = r"highest|maximum|max|peak(?:ed)?|most|more|biggest|largest|greatest|top|higher|high|fastest|faster|busiest|best"
LOWEST = r"lowest|minimum|min|least|less|smallest|bottom|lower|low|slowest|slower|worst"
FALLS = r"los[et]s?|losing|loss|losers?|fell|falls?|fallen|falling|drop(?:s|ped)?|crash(?:ed)?|declined?|decreased?"
RISES = r"gain(?:s|ed|ers?)?|ris(?:e|es|en|ing)|rose|jump(?:ed)?|winners?|increased?"
TOPICS = {
    "decay": r"decay(?:s|ed|ing)?|erosion|eroded?|time value",
    "causes": r"why|causes?|caused|reasons?|drove|what moved|made",
    "week": r"weekly|weeks?|which days?|what day|day by day|each day|every day|daily|(?:till|until|to|before) expiry",
    "summary": r"summary|summari[sz]e|overview|recap|what happened|sideways",
    "compare": r"compared?|comparison|versus|vs|difference|than",
    "recorded": r"(?:which|what) (?:days?|dates?) (?:are|is|were|do you have|have been) (?:recorded|available|saved)|recorded|available|saved|which expir(?:y|ies)|which dates?",
    "help": r"hi|hello|hey|help|menu|thanks?|thank you|what can you do|what can i ask",
}
FILLER = set("""a about all also am an and any are around as at be been being between by can contract contracts could day did do does
during each every find for from get give given go had happen happened has have how i in is it its itself just know last let
list make many me moment much my near now of on one ones only option options or our out over please point pointed points question
rupees s same saw see session show so some strike strikes tell that the their them then there these they this those time times to trading
u until up us value values was we were what when where which while who with you your change changed changes changing move moved
moves move went behave behaved level levels number numbers rate reach reached date today's looked look looks like say right
average mean total through throughout hour hours across within exactly happening occurred occur come came expiry expiring nearest side sides both""".split())
_patterns = " ".join([*MEASURES.values(), HIGHEST, LOWEST, *TOPICS.values()])
KNOWN = sorted({w for text in (_patterns, _patterns.replace("s?", "")) for w in re.findall(r"[a-z]{4,}", text)}  # one and many
    | {"call", "calls", "puts", "ratio", "money", "morning", "afternoon", "yesterday", "between", "greeks", *WEEKDAYS})


class Words:
    """The question, from which each understood part is taken out until nothing should be left."""

    def __init__(self, text: str):
        text = re.sub(r"[’']s\b", "", text.lower())
        text = re.sub(r"(?<=\d),(?=\d{3})", "", text)            # 25,000 is 25000
        text = re.sub(r"[^a-z0-9.:/ -]", " ", text)
        text = re.sub(r"(?<!\d)[.:/-]|[.:/-](?!\d)", " ", text)  # keep dots and dashes only inside numbers
        self.text = " ".join(map(self.spell, text.split()))

    @staticmethod
    def spell(word: str) -> str:
        """Correct a small slip such as "gama", but only when nearly every letter agrees."""
        if len(word) < 4 or word in FILLER or word in KNOWN or not word.isalpha():
            return word
        close = [w for w in get_close_matches(word, KNOWN, 3, 0.86) if w[0] == word[0]]
        return close[0] if close else word

    def take(self, pattern: str) -> re.Match | None:
        found = re.search(rf"(?<![\w.])(?:{pattern})(?![\w])", self.text)
        if found:
            self.text = f"{self.text[:found.start()]} | {self.text[found.end():]}"  # | keeps the parts on each side apart
        return found

    def take_all(self, pattern: str) -> int:
        n = 0
        while self.take(pattern):
            n += 1
        return n

    def left(self) -> list[str]:
        return [w for w in self.text.split() if w != "|" and w not in FILLER]


def read_day(w: Words, today: date) -> date | None:
    def valid(year, month, day):
        try:
            return date(year, month, day)
        except ValueError:
            raise NotUnderstood([f"{day}/{month}"]) from None

    def recent(month, day, year):  # without a year, the latest such day that has been
        if year:
            return valid(int(year), month, int(day))
        found = valid(today.year, month, int(day))
        return found if found <= today else valid(today.year - 1, month, int(day))

    if m := w.take(r"(\d{4})-(\d{1,2})-(\d{1,2})"):
        return valid(*map(int, m.groups()))
    if m := w.take(rf"(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? {MONTH}(?: (\d{{4}}))?"):
        return recent(MONTHS[m[2]], m[1], m[3])
    if m := w.take(rf"{MONTH} (\d{{1,2}})(?:st|nd|rd|th)?(?: (\d{{4}}))?"):
        return recent(MONTHS[m[1]], m[2], m[3])
    if m := w.take(r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{4}))?"):
        return recent(int(m[2]), m[1], m[3])
    if w.take(r"today"):
        return today
    if w.take(r"yesterday"):
        return today - timedelta(days=1)
    if m := w.take(rf"(?:last )?({'|'.join(WEEKDAYS)})"):
        return today - timedelta(days=(today.weekday() - WEEKDAYS.index(m[1])) % 7)
    return None


def as_clock(hour: str, minute: str | None, half: str | None) -> str:
    h = int(hour)
    if half == "pm" and h < 12 or not half and h < 7:  # the market is open from 9 to 4, so 2 means 14:00
        h += 12
    out = f"{h:02}:{minute or '00'}"
    if not "09:00" <= out <= "15:59" or int(minute or 0) > 59:
        raise NotUnderstood([out])
    return min(max(out, OPEN), CLOSE)


def read_times(w: Words) -> tuple[str | None, str | None]:
    t = r"(\d{1,2})(?:[:.](\d{2}))? ?(am|pm)?"
    if m := w.take(rf"(?:between|from) {t} (?:and|to|till|until) {t}"):
        return tuple(sorted((as_clock(*m.groups()[:3]), as_clock(*m.groups()[3:]))))
    exact = r"(\d{1,2})(?:[:.](\d{2}) ?(am|pm)?| ?(am|pm)| ?o ?clock)"  # a bare number is a time only after a word such as "at"
    for word, make in ((r"after|since|past", lambda c: (c, CLOSE)), (r"before|until|till|by", lambda c: (OPEN, c)), (r"at|around", lambda c: (c, c))):
        if m := w.take(rf"(?:{word}) {t}"):
            return make(as_clock(*m.groups()))
    if m := w.take(exact):
        return (as_clock(m[1], m[2], m[3] or m[4]),) * 2
    for pattern, times in ((r"morning", (OPEN, "12:00")), (r"afternoon", ("12:00", CLOSE)), (r"first hour", (OPEN, "10:15")),
                           (r"last hour", ("14:30", CLOSE)), (r"(?:at |the )*open(?:ing)?", (OPEN, OPEN)),
                           (r"(?:at |the )*clos(?:e|ing)|end of (?:the )?day", (CLOSE, CLOSE))):
        if w.take(pattern):
            return times
    return None, None


def read(question: str, today: date, previous: Query | None = None) -> Query:
    """Raises NotUnderstood with the words that don't belong to a question about the saved options."""
    w = Words(question)
    given: dict = {}
    continues = bool(w.take(r"^(?:and|what about|how about|same)"))
    explains = bool(w.take(r"what (?:is|are|does)(?: the)?(?: meaning of)?|meaning|define|definition|explain"))
    topics = [t for t in ("recorded", "week", "causes", "decay", "summary", "help") if w.take_all(TOPICS[t])]
    given["day"] = read_day(w, today)
    ratio = w.take(r"pcr|put[ -]call ratio|put to call ratio")
    w.take_all(r"nifty(?: ?50)?(?= (?:options?|calls?|puts?|atm|otm))")  # "NIFTY options" isn't a question about the index
    if m := w.take(r"(\d{5})(?: ?(ce|pe))?"):
        given["strike"] = float(m[1])
        given["right"] = m[2].upper() if m[2] else None
    greeks = w.take_all(r"greeks?")
    measures = [m for m, pattern in MEASURES.items() if w.take_all(pattern)]
    if len(measures) > 1 and "spot" in measures:   # "gamma when NIFTY ..." is about gamma
        measures.remove("spot")
    if len(measures) > 1 and "premium" in measures and "decay" in topics:
        measures.remove("premium")
    given["start"], given["end"] = read_times(w)
    if m := w.take(r"top (\d{1,2})|(\d{1,2}) (?=highest|lowest|biggest|largest|most)"):
        given["count"] = int(m[1] or m[2])
        if not 1 <= given["count"] <= 10:
            raise NotUnderstood([m[0].strip()])
        given["most"] = "highest" if m[1] else None
    atm = w.take_all(r"at the money|atm")
    otm = w.take(r"(?:otm|out of the money) ?([1-3])?")
    calls, puts = w.take_all(r"calls?|ce"), w.take_all(r"puts?|pe")
    falls, rises = w.take_all(FALLS), w.take_all(RISES)
    high, low = w.take_all(HIGHEST), w.take_all(LOWEST)
    compares = w.take_all(TOPICS["compare"]) or (atm and otm) or (calls and puts and re.search(r"\bor\b", w.text))
    if left := w.left():
        raise NotUnderstood(left)
    if len(measures) > 1:
        raise NotUnderstood([f"{' and '.join(measures)} in one question"])

    given["measure"] = measures[0] if measures else None
    if calls and puts:
        given["right"] = None
    elif calls or puts:
        given["right"] = "CE" if calls else "PE"
    if not (atm and otm) and (atm or otm):
        given["group"] = "ATM" if atm else f"OTM{otm[1] or ''}"
    if high or low:
        given["most"] = "highest" if high else "lowest"
    if (falls or rises) and not topics and not compares:
        topics, given["most"] = ["movers"], "lowest" if falls else "highest"
        if given["measure"] not in (None, "premium"):
            topics = ["day"]                       # "how much did gamma fall" is about gamma itself

    given = {k: v for k, v in given.items() if v is not None}
    if given.get("measure") is None and not (topics or greeks or ratio or compares) or continues:
        if previous and given and previous.topic not in ("help", "outside"):  # "and for puts?" changes one part of the last question
            old = previous.model_dump(exclude_none=True)
            if "strike" in given:
                old.pop("group", None)
            if "group" in given:
                old.pop("strike", None)
            if topics or greeks or ratio or compares:
                old.pop("topic")
                old.pop("measure", None)
            if "start" in given and given["start"] == given["end"] and old.get("topic") in ("extreme", "day"):
                old["topic"] = "value"
            if "most" in given and old.get("topic") in ("value", "day"):
                old["topic"] = "extreme"
            given = old | given
    filters = {"strike", "start", "day", "right", "group", "most"} & given.keys()

    if ratio:
        topic = "pcr"
    elif "week" in topics:                         # "which day did options decay most" is a question about the week
        topic = "week"
    elif topics:
        topic = topics[0]
    elif "topic" in given:
        topic = given["topic"]
    elif compares:
        topic = "compare"
    elif explains and "measure" in given and not filters:
        topic = "explain"
    elif "most" in given:
        topic = "extreme"
        given.setdefault("measure", "premium")
    elif "start" in given and given["start"] == given["end"]:
        topic = "value"
    elif "measure" in given or greeks or filters:
        topic = "day"
    else:
        topic = "help"
    if topic == "compare":
        given["by"] = "distance" if atm and otm else given.get("by", "right")
    return Query(**given | {"topic": topic})
