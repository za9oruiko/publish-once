"""What code can check about a text that a language model has written.

A model that writes well also invents well. Whether a figure is in the source, and how much of the text is
copied, are questions that need no second model.
"""

import re
from dataclasses import dataclass

GAP = r"[\s\u00a0\u202f-]*"
GROUPED = r"\d{1,3}(?:[.,\u00a0\u202f ]\d{3})+(?:[.,]\d+)?(?!\d)"  # 1 632 or 1,632.5
ONES = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine"]
TEENS = ["ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen"]
TEENS += ["eighteen", "nineteen"]
TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
VALUE = {"a": 1, "an": 1} | dict(zip([*ONES, *TEENS], range(1, 20), strict=True))
VALUE |= dict(zip(TENS, range(20, 100, 10), strict=True))
ONE = "|".join(ONES)
NUMERAL = rf"(?:{'|'.join(TENS)})(?:[ -](?:{ONE}))?|{'|'.join([*TEENS, *ONES[1:]])}"
SCALE = "hundred|dozen|thousand|million|billion|trillion"
SHORT = {"k": "thousand", "m": "million", "mn": "million", "b": "billion", "bn": "billion", "tn": "trillion"}
UNIT = (
    r"%|per ?cent|percentage points?|pp|€|euros?|\$|(?:US )?dollars?|£|pounds?|francs?|times|x|tonnes?|tons?"
    r"|kilos?|kilogram(?:me)?s?|lit(?:re|er)s?|barrels?|hectares?|(?:square )?(?:kilo)?met(?:re|er)s?|miles?"
    r"|minutes?|hours?|days?|weeks?|months?|years?"
    r"|(?-i:[kMGT]?(?:Wh?|t)|[kMGT]B|k?g|[kcm]?m[²³23]?|ha|[mh]?l|°C)"
)
SAME = {
    "percent": "%", "per cent": "%", "pp": "percentage point", "euro": "€", "eur": "€", "dollar": "$",
    "usd": "$", "pound": "£", "gbp": "£", "franc": "CHF", "chf": "CHF", "x": "time", "t": "tonne",
    "kilo": "kg", "kilogram": "kg", "kilogramme": "kg", "kilometre": "km", "kilometer": "km", "hectare": "ha",
    "us dollar": "$", "square kilometre": "km²", "square kilometer": "km²", "km2": "km²",
    "square metre": "m²", "square meter": "m²", "m2": "m²",
}  # fmt: skip
FIGURE = re.compile(
    rf"(?:(?P<before>[€$£]|\b(?:EUR|USD|GBP|CHF)\b){GAP})?"
    rf"(?:(?P<digits>{GROUPED}|\d+(?:[.,]\d+)?)|\b(?P<word>{NUMERAL}|(?:an?|one)(?=[ -](?:{SCALE}|per)))\b)"
    rf"(?:(?P<short>{'|'.join(SHORT)})(?!\w)|{GAP}(?P<scale>{SCALE}|mn|bn|tn)(?!\w))?"
    rf"(?:{GAP}(?P<unit>{UNIT})(?!\w))?",
    re.I,
)
# Figures without a number are easily made up. But a quarter can be a date, and a third can follow a second.
ORDINAL = "consecutive|successive|straight|year|month|week|day|time|country|party|package|case|round"
SAID = re.compile(
    rf"(?:\b|(?<=\d))(?:Q[1-4]|(?:first|second|third|fourth) quarter"
    rf"|half|halves|halved|twice(?: (?:a|every|per))?|(?:double|triple|quadruple)[ds]?|(?:doubl|tripl)ing"
    rf"|(?:{ONE}|ten|hundred)fold|(?:{SCALE})s|(?:several|some|many|a few) (?:{SCALE})"
    rf"|(?:a|{ONE})[ -](?:third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)s?\b(?! (?:{ORDINAL})\b)"
    rf"|(?:a|one)[ -]quarter of|(?-i:Quarter of)|(?<=by )(?:a|one)[ -]quarter|(?:two|three)[ -]quarters"
    rf"|every (?:other|second|third|fourth|fifth|tenth)"
    rf"|(?<![\d.,€$£])(?:\d|{NUMERAL}|one) (?:in|out of) (?:every )?(?:\d\d?|{NUMERAL})(?!{GAP}\d|[.,]\d))\b",
    re.I,
)
QUARTERS = {"q1": "first quarter", "q2": "second quarter", "q3": "third quarter", "q4": "fourth quarter"}
SOON_WRONG = re.compile(
    r"\b((?:this|last|next) (?:year|month|week|quarter|spring|summer|autumn|winter)"
    r"|today|yesterday|tomorrow)\b",
    re.I,
)
WORN = re.compile(
    r"\b(game.changer|unlock\w*|unleash\w*|revolutioni[sz]\w*|delve\w*|in today's|fast.paced|ever.evolving"
    r"|seamless\w*|leverag\w+|elevate\w*|dive in|let that sink in|here's the thing|not just)\b",
    re.I,
)
MAY_COPY = 9  # words in a row; names of offices and dates are often longer than one would think


@dataclass(frozen=True)
class Figure:
    number: str
    scale: str  # thousand, million …
    unit: str
    sentence: str
    start: int  # in the sentence
    end: int

    @property
    def says_something(self) -> bool:
        """“The 3 biggest since 2024” has no figure of that kind."""
        return bool(self.scale or self.unit) or not re.fullmatch(r"\d|(19|20)\d\d", self.number)

    @property
    def points_back(self) -> bool:
        """“The two” are things that were just named."""
        before = self.sentence[: self.start].lower()
        return before.endswith(("the ", "these ", "those ")) and self.sentence[self.start].isalpha()

    @property
    def written(self) -> str:
        return self.sentence[self.start : self.end]

    def backs(self, other: "Figure") -> bool:
        """The other one may leave out the unit, but it may not have another one."""
        same = (self.number, self.scale) == (other.number, other.scale)
        return same and other.unit in ("", self.unit)

    def __str__(self) -> str:
        return " ".join(filter(None, (self.number, self.scale, self.unit)))


def figures(text: str) -> list[Figure]:
    """Every figure, written in one way: 1 632, 1,632 and 1632 are the same, and so are seven and 7."""
    found = []
    for sentence in sentences(text):
        said = [match.span() for match in SAID.finditer(sentence)]
        for match in FIGURE.finditer(sentence):
            if any(match.start() < end and start < match.end() for start, end in said):
                continue
            scale = (match["short"] or match["scale"] or "").lower()
            scale = SHORT.get(scale, scale)
            unit = one_name(match["before"] or match["unit"] or "")
            if re.fullmatch(r"(19|20)\d\d", match["digits"] or "") and unit != "%":
                unit = ""  # “in 2025 euro area exports”
            found.append(Figure(number_of(match), scale, unit, sentence, *match.span()))
    return found


def number_of(match: re.Match) -> str:
    if match["word"]:
        return str(sum(VALUE[part] for part in re.split("[ -]", match["word"].lower())))
    number = re.sub(r"[.,\u00a0\u202f ](?=\d{3}(?!\d))", "", match["digits"]).replace(",", ".")
    return number.rstrip("0").rstrip(".") if "." in number else number


def one_name(unit: str) -> str:
    """Tonnes, tonne and t are the same. MW and GW are not, and neither are Mt and mt."""
    lower = unit.lower()
    lower = lower.removesuffix("s") if len(lower) > 3 else lower
    if lower in SAME:
        return SAME[lower]
    return lower if len(unit) > 3 else unit


def one_form(said: str) -> str:
    """A third is one third, one in five is 1 out of 5, and Q3 is the third quarter."""
    said = QUARTERS.get(said.lower(), said.lower())
    said = re.sub(r"^(?:several|some|many|a few) (\w+)$", r"\1s", said)
    said = re.sub(r" (?:in|out of) (?:every )?", " in ", said)
    said = re.sub(r"^twice (?:every|per)$", "twice a", said)
    return " ".join(str(VALUE.get(part, part)) for part in re.split("[ -]", said)).removeprefix("1 ")


def evidence(text: str, source: str) -> list[dict]:
    """The sentences of the source that the figures come from."""
    known, proofs = figures(source), {}
    for figure in figures(text):
        same = [each for each in known if each.backs(figure)]
        if same and figure.says_something:
            about = set(words(figure.sentence))  # the same figure can stand in several sentences
            best = max(same, key=lambda each: len(about & set(words(each.sentence))))
            proofs.setdefault(best.sentence, set()).add((best.start, best.end))
    return [{"sentence": each, "marks": sorted(marks)} for each, marks in proofs.items()]


def sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ\d€])|\n+", text) if part.strip()]


def invented(text: str, source: str) -> list[str]:
    """Figures the source does not have, or has with another unit."""
    known, wrong = figures(source), []
    for figure in figures(text):
        if not figure.points_back and not any(each.backs(figure) for each in known):
            others = {f"“{each.written}”": True for each in known if each.number == figure.number}
            only = f", only {' and '.join(others)}" if others else ""
            wrong.append(f"“{figure.written}” is not in the source{only}")
    said = {one_form(match[0]) for match in SAID.finditer(source)}
    wrong += [f"“{m[0]}” is not in the source" for m in SAID.finditer(text) if one_form(m[0]) not in said]
    return list(dict.fromkeys(wrong))


def soon_wrong(text: str) -> list[str]:
    """A post goes out days after its source was written."""
    return [f"“{match[0]}” will be wrong when the post goes out" for match in SOON_WRONG.finditer(text)]


def words(text: str) -> list[str]:
    return re.findall(r"[\w%€$]+(?:[.,'’-]\w+)*", text.casefold())


def copied(text: str, source: str) -> str:
    """The longest run of words that stands in the source in the same order."""
    ours, theirs = words(text), words(source)
    lengths, best, end = [0] * (len(theirs) + 1), 0, 0
    for i, word in enumerate(ours):
        row = [0] * (len(theirs) + 1)
        for j, other in enumerate(theirs):
            if word == other:
                row[j + 1] = lengths[j] + 1
                if row[j + 1] > best:
                    best, end = row[j + 1], i + 1
        lengths = row
    return " ".join(ours[end - best : end])


def worn(text: str) -> list[str]:
    return [f"“{match[0]}” is a worn phrase" for match in WORN.finditer(text)]
