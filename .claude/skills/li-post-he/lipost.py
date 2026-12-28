#!/usr/bin/env python3
"""
lipost.py - lint a LinkedIn text post and show exactly what the feed shows
before "...עוד" / "...see more".

LinkedIn shows roughly the first 210 characters on desktop and 140 on mobile,
then hides the rest behind a tap. Almost every post that fails, fails there:
the hook is in paragraph two, line 1 ends with a question nobody asked, or
the post opens on a hashtag. This prints the mobile window as a box so you
can read it the way a scrolling stranger does, then checks the things worth
checking on LinkedIn specifically: length band, hook alone on line 1, white
space, no links in the body, one ask, three hashtags at most, a disclaimer
line when the post explains law.

Hebrew: hashtags in Hebrew or mixed (#דיני_משפחה) are counted, Hebrew calls to
action (כתבו בתגובות, שמרו, שתפו, עקבו, ספרו לי, שלחו הודעה, הקישור בתגובה
הראשונה) are counted as asks, and --keywords takes Hebrew phrases the way
Israelis type them, matched with or without a prefix. If ethics.py sits in the
same folder, the post is also run through it in general context: a one-line
summary plus any FAIL/REVIEW codes, and an ethics FAIL makes the verdict FIX.

The cut points are approximations. They move with the device, the font and
where your line breaks fall, which is exactly why you want a margin rather
than a hook engineered to end at 140.

Usage
  python3 lipost.py post.txt
  python3 lipost.py post.txt --keywords "הסכם ממון,עורך דין גירושין"
  python3 lipost.py post.txt --sponsored
  python3 lipost.py post.txt --json
"""

import argparse
import json
import os
import re
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run from any folder, even with python3 -I
import hebtext as he

try:                                     # the compliance gate, when it is here
    import ethics                        # noqa: E402
except Exception:
    ethics = None

LIMIT = 3000             # LinkedIn's hard limit for a text post.
CUT_DESKTOP = 210        # Roughly where desktop shows "...see more".
CUT_MOBILE = 140         # Roughly where the phone does. The stricter one.
SHORT = 400              # Under this reads as a thought, not a post.
LONG = 2000              # Over this has to earn every line.
SWEET = (900, 1300)      # The working range for a text post.
HASHTAG_LIMIT = 3        # Three at most, at the bottom, real topics only.
HASHTAG_WALL = 6         # From here it is a wall and reads as spam.
PARA_WALL = 4            # A paragraph of this many lines is a wall.

HASHTAG_RE = re.compile(r"(?:^|\s)(#[A-Za-z0-9_]+)")
HASHTAG_HE_RE = re.compile(r"(?:^|\s)(#[A-Za-z0-9_\u05d0-\u05ea]*[\u05d0-\u05ea][A-Za-z0-9_\u05d0-\u05ea]*)")
MENTION_RE = re.compile(r"(?:^|\s)(@[A-Za-z0-9_.\u05d0-\u05ea]+)")
LINK_RE = re.compile(r"https?://\S+|\bwww\.\S+|\b[a-z0-9-]+\.(?:com|co\.il|co|io|net|org|ai|app|law)/\S*",
                     re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF☀-➿←-⇿️]")
CONCRETE_RE = re.compile(r"\$\s?\d|\b\d[\d,.]*\b|(?<!^)\b[A-Z][a-z]{2,}\b", re.MULTILINE)

# A post that explains law should carry one line saying it is general
# information. These are the words that say so, and the words that say the
# post is about law in the first place.
DISCLAIMER_RE = re.compile(r"מידע\s+כללי|(?:לא|אינו|אינה|איננו)\s+(?:מהוו[הא]\s+)?ייעוץ|not legal advice|general information",
                           re.IGNORECASE)
# Words that mean the post is explaining how the law works, not only naming the field.
EXPLAINER_RE = re.compile(r"(?<![א-ת])(?:[ובלמשכה]{1,3})?(?:חוק|סעיף|תקנה|פסיקה|הפסיקה|זכאי|זכאית|זכאים|חובה|אסור|מותר|תוקף|הליך|ההליך|שלבים|מסמכים|נוטריון|אישור\s+בית|קובע|קובעת|נדרש|נדרשת)(?![א-ת])")
LEGAL_RE = re.compile(r"(?<![א-ת])(?:[ובלמשכה]{1,3})?(?:הסכם|גירושין|גירושים|משמורת|מזונות|צוואה|ירושה|תביעה|חוק|פסק|בית\s+(?:ה)?משפט|בית\s+(?:ה)?דין|רבני|הסדרי\s+שהות|חלוקת\s+רכוש|איזון\s+משאבים|כתובה|גט)(?![א-ת])")

ASKS = [
    (re.compile(r"(?i)\bcomment (?:the word |\")?[A-Z0-9]{2,}\b"), "comment a keyword"),
    (re.compile(r"(?i)\b(?:dm|message) me\b"), "DM me"),
    (re.compile(r"(?i)\bsave (?:this|it)\b"), "save this"),
    (re.compile(r"(?i)\b(?:share|repost) (?:this|it)\b"), "share this"),
    (re.compile(r"(?i)\bfollow (?:me|for)\b"), "follow"),
    (re.compile(r"(?i)\blink in (?:the )?(?:first )?comment"), "link in first comment"),
    (re.compile(r"(?i)\btell me\b|\bwhat would you\b|\bwhich one\b"), "answer a question"),
]

_P = r"(?<![\w])(?:ו)?"
ASKS_HE = [
    (re.compile(_P + r"(?:כתבו|תכתבו|הגיבו|תגיבו|כתבי|תכתבי|כתוב|תכתוב)\s+(?:לי\s+)?(?:את\s+(?:ה)?מילה\s+)?"
                r"[\"'״]?[\w\u05d0-\u05ea]{2,}[\"'״]?\s+(?:\S+\s+){0,2}?(?:בתגובות|בתגובה|למטה)"
                r"|" + _P + r"(?:כתבו|תכתבו|הגיבו|תגיבו)\s+(?:\S+\s+){0,3}?(?:בתגובות|בתגובה)"),
     "comment a keyword"),
    (re.compile(_P + r"(?:שלחו|תשלחו|שלחי|תשלחי|כתבו|תכתבו|פנו|תפנו)\s+(?:לי\s+|לנו\s+|אליי\s+|אלינו\s+)?(?:הודעה|הודעת|DM|דיאם|בפרטי|בדיאם|בוואטסאפ|בווטסאפ)"),
     "DM me"),
    (re.compile(_P + r"(?:שמרו|תשמרו|שמרי|תשמרי|שמור|תשמור)(?![\w])"), "save this"),
    (re.compile(_P + r"(?:שתפו|תשתפו|שתפי|תשתפי|שלחו|תשלחו)\s+(?:את\s+)?(?:זה|הפוסט|לחבר|לחברה|למי|עם|ל(?!(?:י|נו)(?![\w])))"),
     "share this"),
    (re.compile(_P + r"(?:עקבו|תעקבו|עקבי|תעקבי)(?![\w])"), "follow"),
    (re.compile(r"(?:ה)?(?:קישור|לינק)\s+(?:\S+\s+)?(?:בתגובה|בתגובות|בתגובה\s+הראשונה)|(?:לחצו|תלחצו|הקליקו|היכנסו)\s+(?:על|ל|ב)"),
     "link in first comment"),
    (re.compile(r"(?:ספרו|תספרו)\s+לי|(?:מה|איך)\s+(?:אתם|אתן)\s+(?:הייתם|הייתן)|איזה\s+(?:מהם|מהן|מהשניים)|מה\s+דעתכ[םן]|לדעתכ[םן]|לדעתך|אשמח\s+לשמוע|מה\s+הייתם|איך\s+אתם\s+(?:מתמודדים|עושים|פותרים)"),
     "answer a question"),
]

FILLER_TAGS = {"#viral", "#trending", "#follow", "#motivation", "#success", "#inspiration",
               "#business", "#linkedin", "#networking", "#growth", "#mindset",
               "#ויראלי", "#הצלחה", "#השראה", "#מוטיבציה", "#ישראל", "#לינקדאין", "#עסקים", "#תוכן"}


def visible_window(text, cut):
    flat = text.strip()
    return flat if len(flat) <= cut else flat[:cut]


def render_box(window, truncated, label, out=sys.stdout, width=52):
    print(f"\n  {label}", file=out)
    print("  +" + "-" * (width + 2) + "+", file=out)
    lines = []
    for raw in window.split("\n"):
        lines.extend(textwrap.wrap(raw, width) or [""])
    for line in lines[:8]:
        print(f"  | {line:<{width}} |", file=out)
    tail = "...see more" if truncated else "(whole post fits)"
    print("  +" + "-" * (width + 2 - len(tail) - 2) + f" {tail} " + "+", file=out)


def keyword_found(keyword, text):
    text = he.analysis_text(text)
    if not he.HEB_LETTER.search(keyword):
        return keyword.lower() in text.lower()
    parts = [re.escape(p) for p in keyword.split()]
    rx = he.PREFIX_RX + r"\s+(?:[ובלמשכה]{1,3})?".join(parts) + he.END_RX
    return re.search(rx, text, re.IGNORECASE) is not None


def paragraphs(text):
    """Blocks separated by a blank line, each as a list of non-empty lines."""
    blocks, cur = [], []
    for line in text.split("\n"):
        if line.strip():
            cur.append(line.rstrip())
        elif cur:
            blocks.append(cur); cur = []
    if cur:
        blocks.append(cur)
    return blocks


def analyse(text, keywords=None, run_ethics=True, sponsored=False):
    text = text.rstrip()
    stripped = text.strip()
    hebrew = he.is_hebrew(stripped)
    chars = len(stripped)
    lines = stripped.split("\n")
    first_line = lines[0].strip() if lines else ""
    second_line = lines[1] if len(lines) > 1 else ""
    paras = paragraphs(stripped)
    tags = HASHTAG_RE.findall(stripped)
    if he.HEB_LETTER.search(stripped):
        tags = HASHTAG_HE_RE.findall(stripped) + [t for t in tags if t not in HASHTAG_HE_RE.findall(stripped)]
        tags = sorted(set(tags), key=lambda t: stripped.find(t))
    mentions = MENTION_RE.findall(stripped)
    links = LINK_RE.findall(stripped)
    emoji = EMOJI_RE.findall(stripped)
    window_m = visible_window(stripped, CUT_MOBILE)
    window_d = visible_window(stripped, CUT_DESKTOP)
    asks = [name for pattern, name in ASKS if pattern.search(stripped)]
    if he.HEB_LETTER.search(stripped):
        clean = he.analysis_text(stripped)
        taken = []
        for pattern, name in ASKS_HE:
            for m in pattern.finditer(clean):
                if any(m.start() < b and a < m.end() for a, b in taken):
                    continue
                taken.append(m.span())
                if name not in asks:
                    asks.append(name)
    # A closing question is an ask whatever its words: the last non-empty,
    # non-hashtag line ending on "?" counts as "answer a question".
    tail = [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]
    if tail and tail[-1].endswith("?") and "answer a question" not in asks:
        asks.append("answer a question")
    filler = [t for t in tags if t.lower() in FILLER_TAGS]
    keywords = [k.strip() for k in (keywords or []) if k.strip()]

    checks = []

    def add(name, status, detail):
        checks.append({"check": name, "status": status, "detail": detail})

    if chars > LIMIT:
        add("LENGTH", "FAIL", f"{chars} / {LIMIT} characters, {chars - LIMIT} over LinkedIn's limit")
    elif chars < SHORT:
        add("LENGTH", "WARN", f"{chars} characters. Under {SHORT} reads as a thought, not a post")
    elif chars > LONG:
        add("LENGTH", "WARN", f"{chars} characters. Over {LONG} every line has to pay for itself")
    else:
        inside = SWEET[0] <= chars <= SWEET[1]
        add("LENGTH", "PASS", f"{chars} characters" + (" , in the working range" if inside else
                                                          f", working range is {SWEET[0]}-{SWEET[1]}"))

    if not first_line:
        add("FIRST LINE", "FAIL", "the post opens on a blank line")
    elif first_line.startswith("#") or first_line.startswith("@"):
        add("FIRST LINE", "FAIL", "opens on a hashtag or a mention, which is the one position worth a sentence")
    elif first_line.rstrip().endswith("?"):
        add("FIRST LINE", "WARN", "line 1 ends on a question. Questions in the hook lose on LinkedIn; "
                                  "invert it into the number or statement that answers it, and keep the question for the close")
    elif len(first_line) > CUT_MOBILE:
        add("FIRST LINE", "WARN", f"{len(first_line)} characters, so the phone cuts it at {CUT_MOBILE} mid-thought")
    else:
        add("FIRST LINE", "PASS", f"{len(first_line)} characters, lands whole on mobile")

    if len(lines) < 2:
        add("HOOK ALONE", "WARN", "one line only. A post needs a payoff under the hook")
    elif second_line.strip():
        add("HOOK ALONE", "WARN", "line 2 is not blank. The hook should stand alone, then a blank line, then the payoff")
    else:
        add("HOOK ALONE", "PASS", "hook stands alone on line 1")

    if hebrew:
        marks = he.concrete_markers(he.analysis_text(window_m))
        add("HOOK IS CONCRETE", "PASS" if marks else "WARN",
            f"{len(marks)} number(s), legal term(s) or quote(s) in the mobile window"
            + ("" if marks else " - nothing checkable before the tap"))
    else:
        add("HOOK IS CONCRETE", "PASS" if CONCRETE_RE.search(window_m) else "WARN",
            f"{len(CONCRETE_RE.findall(window_m))} number(s) or name(s) in the mobile window"
            + ("" if CONCRETE_RE.search(window_m) else " - nothing checkable before the tap"))

    walls = [i + 1 for i, p in enumerate(paras) if len(p) >= PARA_WALL]
    if walls:
        add("WHITE SPACE", "WARN", f"paragraph(s) {', '.join(map(str, walls))} run {PARA_WALL}+ lines. "
                                   "Short paragraphs, blank line between every one")
    elif len(paras) < 3 and chars >= SHORT:
        add("WHITE SPACE", "WARN", f"{len(paras)} paragraph(s) for {chars} characters. Break it up")
    else:
        add("WHITE SPACE", "PASS", f"{len(paras)} short paragraphs")

    if len(tags) >= HASHTAG_WALL:
        add("HASHTAGS", "FAIL", f"{len(tags)} tags is a wall. Three at most, at the bottom")
    elif len(tags) > HASHTAG_LIMIT:
        add("HASHTAGS", "WARN", f"{len(tags)} tags, over the {HASHTAG_LIMIT} that still read as topics")
    elif filler:
        add("HASHTAGS", "WARN", f"{len(tags)} tags, {len(filler)} generic ({', '.join(filler[:3])}). Those describe nothing")
    else:
        add("HASHTAGS", "PASS", f"{len(tags)} tag(s)" + (f": {' '.join(tags)}" if tags else ""))

    if not tags:
        add("TAG PLACEMENT", "PASS", "no tags to place")
    elif any(re.search(r"(?:^|\s)" + re.escape(t) + r"(?![\w])", window_d) for t in tags):
        add("TAG PLACEMENT", "WARN", "a hashtag is inside the visible window, spending feed space on a label")
    else:
        add("TAG PLACEMENT", "PASS", "tags are below the fold")

    add("LINKS", "WARN" if links else "PASS",
        f"{len(links)} link(s) in the body. LinkedIn suppresses posts with outbound links; "
        f"move it to the first comment (C16 applies there too)" if links else "no links in the body")

    if len(asks) == 1:
        add("ONE ASK", "PASS", f"one call to action: {asks[0]}")
    elif not asks:
        add("ONE ASK", "WARN", "no call to action. Decide what this post is for")
    else:
        add("ONE ASK", "WARN", f"{len(asks)} asks ({', '.join(asks)}). Two asks is the same as none")

    density = len(emoji) * 100 / max(chars, 1)
    add("EMOJI", "WARN" if density > 2 else "PASS",
        f"{len(emoji)} emoji, {density:.1f} per 100 characters" + (" - reads as decoration" if density > 2 else ""))

    legal_hits = len(LEGAL_RE.findall(he.analysis_text(stripped)))
    explains = EXPLAINER_RE.search(he.analysis_text(stripped)) is not None
    if legal_hits >= 2 and explains and not DISCLAIMER_RE.search(stripped):
        add("DISCLAIMER", "WARN", f"{legal_hits} legal terms and the post explains law, but no line says this is "
                                  "general information, not advice for a specific case")
    else:
        add("DISCLAIMER", "PASS", "disclaimer present" if DISCLAIMER_RE.search(stripped)
            else ("mentions the practice, explains no law" if legal_hits else "not a legal post"))

    if keywords:
        found = [k for k in keywords if keyword_found(k, stripped)]
        missing = [k for k in keywords if not keyword_found(k, stripped)]
        in_window = [k for k in found if keyword_found(k, window_d)]
        status = "PASS" if not missing else ("WARN" if found else "FAIL")
        add("SEARCH TERMS", status,
            f"{len(found)}/{len(keywords)} present"
            + (f", {len(in_window)} in the visible window" if found else "")
            + (f". Missing: {', '.join(missing)}" if missing else ""))

    fails = sum(1 for c in checks if c["status"] == "FAIL")
    warns = sum(1 for c in checks if c["status"] == "WARN")
    verdict = "FIX" if fails else ("REVIEW" if warns else "READY")

    eth = None
    if run_ethics and ethics is not None:
        r = ethics.run(stripped, context="general", sponsored=sponsored)
        eth = {"fail": r["fail"], "review": r["review"],
               "fail_codes": ethics.codes(r, "FAIL"), "review_codes": ethics.codes(r, "REVIEW"),
               "summary": ethics.summary_line(r)}
        if r["fail"]:
            verdict = "FIX"
        elif r["review"] and verdict == "READY":
            verdict = "REVIEW"

    out = {
        "characters": chars, "limit": LIMIT,
        "cut_mobile": CUT_MOBILE, "cut_desktop": CUT_DESKTOP,
        "visible_mobile": window_m, "visible_desktop": window_d,
        "truncated_mobile": chars > CUT_MOBILE, "truncated_desktop": chars > CUT_DESKTOP,
        "first_line_chars": len(first_line), "paragraphs": len(paras),
        "hashtags": tags, "mentions": mentions, "links": links,
        "emoji": len(emoji), "asks": asks,
        "checks": checks, "verdict": verdict,
    }
    if eth is not None:
        out["ethics"] = eth
    return out


def render(a, out=sys.stdout):
    head = (f"LINKEDIN POST LINT  ·  {a['characters']} / {a['limit']} chars  ·  "
            f"{a['paragraphs']} paragraphs  ·  {len(a['hashtags'])} hashtags  ·  {len(a['asks'])} ask(s)")
    print("\n" + head, file=out)
    print("=" * max(len(head), 62), file=out)
    render_box(a["visible_mobile"], a["truncated_mobile"], f"WHAT THE PHONE SHOWS ({a['cut_mobile']} chars)", out=out)
    print("", file=out)
    for c in a["checks"]:
        print(f"  {c['status']:<5} {c['check']:<17} {c['detail']}", file=out)
    if a.get("ethics"):
        e = a["ethics"]
        status = "FAIL" if e["fail"] else ("WARN" if e["review"] else "PASS")
        codes = "".join([f"  FAIL: {', '.join(e['fail_codes'])}" if e["fail_codes"] else "",
                         f"  REVIEW: {', '.join(e['review_codes'])}" if e["review_codes"] else ""])
        print(f"  {status:<5} {'ETHICS':<17} {e['summary']}{codes}"
              + ("  (details: python3 ethics.py <file> --context general)" if codes else ""), file=out)
    print("-" * max(len(head), 62), file=out)
    print(f"  VERDICT  {a['verdict']}\n", file=out)


def main():
    ap = argparse.ArgumentParser(description="Lint a LinkedIn text post.")
    ap.add_argument("input", nargs="?", default="-", help="post file, or - for stdin")
    ap.add_argument("--keywords", default="", help="comma-separated terms you want to be found for")
    ap.add_argument("--sponsored", action="store_true",
                    help="paid or sponsored post: the ethics gate then requires the word פרסומת")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.input == "-" else open(args.input, encoding="utf-8").read()
    a = analyse(raw, keywords=args.keywords.split(","), sponsored=args.sponsored)
    if args.json:
        print(json.dumps(a, indent=2, ensure_ascii=False))
    else:
        render(a)
    sys.exit(0 if a["verdict"] == "READY" else 1)


if __name__ == "__main__":
    main()
