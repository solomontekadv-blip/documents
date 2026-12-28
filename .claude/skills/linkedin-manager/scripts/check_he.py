"""בדיקה מקומית של טקסט עברי. הממצאים מתייחסים לקלט המקורי."""
import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

LIMITS = dict(post=3000, comment=1250, reply=1250, invite=200,
              headline=220, about=2600, carousel=None, dm=None)
MUST, REVIEW = "חובה", "לבדיקה"
URL = re.compile(r"(?i)(?:https?://|www\.)[^\s<>\"״“”„]+|(?<![\w@])(?:[\w-]+\.)+(?:com|org|net|co\.il|io|ai|il)(?:/[^\s<>\"״“”„]*)?\b")
MARKS = r"\u0591-\u05bd\u05bf\u05c1\u05c2\u05c4\u05c5\u05c7"
PREFIX = rf"(?<![\w{MARKS}])ו?(?:כש|מש|ש)?[בלכמ]?ה?"
END = rf"(?![\w{MARKS}])"
PLACE = re.compile(r"\{\{.*?\}\}", re.S)
BRACKET = re.compile(r"\[[^\[\]\r\n]*\](?!\()")
QUOTES = {'"': '"', '״': '״', '“': '”', '„': '“', '‘': '’', "'": "'"}
EMOJI = re.compile(r"[\U0001f000-\U0001faff\u2300-\u23ff\u2600-\u27bf\u2194-\u21ff\u2b00-\u2bff\u3030\u303d\u3297\u3299\u00a9\u00ae\u2122]")


def words(options):
    return re.compile(PREFIX + "(?:" + "|".join(map(re.escape, options)) + ")" + END)


def load_phrases():
    path = Path(__file__).with_name("phrases_he.json")
    try:
        groups = json.loads(path.read_text(encoding="utf-8"))
        suggestions = {phrase: tip for group in groups.values() for phrase, tip in group.items()}
        pattern = re.compile(PREFIX + "(" + "|".join(
            map(re.escape, sorted(suggestions, key=len, reverse=True))) + ")" + END)
        return pattern, suggestions
    except (OSError, ValueError, AttributeError):
        print("קובץ phrases_he.json חסר או לא קריא. הבדיקה תימשך בלי רשימת הביטויים.",
              file=sys.stderr)
        return None, {}


def outside_quotes(text):
    # מסווים רק זוגות סגורים ושומרים על המיקומים בטקסט המקורי.
    masked = list(text)
    pending = {}
    for i, c in enumerate(text):
        if c not in QUOTES and c not in QUOTES.values():
            continue
        if 0 < i < len(text)-1 and text[i-1].isalpha() and text[i+1].isalpha():
            continue
        if c in pending:
            start = pending.pop(c)
            masked[start:i+1] = "\0" * (i+1-start)
        elif c in QUOTES:
            pending[QUOTES[c]] = i
    return "".join(masked)


def suspicious(s, i):
    c = s[i]
    if c in "\n\r\t\u200e\u200f":
        return False
    if c == "\u200d":
        j = i - 1
        while j >= 0 and s[j] in "\ufe0f\ufe0e":
            j -= 1
        if j >= 0 and EMOJI.fullmatch(s[j]) and EMOJI.match(s, i + 1):
            return False
    return (unicodedata.category(c) in ("Cf", "Cc", "Zl", "Zp")
            or c in "\u034f\u115f\u1160\u3164\uffa0\u2800")


def analyze(s, kind, address):
    findings = []

    def add(pos, value, reason, level=REVIEW):
        findings.append(dict(line=s.count("\n", 0, pos) + 1, snippet=value[:90],
                             reason=reason, level=level))

    limit = LIMITS[kind]
    if limit and len(s) > limit:
        add(limit, s[limit:limit+35], f"אורך הטקסט {len(s)} תווים, המגבלה {limit}", MUST)
    for i, c in enumerate(s):
        if suspicious(s, i):
            add(i, s[max(0, i-8):i] + f"<U+{ord(c):04X}>" + s[i+1:i+9],
                "תו בלתי נראה חשוד", MUST)

    links = list(URL.finditer(s))
    clean = URL.sub(lambda m: "\0" * len(m[0]), s)
    if links:
        add(links[0].start(), links[0][0], "יש קישור בגוף. ודאו שהוא נכון ונחוץ")
    for m in PLACE.finditer(s):
        add(m.start(), m[0], "מציין מקום שלא מולא", MUST)
    brackets = [m for m in BRACKET.finditer(clean)
                if not re.fullmatch(r"\[\d+(?:,\s*\d+)*\]", m[0])]
    if brackets:
        add(brackets[0].start(), brackets[0][0],
            f"סוגריים מרובעים ({len(brackets)}). בדקו אם נועדו להישאר בטקסט")

    phrase_pattern, tips = load_phrases()
    if phrase_pattern:
        for m in phrase_pattern.finditer(clean):
            add(m.start(), m[0], "ביטוי שחוק או רשמי מדי. " + tips[m[1]])

    patterns = [
        (re.compile("[\u2013\u2014]"), "מקף ארוך"),
        (re.compile(PREFIX + r"(?:מסכימים|מה דעתכם)\s*\?"), "שאלת פיתיון"),
        (re.compile(PREFIX + r"לא רק\s+[^.!?\n\0]+?\s+אלא גם\s+[^\s\0]+"), "מבנה כפול"),
    ]
    if address == "plural":
        singular = words(("אתה", "שלך", "תרצה", "תרצי", "אותך", "אצלך",
                          "תוכלי", "תוכל", "בשבילך"))
        for m in singular.finditer(outside_quotes(clean)):
            add(m.start(), m[0], "פנייה ביחיד")
    if kind in ("comment", "reply"):
        patterns.append((re.compile(r"^\s*(?:פוסט מעולה|מסכים לגמרי|מסכימה לגמרי)" + END),
                         "פתיח תגובה ריק"))
    for pattern, reason in patterns:
        for m in pattern.finditer(clean):
            add(m.start(), m[0], reason)
    first = s.partition("\n")[0].rstrip("\r")
    if kind == "post" and len(first) > 140:
        add(0, first, "שורה ראשונה מעל 140 תווים")
    tags = list(re.finditer(r"(?<!\w)#\w+", clean))
    if len(tags) > 3:
        add(tags[3].start(), tags[3][0], "יותר משלושה האשטגים")
    sentences = list(re.finditer(r"[^\s.!?]+[^.!?\n]*", clean.replace("\0", " ")))
    lengths = [len(m[0].split()) for m in sentences]
    if len(lengths) >= 4 and max(lengths) - min(lengths) <= 1:
        add(sentences[0].start(), sentences[0][0], "כל המשפטים באורך דומה")
    return sorted(findings, key=lambda f: f["line"])


def fix(s):
    # אין לשנות כתובות, אימוג׳י, מרכאות או סימני פיסוק שתלויים בהקשר.
    return "".join(" " if c in "\u00a0\u202f" else c
                   for i, c in enumerate(s) if not suspicious(s, i))


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", metavar="FILE")
    p.add_argument("--type", choices=LIMITS, required=True)
    p.add_argument("--address", choices=("plural", "singular"), default="plural")
    p.add_argument("--json", action="store_true")
    p.add_argument("--fix", metavar="OUT", help="כתיבת עותק חדש בלבד")
    args = p.parse_args()
    try:
        raw = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
        s = raw.decode("utf-8")
        if not s.strip():
            raise ValueError("הקלט ריק")
        findings = analyze(s, args.type, args.address)
        if args.fix:
            with Path(args.fix).open("xb") as out:
                out.write(fix(s).encode("utf-8"))
    except (OSError, ValueError) as e:
        print(f"שגיאת קלט או פלט {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(findings, ensure_ascii=False))
    else:
        for f in findings:
            print("{level} | שורה {line} | {snippet} | {reason}".format(**f))
        if not findings:
            print("לא נמצאו הערות")
    return int(any(f["level"] == MUST for f in findings))


if __name__ == "__main__":
    sys.exit(main())
