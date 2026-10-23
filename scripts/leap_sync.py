#!/usr/bin/env python3
"""Bring a LEAP question-bank export up to date with this library.

Usage:
    python3 scripts/leap_sync.py "../LEAP/All Banks 10-22-2026.json"            # report only
    python3 scripts/leap_sync.py "../LEAP/All Banks 10-22-2026.json" --write    # write "... synced.json"
    python3 scripts/leap_sync.py EXPORT.json --write --variants match
    python3 scripts/leap_sync.py EXPORT.json --write --force "Alg 1.1.1 Write equivalent ..."

Workflow: pull/push the library first, export a fresh bank from LEAP, run
this, then import the "... synced.json" it writes next to the export. The
export itself is never modified.

LEAP's import adds banks instead of replacing them, so the synced file holds
only the banks whose content changed, each labeled with today's date
("Alg 1.1 - ... (synced 10-23-2026)"). After importing, delete the old copy
of each of those banks in LEAP -- the report lists their labels. A bank whose
label has no sync date yet is always included (that makes the first dated
sync a full replacement); --all-banks includes every bank.

leap-map.json (repo root, edit by hand) links each bank question label to a
library activity by its Doenet-Sync-ID. Labels the script hasn't seen are
mapped automatically by problem number (e.g. "Alg 1.1.1") and added on
--write; entries with "review" set deserve a look. Set "id" to null to leave
a question alone, or add "skip": true to freeze it while keeping the link.

For every mapped question the bank content is replaced with the library
source (Doenet-Sync header stripped). Copies in "LA - " banks get the same
source with maxNumAttempts="1" on every <answer> -- or, when the library has
an "-LA" version of the problem (e.g. "Alg 18.1.1-LA ..."), that file as is.
Points are never touched. variant_indexes only change with --variants match,
and only for files with an explicit <variantControl numVariants="N"/>
(DoenetML wraps out-of-range indexes, so a mismatch never breaks anything).

LEAP-side edits: leap-sync-state.json (next to the export) remembers every
content version this script has seen or written per bank slot. If a slot's
content in a new export is none of those, it was edited in LEAP since -- it
is reported as a CONFLICT and kept, unless named with --force.
"""

import argparse
import collections
import datetime
import difflib
import hashlib
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doenet_common as dc  # noqa: E402

MAP_PATH = os.path.join(dc.REPO_ROOT, "leap-map.json")
STATE_NAME = "leap-sync-state.json"
LA_PREFIX = "LA - "

# "Alg 1.1.1", "Trig 2.10.14b", "Alg_1.1.3_...", "Alg. 18.1.1", "Alg 18.1.1-LA"
NUMBER_RE = re.compile(r"^(Alg|Trig|Prob)\.?[ _]?(\d+\.\d+\.\d+[a-z]?)(?![\d.])(-LA\b)?")
# Library files (or folders) that are drafts/leftovers, never a sync target.
DRAFT_RE = re.compile(
    r"^(og\b|new\b|test|copy of\b|unfinished!|update\b|exam review|video lesson)|\b(old|wip)\b", re.I
)
ANSWER_TAG_RE = re.compile(r"<answer\b[^>]*>")
MAX_ATTEMPTS_RE = re.compile(r'\s*maxNumAttempts="[^"]*"')
VARIANT_CONTROL_RE = re.compile(r'<variantControl\b[^>]*\bnumVariants="(\d+)"')
# " (synced 10-23-2026)" at the end of a bank label
SYNC_DATE_RE = re.compile(r"\s*\(synced \d{2}-\d{2}-\d{4}\)$")


def base_label(label):
    """A bank label without its sync date."""
    return SYNC_DATE_RE.sub("", label)


def problem_number(name):
    m = NUMBER_RE.match(name)
    return f"{m.group(1)} {m.group(2)}" if m else None


def is_la_version(name):
    m = NUMBER_RE.match(name)
    return bool(m and m.group(3))


def norm_hash(text):
    """Hash that ignores line-ending and trailing-whitespace churn."""
    lines = text.replace("\r\n", "\n").split("\n")
    return hashlib.sha256("\n".join(l.rstrip() for l in lines).strip().encode("utf-8")).hexdigest()[:16]


def la_transform(content):
    """The "LA - " bank rule: exactly one maxNumAttempts="1" on every <answer>."""
    return ANSWER_TAG_RE.sub(
        lambda m: '<answer maxNumAttempts="1"' + MAX_ATTEMPTS_RE.sub("", m.group(0))[len("<answer"):],
        content,
    )


def similarity(a, b):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).quick_ratio()


def load_library():
    """Doenet-Sync-ID -> {path, body, variant_cap, name, number, la, draft}"""
    library = {}
    for course in dc.COURSES:
        for dirpath, _dirnames, filenames in os.walk(os.path.join(dc.SYNC_ROOT, course)):
            for fn in filenames:
                if not fn.endswith(".doenetml"):
                    continue
                path = os.path.join(dirpath, fn)
                with open(path, "r", encoding="utf-8") as f:
                    fields, body = dc.split_sync_header(f.read())
                if not fields:
                    continue
                rel = os.path.relpath(path, dc.REPO_ROOT)
                name = fn[: -len(".doenetml")]
                draft = any(DRAFT_RE.search(part) for part in rel.split(os.sep)[1:-1] + [name])
                cap = VARIANT_CONTROL_RE.search(body)
                library[fields["id"]] = dict(
                    path=rel,
                    body=body,
                    # Only an explicit <variantControl> is trusted: Doenet.org's
                    # NumVariants can be stale (e.g. 1 for a file that selects).
                    variant_cap=int(cap.group(1)) if cap else None,
                    name=name,
                    number=None if draft else problem_number(name),
                    la=is_la_version(name),
                    draft=draft,
                )
    return library


def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, sort_keys=True)
        f.write("\n")


def dump_like_leap(banks):
    # LEAP exports PHP-style pretty JSON (4-space indent, ASCII, "\/");
    # matching it byte-for-byte keeps an unchanged bank identical on round trip.
    return json.dumps(banks, indent=4).replace("/", "\\/")


def auto_map(label, content, library, by_number):
    number = problem_number(label)
    if not number:
        return {"id": None, "why": "not library content"}
    candidates = [c for c in by_number.get(number, []) if not library[c]["la"]]
    la_versions = [c for c in by_number.get(number, []) if library[c]["la"]]
    if not candidates:
        return {"id": None, "why": f"no {number} in library"}
    scored = sorted(((similarity(content, library[c]["body"]), c) for c in candidates), reverse=True)
    best_score, best = scored[0]
    entry = {"id": best, "file": library[best]["path"]}
    notes = []
    if len(candidates) > 1:
        notes.append(f"{len(candidates)} library files are numbered {number}; picked the closest match")
    elif best_score < 0.5:
        notes.append(f"library content is only {best_score:.0%} similar to the bank -- check the number still means the same problem")
    if la_versions:
        entry["la_id"] = la_versions[0]
        entry["la_file"] = library[la_versions[0]]["path"]
        notes.append("LA banks use the -LA file as is (no maxNumAttempts rewrite)")
    if notes:
        entry["review"] = "; ".join(notes)
    return entry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("export", help="bank JSON exported from LEAP")
    parser.add_argument("--write", action="store_true", help="write the synced bank, leap-map.json and sync state")
    parser.add_argument("--variants", choices=["keep", "match"], default="keep",
                        help="match: set variant_indexes to 1..N for files with <variantControl numVariants=N>")
    parser.add_argument("--verbose", action="store_true", help="list every updated question")
    parser.add_argument("--force", action="append", default=[], metavar="LABEL",
                        help="overwrite this question even if it was edited in LEAP (repeatable)")
    parser.add_argument("--out", help="output path (default: '<export> synced.json')")
    parser.add_argument("--all-banks", action="store_true",
                        help="put every bank in the synced file, not just the changed ones")
    args = parser.parse_args()

    export_path = os.path.abspath(args.export)
    with open(export_path, "r", encoding="utf-8") as f:
        banks = json.load(f)
    out_path = args.out or re.sub(r"\.json$", "", export_path) + " synced.json"
    state_path = os.path.join(os.path.dirname(export_path), STATE_NAME)

    library = load_library()
    by_number = collections.defaultdict(list)
    for cid, info in library.items():
        if info["number"]:
            by_number[info["number"]].append(cid)

    leap_map = load_json(MAP_PATH, {})
    state = load_json(state_path, {})
    first_run = not state
    new_map_entries = 0

    counts = collections.Counter()
    changed = collections.defaultdict(list)   # bank label -> question labels updated
    conflicts, variant_notes, stale_ids = [], [], set()
    mapped_ids = set()

    changed_banks = set()   # indexes into banks
    for bank_index, bank in enumerate(banks):
        bank_name = base_label(bank["label"])
        is_la = bank_name.startswith(LA_PREFIX)
        for q in bank["questions"]:
            label = q["label"]
            # New labels, and ones still waiting for a library activity, are
            # (re)mapped automatically; anything else in the map is kept.
            waiting = (leap_map.get(label, {}).get("why") or "").startswith("no ")
            if label not in leap_map or waiting:
                entry = auto_map(label, q["content"], library, by_number)
                if label not in leap_map or entry.get("id"):
                    leap_map[label] = entry
                    new_map_entries += 1
            entry = leap_map[label]
            cid = entry.get("id")
            if not cid:
                counts["not mapped"] += 1
                continue
            la_id = entry.get("la_id")
            for i in (cid, la_id):
                if i and i not in library:
                    stale_ids.add((label, i))
            if (label, cid) in stale_ids or (la_id and (label, la_id) in stale_ids):
                counts["mapped to a missing library file"] += 1
                continue
            mapped_ids.update(i for i in (cid, la_id) if i)
            if entry.get("skip"):
                counts["skipped (map says skip)"] += 1
                continue

            if is_la and la_id:
                lib = library[la_id]
                new_content = lib["body"]
            else:
                lib = library[cid]
                new_content = la_transform(lib["body"]) if is_la else lib["body"]
            slot = f"{bank_name} || {label}"
            seen = state.setdefault(slot, [])
            current = norm_hash(q["content"])

            if (not first_run and seen and current not in seen and current != norm_hash(new_content)
                    and label not in args.force):
                conflicts.append(slot)
                counts["CONFLICT (edited in LEAP, kept)"] += 1
                continue
            for h in (current, norm_hash(new_content)):
                if h not in seen:
                    seen.append(h)

            if current == norm_hash(new_content):
                counts["unchanged"] += 1
            else:
                q["content"] = new_content
                counts["updated"] += 1
                changed[bank_name].append(label)
                changed_banks.add(bank_index)

            cap = lib["variant_cap"]
            want = cap and json.dumps(list(range(1, cap + 1)), separators=(",", ":"))
            if want and q["variant_indexes"] != want:
                if args.variants == "match":
                    q["variant_indexes"] = want
                    counts["variant_indexes set"] += 1
                    changed_banks.add(bank_index)
                elif not is_la:
                    have = len(json.loads(q["variant_indexes"]))
                    variant_notes.append(f"{label}: bank lists {have}, <variantControl> says {cap}")

    today = datetime.date.today().strftime("%m-%d-%Y")
    undated = {i for i, b in enumerate(banks) if not SYNC_DATE_RE.search(b["label"])}
    to_import = sorted(changed_banks | undated if not args.all_banks else range(len(banks)))
    old_labels = [banks[i]["label"] for i in to_import]
    for i in to_import:
        banks[i]["label"] = f"{base_label(banks[i]['label'])} (synced {today})"
    # An exact copy of a bank already going in would only import twice.
    seen_banks, unique = set(), []
    for i in to_import:
        key = json.dumps(banks[i], sort_keys=True)
        if key not in seen_banks:
            seen_banks.add(key)
            unique.append(i)
    to_import = unique
    dup_names = collections.Counter(base_label(b["label"]) for b in banks)
    dup_names = sorted(n for n, k in dup_names.items() if k > 1)

    # ---- report ----
    print(f"Library: {len(library)} activities.  Bank: {len(banks)} banks, "
          f"{sum(len(b['questions']) for b in banks)} questions.")
    if new_map_entries:
        print(f"leap-map.json: {new_map_entries} new labels auto-mapped"
              f"{'' if args.write else ' (not saved without --write)'}.")
    if first_run:
        print("No sync state yet: this run can't tell LEAP-side edits from stale content.")
    print("\n=== Questions ===")
    for k, v in counts.most_common():
        print(f"  {k}: {v}")

    if changed:
        print(f"\n{sum(map(len, changed.values()))} questions updated across {len(changed)} banks"
              f"{'' if args.verbose else ' (--verbose to list them)'}.")
        if args.verbose:
            for bank_label, labels in changed.items():
                print(f"  {bank_label}")
                for l in labels:
                    print(f"      {l}")
    if conflicts:
        print("\n=== CONFLICT: changed in LEAP since the last sync (kept as is; --force LABEL to overwrite) ===")
        for slot in conflicts:
            print(f"  {slot}")
    review = sorted(l for l, e in leap_map.items() if e.get("review"))
    if review:
        print(f"\n=== leap-map.json entries to review ({len(review)}) ===")
        for l in review:
            print(f"  {l}\n      {leap_map[l]['review']}")
    if stale_ids:
        print("\n=== Mapped to an ID no longer in the library (fix leap-map.json) ===")
        for label, cid in sorted(stale_ids):
            print(f"  {label} -> {cid}")
    if variant_notes:
        print(f"\n=== variant_indexes differ from <variantControl> ({len(variant_notes)}; --variants match to fix) ===")
        for n in variant_notes:
            print(f"  {n}")

    not_in_bank = sorted((info["path"], info["draft"]) for cid, info in library.items() if cid not in mapped_ids)
    real = [p for p, draft in not_in_bank if not draft]
    drafts = [p for p, draft in not_in_bank if draft]
    if real:
        print(f"\n=== Library activities in no bank -- add them in LEAP ({len(real)}) ===")
        for p in real:
            print(f"  {p}")
    if drafts:
        print(f"  (plus {len(drafts)} drafts/old/test files not listed)")
    unmapped_numbered = sorted(l for l, e in leap_map.items() if not e.get("id") and (e.get("why") or "").startswith("no "))
    if unmapped_numbered:
        print(f"\n{len(unmapped_numbered)} numbered bank questions have no library activity yet "
              f"(see LEAP/missing-from-library-checklist.md).")

    if dup_names:
        print(f"\n=== Banks that appear more than once in the export ({len(dup_names)}) ===")
        print("  An old copy wasn't deleted after an import. Delete the older copy in LEAP and re-export.")
        for n in dup_names:
            print(f"  {n}")

    print(f"\n=== Import: {len(to_import)} of {len(banks)} banks, labeled \"(synced {today})\" ===")
    if not to_import:
        print("  Nothing changed -- nothing to import.")
    else:
        if undated - changed_banks and not args.all_banks:
            print(f"  ({len(undated - changed_banks)} of them only because their label has no sync date yet)")
        if len(set(old_labels)) == len({b for b in (base_label(b["label"]) for b in banks)}):
            print("  After importing, delete every old bank in LEAP (all of them are replaced).")
        else:
            print("  After importing, delete these old banks in LEAP:")
            for l in sorted(set(old_labels)):
                print(f"    {l}")

    if not args.write:
        print("\nReport only -- rerun with --write to save the synced bank.")
        return
    save_json(MAP_PATH, leap_map)
    save_json(state_path, state)
    if not to_import:
        print("\nSaved leap-map.json and sync state; no bank file written.")
        return
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(dump_like_leap([banks[i] for i in to_import]))
    print(f"\nWrote {out_path}\nImport that file into LEAP, then delete the old banks as listed above.")


if __name__ == "__main__":
    main()
