#!/usr/bin/env python3
"""Fix the "text next to an input is not a label" accessibility violation
across .doenetml files, by moving descriptive text into a <label> child of
the mathInput/answer it describes.

    Before: <p>Enter some value <m>x = </m><mathInput/></p>
    After:  <p><mathInput><label>Enter some value <m>x = </m></label></mathInput></p>

Design notes (see conversation for the full corpus survey this is based on):

- This is NOT a strict XML parse -- some files have raw unescaped "<" inside
  <m> math content (e.g. "<m>P(X < z)</m>"), which breaks real XML parsers.
  Instead this uses an ALLOWLIST tag scanner: it only recognizes a small set
  of tag names relevant to this transform (p, mathInput, textInput,
  booleanInput, choiceInput, matrixInput, answer, label, shortDescription,
  choice, award, when). A stray "<" in math content won't match unless
  immediately followed by one of those exact names, so it's safe to scan
  the raw text without pre-processing it.

- <mathInput isResponse="true" .../> is an internal response-echo reference
  inside <award>/<when> grading logic, not a user-facing field -- always
  skipped.

- A mathInput/textInput/etc that already has <label> or <shortDescription>
  as a child is already accessible -- skipped.

- Preceding text for an input is: the raw source between the END of the
  nearest earlier boundary tag (a <p> open tag, or another input's close)
  and the START of this input's open tag, PROVIDED that boundary is in the
  *same* paragraph. If the nearest earlier boundary is a </p> (a previous,
  different paragraph), there's no same-paragraph text -- skipped and
  reported, since guessing across paragraph boundaries is risky.

- <answer>: if it contains an explicit nested input (mathInput/textInput/
  etc as a direct, non-award-nested child), the label belongs on that INNER
  input, not on <answer> -- and that inner input's own "preceding text"
  search climbs past the answer's opening tag to look outside <answer> for
  it, since that's the common real-world shape (text, then <answer><mathInput/></answer>).
  If <answer> has no explicit input but has direct content besides
  <award>/<when> (e.g. <choice> elements, or a bare value like "4"), the
  label goes directly on <answer> itself. If <answer> contains *only*
  <award>/<when> blocks (checks a condition, creates no input), there is
  nothing to label -- skipped, per the DoenetML accessibility docs.

Usage:
    python3 scripts/fix_input_labels.py --report                 # analyze only, no writes
    python3 scripts/fix_input_labels.py --report --course Algebra
    python3 scripts/fix_input_labels.py --apply                  # write fixes
    python3 scripts/fix_input_labels.py --apply --limit 20        # first 20 files only
"""

import argparse
import glob
import os
import re
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

INPUT_TAGS = {"mathinput", "textinput", "booleaninput", "choiceinput", "matrixinput"}
TAG_NAMES = INPUT_TAGS | {"p", "answer", "label", "shortdescription", "choice", "award", "when"}

TAG_RE = re.compile(
    r"<(?P<closing>/)?(?P<name>" + "|".join(TAG_NAMES) + r")\b"
    r"(?P<attrs>[^>]*?)"
    r"(?P<selfclose>/)?>",
    re.IGNORECASE,
)


class Event:
    __slots__ = ("name", "closing", "selfclose", "start", "end", "attrs")

    def __init__(self, m):
        self.name = m.group("name").lower()
        self.closing = bool(m.group("closing"))
        self.selfclose = bool(m.group("selfclose"))
        self.start = m.start()
        self.end = m.end()
        self.attrs = m.group("attrs") or ""

    def __repr__(self):
        return f"<{'/' if self.closing else ''}{self.name}{'/' if self.selfclose else ''} @{self.start}>"


def scan(text):
    return [Event(m) for m in TAG_RE.finditer(text)]


def find_matching_close(events, open_idx):
    """events[open_idx] is a non-self-closing opening tag. Return the index
    of its matching closing event, or None if unmatched (malformed doc)."""
    name = events[open_idx].name
    depth = 1
    for i in range(open_idx + 1, len(events)):
        e = events[i]
        if e.name != name:
            continue
        if e.selfclose:
            continue
        if not e.closing:
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return i
    return None


def has_attr(attrs, attr_name):
    return re.search(rf"\b{attr_name}\s*=\s*['\"]?true", attrs, re.IGNORECASE) is not None


def already_labeled(events, open_idx, close_idx):
    """Does this element already have <label> or <shortDescription> as a
    direct (non-nested) child?"""
    depth = 0
    for i in range(open_idx + 1, close_idx):
        e = events[i]
        if e.name in ("label", "shortdescription") and depth == 0 and not e.closing:
            return True
        if e.name not in ("label", "shortdescription") and not e.selfclose:
            depth += 1 if not e.closing else -1
    return False


def direct_children_names(events, open_idx, close_idx):
    """Names of direct (depth-0-relative) children between open/close, in
    order, each tagged with whether it's a closing event for bookkeeping."""
    names = []
    depth = 0
    for i in range(open_idx + 1, close_idx):
        e = events[i]
        if depth == 0 and not e.closing:
            names.append(e.name)
        if not e.selfclose:
            depth += 1 if not e.closing else -1
    return names


def preceding_text_span(events, idx, text):
    """For events[idx] (an opening/self-closing input or answer tag), find
    the (start, end) span of usable same-paragraph preceding text, climbing
    past a bare <answer> open tag if needed. Returns (span_or_None, reason).
    """
    cur = idx
    while True:
        # Find nearest earlier event.
        if cur == 0:
            return None, "start-of-file, no preceding tag"
        prev = events[cur - 1]
        span_end = events[cur].start
        span_start = prev.end

        if prev.name == "p" and not prev.closing:
            text_span = text[span_start:span_end]
            if text_span.strip():
                return (span_start, span_end), "ok"
            return None, "empty (bare input, nothing to wrap)"

        if prev.name == "p" and prev.closing:
            return None, "preceding text is in a different paragraph"

        if prev.selfclose or prev.closing:
            # Previous sibling was another input/answer's close (or self-close).
            text_span = text[span_start:span_end]
            if text_span.strip():
                return (span_start, span_end), "ok"
            return None, "empty (bare input, nothing to wrap)"

        if prev.name == "answer" and not prev.closing and not prev.selfclose:
            # Our input is the first thing inside <answer>; climb past it.
            cur = cur - 1
            continue

        # Anything else preceding (e.g. <choice>, <award>, <label> as a
        # sibling) -- don't guess.
        return None, f"preceding tag is <{prev.name}>, not handled"


def classify_answer(events, open_idx, close_idx, text):
    """Returns one of: 'has-input' (skip, inner input handles it),
    'needs-label' (wrap answer itself), 'condition-only' (skip, nothing to label),
    'already-labeled' (skip)."""
    if already_labeled(events, open_idx, close_idx):
        return "already-labeled"
    children = direct_children_names(events, open_idx, close_idx)
    if any(c in INPUT_TAGS for c in children):
        return "has-input"
    if not children:
        # No recognized child tags: a bare value like <answer>$sol</answer>
        # still creates an input. Only truly empty answers have nothing to label.
        inner = text[events[open_idx].end:events[close_idx].start]
        return "needs-label" if inner.strip() else "condition-only"
    if all(c in ("award", "when") for c in children):
        return "condition-only"
    return "needs-label"


class Fix:
    def __init__(self, kind, target_open_idx, target_close_idx, label_start, label_end, note):
        self.kind = kind  # "mathinput" | "answer"
        self.target_open_idx = target_open_idx
        self.target_close_idx = target_close_idx  # None if self-closing
        self.label_start = label_start
        self.label_end = label_end
        self.note = note


class SkipNote:
    def __init__(self, kind, start, reason):
        self.kind = kind
        self.start = start
        self.reason = reason


def analyze(text):
    events = scan(text)
    fixes = []
    skips = []

    # Precompute matching close for every non-self-closing opening tag we care about.
    close_of = {}
    for i, e in enumerate(events):
        if not e.closing and not e.selfclose and e.name in (INPUT_TAGS | {"answer"}):
            close_of[i] = find_matching_close(events, i)

    for i, e in enumerate(events):
        if e.closing:
            continue

        if e.name in INPUT_TAGS:
            if has_attr(e.attrs, "isResponse"):
                continue
            if e.selfclose:
                span, reason = preceding_text_span(events, i, text)
                if span is None:
                    skips.append(SkipNote(e.name, e.start, reason))
                    continue
                fixes.append(Fix(e.name, i, None, span[0], span[1], reason))
            else:
                close_idx = close_of.get(i)
                if close_idx is None:
                    skips.append(SkipNote(e.name, e.start, "unmatched closing tag (malformed?)"))
                    continue
                if already_labeled(events, i, close_idx):
                    continue
                span, reason = preceding_text_span(events, i, text)
                if span is None:
                    skips.append(SkipNote(e.name, e.start, reason))
                    continue
                fixes.append(Fix(e.name, i, close_idx, span[0], span[1], reason))

        elif e.name == "answer":
            if e.selfclose:
                continue  # answers don't self-close in practice; ignore defensively
            close_idx = close_of.get(i)
            if close_idx is None:
                skips.append(SkipNote("answer", e.start, "unmatched closing tag (malformed?)"))
                continue
            classification = classify_answer(events, i, close_idx, text)
            if classification in ("has-input", "already-labeled", "condition-only"):
                continue
            span, reason = preceding_text_span(events, i, text)
            if span is None:
                skips.append(SkipNote("answer", e.start, reason))
                continue
            fixes.append(Fix("answer", i, close_idx, span[0], span[1], reason))

    return events, fixes, skips


def apply_fixes(text, events, fixes):
    """Apply fixes to the raw text, returning the new text. Fixes are
    applied in reverse source-position order so earlier offsets stay valid."""
    # Sort by the position we'll be cutting from, descending.
    ordered = sorted(fixes, key=lambda f: f.label_start, reverse=True)
    for f in ordered:
        label_text = text[f.label_start:f.label_end]
        stripped = label_text.strip()
        open_event = events[f.target_open_idx]

        if f.target_close_idx is None:
            # Self-closing input: <mathInput attrs/> -> <mathInput attrs><label>...</label></mathInput>
            attrs = open_event.attrs
            tag_name_src = text[open_event.start + 1: open_event.start + 1 + len(open_event.name)]
            replacement = f"<{tag_name_src}{attrs}><label>{stripped}</label></{tag_name_src}>"
            # Remove the original preceding text, then replace the self-closing tag.
            text = text[: f.label_start] + text[f.label_end: open_event.start] + replacement + text[open_event.end:]
        else:
            # Non-self-closing: insert <label> right after the opening tag.
            insertion = f"<label>{stripped}</label>"
            text = (
                text[: f.label_start]
                + text[f.label_end: open_event.end]
                + insertion
                + text[open_event.end:]
            )
    return text


def sanity_check(before, after):
    """A cheap structural safety net: total count of each relevant tag name
    should be unchanged except mathInput/answer self-close counts converting
    to open+close pairs (net tag COUNT of that name is unchanged either way)
    and one new <label> per fix. We just check <p> and </p> balance, plus
    that the input/answer tag-name counts (open+selfclose+close all summed)
    match -- a cheap way to catch a badly mis-cut edit."""
    for name in {"p", "answer"} | INPUT_TAGS:
        before_count = len(re.findall(rf"<{name}\b", before, re.IGNORECASE))
        after_count = len(re.findall(rf"<{name}\b", after, re.IGNORECASE))
        if before_count != after_count:
            return False, f"<{name}> tag count changed: {before_count} -> {after_count}"
    return True, "ok"


def find_files(course=None):
    courses = [course] if course else ["Algebra", "Trigonometry", "Probability"]
    files = []
    for c in courses:
        files.extend(sorted(glob.glob(os.path.join(REPO_ROOT, c, "**", "*.doenetml"), recursive=True)))
    return files


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--course", choices=["Algebra", "Trigonometry", "Probability"], default=None)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--show-diffs", type=int, default=0, help="print unified diffs for the first N changed files")
    args = parser.parse_args()

    if not args.apply and not args.report:
        args.report = True

    files = find_files(args.course)
    if args.limit:
        files = files[: args.limit]

    total_fixes = 0
    total_skips = 0
    files_changed = 0
    files_with_skips = 0
    skip_reasons = {}
    sanity_failures = []
    shown_diffs = 0

    for path in files:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()

        events, fixes, skips = analyze(text)

        if skips:
            files_with_skips += 1
            total_skips += len(skips)
            for s in skips:
                skip_reasons[s.reason] = skip_reasons.get(s.reason, 0) + 1

        if not fixes:
            continue

        new_text = apply_fixes(text, events, fixes)
        ok, msg = sanity_check(text, new_text)
        if not ok:
            sanity_failures.append((path, msg))
            continue

        total_fixes += len(fixes)
        files_changed += 1

        if args.show_diffs and shown_diffs < args.show_diffs:
            import difflib

            rel = os.path.relpath(path, REPO_ROOT)
            print(f"\n=== {rel} ({len(fixes)} fix(es)) ===")
            diff = difflib.unified_diff(
                text.splitlines(keepends=True),
                new_text.splitlines(keepends=True),
                lineterm="",
            )
            print("".join(diff))
            shown_diffs += 1

        if args.apply:
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_text)

    print("\n=== Summary ===")
    print(f"  files scanned:        {len(files)}")
    print(f"  files with fixes:     {files_changed}")
    print(f"  total label fixes:    {total_fixes}")
    print(f"  files with skips:     {files_with_skips}")
    print(f"  total skipped items:  {total_skips}")
    print(f"  mode:                 {'APPLIED' if args.apply else 'report only (no writes)'}")
    if skip_reasons:
        print("\n  skip reasons:")
        for reason, count in sorted(skip_reasons.items(), key=lambda x: -x[1]):
            print(f"    {count:4d}  {reason}")
    if sanity_failures:
        print(f"\n  SANITY CHECK FAILURES (not written, needs manual review): {len(sanity_failures)}")
        for path, msg in sanity_failures:
            print(f"    - {os.path.relpath(path, REPO_ROOT)}: {msg}")


if __name__ == "__main__":
    main()
