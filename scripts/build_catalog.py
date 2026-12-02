#!/usr/bin/env python3
"""Build the problem catalog served by GitHub Pages from docs/.

Every fact on the catalog page comes from a file in this repo, so the page is
rebuilt rather than edited:

  Algebra/, Trigonometry/, Probability/   the problems and their Doenet-Sync headers
  leap-map.json                           LEAP question label -> library problem
  catalog/leap-banks.json                 LEAP bank -> question labels (a snapshot
                                          of a LEAP export; refresh with --leap-export)
  catalog/assignments/*.csv               one file per course offering: which
                                          questions each LEAP assignment uses
  catalog/notes.csv                       hand-kept notes, one row per problem

Output: docs/catalog.json, read by docs/index.html.

Usage:
  python3 scripts/build_catalog.py
  python3 scripts/build_catalog.py --leap-export "../LEAP/All Banks 11-30-2026.json"
"""

import argparse
import collections
import csv
import datetime
import json
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doenet_common as dc  # noqa: E402
import leap_sync as ls  # noqa: E402

CATALOG_DIR = os.path.join(dc.REPO_ROOT, "catalog")
BANKS_PATH = os.path.join(CATALOG_DIR, "leap-banks.json")
NOTES_PATH = os.path.join(CATALOG_DIR, "notes.csv")
ASSIGNMENTS_DIR = os.path.join(CATALOG_DIR, "assignments")
OUT_PATH = os.path.join(dc.REPO_ROOT, "docs", "catalog.json")

GITHUB_BLOB = "https://github.com/virginiaMae/PreCalculus-Library/blob/main/"
DOENET_VIEW = "https://www.doenet.org/activityViewer/"
NOTE_FIELDS = ["id", "problem", "accessibility", "notes"]
COURSE_ORDER = {name: i for i, name in enumerate(dc.COURSES)}


def natural_key(text):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text or "")]


def clean_title(name, number):
    """'Alg_1.1.3_Apply_the_..._v7' -> 'Apply the ...'"""
    title = name.replace("_", " ")
    m = ls.NUMBER_RE.match(name)
    if m:
        title = title[m.end():]
    title = re.sub(r"\s*-?\s*\bv\d+$", "", title.strip(" -*"), flags=re.I)
    return title.strip(" -") or (number or name)


def snapshot_banks(export_path):
    """LEAP export -> {bank label without sync date: [question labels]}.

    An export can hold an old and a new copy of a bank until the old one is
    deleted in LEAP; their questions are merged.
    """
    with open(export_path, "r", encoding="utf-8") as f:
        export = json.load(f)
    banks = collections.OrderedDict()
    for bank in export:
        labels = banks.setdefault(ls.base_label(bank["label"]), [])
        for q in bank.get("questions", []):
            if q["label"] not in labels:
                labels.append(q["label"])
    return {"source": os.path.basename(export_path), "banks": banks}


def question_id(leap_map, bank, question):
    """The library problem a bank question serves, or None."""
    entry = leap_map.get(question) or {}
    if bank.startswith(ls.LA_PREFIX) and entry.get("la_id"):
        return entry["la_id"]
    return entry.get("id")


SELECT_RE = re.compile(r"\b(?:select|choose|random)\s*(\d+)", re.I)
# "Alg 17.2" (a whole section) -- not followed by a third number
SECTION_RE = re.compile(r"\b(?:(Alg|Trig|Prob)\.?\s*)?(\d+\.\d+)(?![\d.])", re.I)


def is_heading(cells):
    return bool(cells[0]) and not any(cells[1:])


def read_offering(path, library, by_number, report):
    """One assignments CSV, laid out as in the course's planning sheet:

        MA 1031 Assignments                      <- title (first line)
        Week 1 Module 1: ...                     <- group heading
        HW 2.2 Sequences                         <- assignment name
        Problem #,Bank #,Bank Title              <- header row
        1,Alg 18.1.1,Given recursive formula ... <- one fixed problem
        Select 5,Alg 10.5.1,...                  <- random slot: pool starts here
        ,Alg 10.5.2,...                          <-   ...and continues on rows with no Problem #
        Select 4,Alg 17.2,                       <- random slot drawing from a whole section
    """
    fn = os.path.basename(path)
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        rows = [[(c or "").strip() for c in r] + ["", "", ""] for r in csv.reader(f)]
    title, group, assignments = "", "", []
    current = slot = None
    problem = lambda line, wanted: report.setdefault("Problem not in the library", []).append(f"{fn} line {line}: {wanted}")

    for i, cells in enumerate(rows):
        line = i + 1
        if not any(cells):
            continue
        nxt = next((r for r in rows[i + 1:] if any(r)), [""])
        if cells[0].lower().startswith("problem"):
            continue  # header row
        if is_heading(cells) and not SELECT_RE.search(cells[0]) and not cells[0].isdigit():
            if nxt[0].lower().startswith("problem"):
                current = {"group": group, "assignment": cells[0], "slots": []}
                assignments.append(current)
            elif not title and not assignments and not group:
                title = cells[0]
            else:
                group, current = cells[0], None
            slot = None
            continue
        if current is None:
            report.setdefault("Row outside an assignment", []).append(f"{fn} line {line}: {','.join(cells[:3]).strip(',')}")
            continue

        label, code, given = cells[0], cells[1], cells[2]
        pick = SELECT_RE.search(label) or SELECT_RE.search(code)
        number = ls.problem_number(code)
        sec = None if number else SECTION_RE.search(code)
        if pick or sec:  # a random slot: N problems drawn from a pool
            n = int(pick.group(1)) if pick else 1
            slot = {"label": label if SELECT_RE.search(label) or not pick else f"Select {n}", "choose": n, "pool": []}
            current["slots"].append(slot)
            if sec and not sec.group(1):
                report.setdefault("Section needs Alg/Trig/Prob in front", []).append(
                    f"{fn} line {line}: {code} (write it as e.g. Alg {sec.group(2)})")
            elif sec:
                prefix = sec.group(1).capitalize()
                ids = [pid for k, pid in sorted(by_number.items(), key=lambda kv: natural_key(kv[0]))
                       if k.startswith(f"{prefix} {sec.group(2)}.") and not k.endswith("-LA")]
                if not ids:
                    report.setdefault("Section not in the library", []).append(f"{fn} line {line}: {prefix} {sec.group(2)}")
                slot["section"] = f"{prefix} {sec.group(2)}"
                slot["pool"] += [{"id": pid, "code": library[pid]["number"]} for pid in ids]
            elif not number:
                report.setdefault("Random slot with nothing to draw from", []).append(f"{fn} line {line}: {code or label}")
            if not number:
                continue
        elif label:  # a numbered slot ends any pool
            slot = None
            if not code:
                continue  # placeholder row (e.g. the other slots of a "select 4" above)
        elif slot is None:
            if code:
                report.setdefault("Row with no Problem # outside a random slot", []).append(f"{fn} line {line}: {code}")
            continue

        pid = by_number.get(number + ("-LA" if ls.is_la_version(code) else "")) if number else None
        if not pid:
            problem(line, code)
        elif given and ls.similarity(given.lower(), clean_title(library[pid]["name"], number).lower()) < 0.5:
            report.setdefault("Title doesn't match the library (check the number)", []).append(
                f"{fn} line {line}: {code} '{given}' vs '{clean_title(library[pid]['name'], number)}'")
        entry = {"id": pid, "code": code}
        if slot is not None:
            slot["pool"].append(entry)
        else:
            current["slots"].append({"label": label, "choose": 1, "pool": [entry]})
    return {"title": title or fn[:-4], "assignments": assignments}


def read_assignments(library, by_number, report):
    """catalog/assignments/<offering>.csv -> {offering: {title, assignments}}"""
    offerings = {}
    if os.path.isdir(ASSIGNMENTS_DIR):
        for fn in sorted(os.listdir(ASSIGNMENTS_DIR), key=natural_key):
            if fn.lower().endswith(".csv"):
                offerings[fn[:-4]] = read_offering(os.path.join(ASSIGNMENTS_DIR, fn), library, by_number, report)
    return offerings


def read_notes():
    if not os.path.exists(NOTES_PATH):
        return []
    with open(NOTES_PATH, "r", encoding="utf-8-sig", newline="") as f:
        return [{k: (row.get(k) or "").strip() for k in NOTE_FIELDS} for row in csv.DictReader(f)]


def write_notes(rows):
    os.makedirs(CATALOG_DIR, exist_ok=True)
    with open(NOTES_PATH, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=NOTE_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--leap-export", help="refresh catalog/leap-banks.json from this LEAP export first")
    args = parser.parse_args()

    if args.leap_export:
        snap = snapshot_banks(args.leap_export)
        os.makedirs(CATALOG_DIR, exist_ok=True)
        with open(BANKS_PATH, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=1, ensure_ascii=False)
            f.write("\n")
        print(f"Saved {len(snap['banks'])} banks from {snap['source']} to catalog/leap-banks.json")
    if not os.path.exists(BANKS_PATH):
        sys.exit("No catalog/leap-banks.json yet: run once with --leap-export <LEAP export .json>")
    with open(BANKS_PATH, "r", encoding="utf-8") as f:
        snap = json.load(f)
    banks = snap["banks"]
    with open(ls.MAP_PATH, "r", encoding="utf-8") as f:
        leap_map = json.load(f)

    library = ls.load_library()
    by_number = {}
    for pid, p in library.items():
        if p["number"]:  # "Alg 18.1.1", or "Alg 18.1.1-LA" for a limited-attempt version
            by_number.setdefault(p["number"] + ("-LA" if p["la"] else ""), pid)

    # problem -> LEAP banks holding it
    in_banks = collections.defaultdict(list)
    for bank, questions in banks.items():
        for q in questions:
            pid = question_id(leap_map, bank, q)
            if pid in library and bank not in in_banks[pid]:
                in_banks[pid].append(bank)

    report = {}
    offerings = read_assignments(library, by_number, report)
    used_in = collections.defaultdict(list)
    for offering, o in offerings.items():
        for a in o["assignments"]:
            for slot in a["slots"]:
                for item in slot["pool"]:
                    if item["id"]:
                        use = {"offering": offering, "assignment": a["assignment"], "random": slot["choose"] < len(slot["pool"])}
                        if use not in used_in[item["id"]]:
                            used_in[item["id"]].append(use)

    # notes.csv: keep every hand-written cell; add a row for each new problem
    notes = read_notes()
    known = {n["id"] for n in notes}
    added = 0
    for pid, p in sorted(library.items(), key=lambda kv: natural_key(kv[1]["path"])):
        if pid not in known and not p["draft"]:
            notes.append({"id": pid, "problem": p["name"], "accessibility": "", "notes": ""})
            added += 1
    if added or not os.path.exists(NOTES_PATH):
        write_notes(notes)
    notes_by_id = {n["id"]: n for n in notes}

    leap_titles = {e["id"]: label for label, e in leap_map.items() if e.get("id")}
    problems = []
    for pid, p in library.items():
        parts = p["path"].split("/")
        course = parts[0]
        folders = parts[1:-1]
        with open(os.path.join(dc.REPO_ROOT, p["path"]), "r", encoding="utf-8") as f:
            fields, _ = dc.split_sync_header(f.read())
        title_source = leap_titles.get(pid, p["name"])
        note = notes_by_id.get(pid, {})
        problems.append({
            "id": pid,
            "code": (p["number"] + ("-LA" if p["la"] else "")) if p["number"] else "",
            "title": clean_title(title_source, p["number"]),
            "course": course,
            "chapter": folders[0] if folders else "",
            "section": folders[1] if len(folders) > 1 else "",
            "source": GITHUB_BLOB + urllib.parse.quote(p["path"]),
            "doenet": DOENET_VIEW + pid,
            "version": fields["version"],
            "variants": int(fields["numvariants"]) if (fields["numvariants"] or "").isdigit() else None,
            "draft": p["draft"],
            "limitedAttempts": p["la"],
            "banks": in_banks.get(pid, []),
            "usedIn": used_in.get(pid, []),
            "accessibility": note.get("accessibility", ""),
            "notes": note.get("notes", ""),
        })
    problems.sort(key=lambda r: (COURSE_ORDER.get(r["course"], 99), natural_key(r["code"] or "~" + r["title"]), r["title"]))

    out = {
        "built": datetime.date.today().isoformat(),
        "leapSnapshot": snap.get("source", ""),
        "courses": list(dc.COURSES),
        "offerings": offerings,
        "problems": problems,
    }
    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")

    live = [p for p in problems if not p["draft"]]
    print(f"Wrote docs/catalog.json: {len(live)} problems (+{len(problems) - len(live)} drafts), "
          f"{sum(1 for p in live if p['banks'])} in LEAP banks, "
          f"{sum(1 for p in live if p['usedIn'])} used in {len(offerings)} course offering(s)")
    if added:
        print(f"catalog/notes.csv: added {added} rows for new problems")
    for heading, lines in report.items():
        print(f"\n=== {heading} ({len(lines)}) ===")
        for line in lines:
            print("  " + line)


if __name__ == "__main__":
    main()
