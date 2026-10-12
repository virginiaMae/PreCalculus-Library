#!/usr/bin/env python3
"""Pull Algebra / Trigonometry / Probability from Doenet.org into local files.

Usage:
    python3 scripts/doenet_pull.py [--course Algebra] [--dry-run]
    python3 scripts/doenet_pull.py --root path/to/folder [--dry-run]

A document already present locally (matched by its embedded Doenet-Sync-ID)
is updated IN PLACE at its existing path, even if its name/folder changed on
Doenet.org -- pull never renames a file you've reorganized locally. A file
with local edits that haven't been pushed yet is left alone and reported at
the end, rather than being overwritten.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doenet_common as dc  # noqa: E402



def build_local_index():
    """contentId -> (path, sync_fields, stripped_body)"""
    index = {}
    for course in dc.COURSES:
        course_dir = os.path.join(dc.SYNC_ROOT, course)
        if not os.path.isdir(course_dir):
            continue
        for dirpath, _dirnames, filenames in os.walk(course_dir):
            for fn in filenames:
                if not fn.endswith(".doenetml"):
                    continue
                full_path = os.path.join(dirpath, fn)
                with open(full_path, "r", encoding="utf-8") as f:
                    text = f.read()
                fields, stripped_body = dc.split_sync_header(text)
                if fields:
                    index[fields["id"]] = (full_path, fields, stripped_body)
    return index


def mirror_path(path_parts, name, content_id, claimed_paths):
    """Build the mirrored path, disambiguating if another activity (a
    different contentId) already claimed the same path this run or on disk
    -- two different Doenet activities can share the exact same name."""
    parts = [dc.sanitize_path_component(p) for p in path_parts]
    base_name = dc.sanitize_path_component(name)
    candidate = os.path.join(dc.SYNC_ROOT, *parts, base_name + ".doenetml")
    if candidate not in claimed_paths and not os.path.exists(candidate):
        return candidate
    suffix = content_id[:6]
    disambiguated = os.path.join(dc.SYNC_ROOT, *parts, f"{base_name} - {suffix}.doenetml")
    return disambiguated


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--course", choices=list(dc.COURSES), default=None)
    parser.add_argument("--root", help="sync this folder (has a doenet-sync.json) instead of the three courses")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.root:
        if args.course:
            parser.error("--course and --root can't be combined")
        dc.configure_root(args.root)

    cookie = dc.get_cookie()
    courses = [args.course] if args.course else list(dc.COURSES)

    print("Indexing existing local files...")
    local_index = build_local_index()
    print(f"  {len(local_index)} local files already tracked.\n")

    claimed_paths = {entry[0] for entry in local_index.values()}
    created, updated, unchanged = 0, 0, 0
    skipped_local_edits = []

    for course in courses:
        print(f"=== {course} ===")

        def on_folder(path_parts):
            print(f"  scanning {' / '.join(path_parts)}...")

        for path_parts, item in dc.walk_course(course, cookie, on_folder=on_folder):
            if item.get("type") != "singleDoc":
                continue

            content_id = item["contentId"]
            remote_body = item["doenetML"]
            remote_hash = dc.body_hash(remote_body)
            version = item["doenetmlVersion"]["fullVersion"]
            num_variants = item["numVariants"]
            name = item["name"]

            if content_id in local_index:
                local_path, local_fields, local_stripped_body = local_index[content_id]
                local_current_hash = dc.body_hash(local_stripped_body)

                if local_current_hash != local_fields["hash"] and local_current_hash != remote_hash:
                    skipped_local_edits.append(local_path)
                    continue

                target_path = local_path
                if local_fields["hash"] == remote_hash and local_current_hash == remote_hash:
                    unchanged += 1
                    continue
                is_new = False
            else:
                target_path = mirror_path(path_parts, name, content_id, claimed_paths)
                claimed_paths.add(target_path)
                is_new = True

            new_text = dc.insert_or_update_sync_block(
                remote_body, content_id, version, num_variants, remote_hash
            )

            if args.dry_run:
                print(f"  [dry-run] would {'create' if is_new else 'update'}: {os.path.relpath(target_path, dc.SYNC_ROOT)}")
            else:
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                with open(target_path, "w", encoding="utf-8") as f:
                    f.write(new_text)

            if is_new:
                created += 1
            else:
                updated += 1

    print("\n=== Summary ===")
    print(f"  created:   {created}")
    print(f"  updated:   {updated}")
    print(f"  unchanged: {unchanged}")
    if skipped_local_edits:
        print(f"  skipped (local edits not yet pushed, NOT overwritten): {len(skipped_local_edits)}")
        for p in skipped_local_edits:
            print(f"    - {os.path.relpath(p, dc.SYNC_ROOT)}")


if __name__ == "__main__":
    main()
