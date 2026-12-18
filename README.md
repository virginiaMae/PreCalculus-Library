# PreCalculus_Library

A local mirror of the Algebra, Trigonometry, and Probability course
libraries hosted on [doenet.org](https://doenet.org), so individual
activities can be edited (or batch-edited) with code assistance in VS Code
and then pushed back to the matching activity on Doenet.org.

This is a **parallel source**, not a replacement for doenet.org — the
canonical, student-facing copy is always the one on Doenet.org. This repo
is the working copy you edit locally before pushing changes up.

## Setup

```
cp .env.example .env
# then edit .env and paste in a fresh connect.sid cookie value (see .env.example)
```

## Workflow

**Pull** the latest content from Doenet.org (creates new files, updates
existing ones in place, never overwrites a file you've edited locally but
haven't pushed yet):

```
python3 scripts/doenet_pull.py
python3 scripts/doenet_pull.py --course Algebra   # just one course
python3 scripts/doenet_pull.py --dry-run           # preview only
```

**Edit** any `.doenetml` file directly, or ask Claude Code to make batch
edits across many files at once. Each file's first comment block carries
four tool-managed lines:

```
Doenet-Sync-ID: ft59DsfKKRz8ZwiAexnD3H
Doenet-Sync-Version: 0.7.28
Doenet-Sync-NumVariants: 26
Doenet-Sync-Hash: 3f9a1c7e12ab04de
```

Don't hand-edit those four lines — everything else in the file (including
the rest of that comment, Title/Author/About) is normal editing territory.
These lines only exist in your local copy; they are **never** sent to
Doenet.org, so the hosted source stays exactly what it would look like if
edited on the website.

**Push** your changes back:

```
python3 scripts/doenet_push.py path/to/one-activity.doenetml
python3 scripts/doenet_push.py --all               # push every changed file
python3 scripts/doenet_push.py --all --dry-run     # preview what would push
```

Before overwriting an activity, push re-checks the current content on
Doenet.org. If it changed since your last pull/push (e.g. someone edited it
directly on the website), that file is skipped with a `CONFLICT` message —
run `doenet_pull.py` again first, or re-run push with `--force` to overwrite
the remote copy anyway.

## Syncing other Doenet.org folders

The same scripts can mirror any other Doenet.org folder into a local
folder elsewhere on disk. Put a `doenet-sync.json` in that folder:

```
{
  "folderId": "kP4hWuV6gEEfpWrhmVjEYa",
  "ownerId": "pcKKBXm3cunporFKSGZD5D"
}
```

(`folderId` is the last part of the folder's doenet.org URL; `ownerId` is
optional and defaults to the account above.) Then pass `--root`:

```
python3 scripts/doenet_pull.py --root ../webwork-to-doenetml/umtymp-calculus1-f26
python3 scripts/doenet_push.py --root ../webwork-to-doenetml/umtymp-calculus1-f26 --all
```

The cookie still comes from this repo's `.env`.

## Keeping the LEAP question bank current

LEAP gets this library's problems through a question-bank JSON that is
imported by hand. `scripts/leap_sync.py` brings an export of that bank up
to date with the library:

```
# 1. sync the library with doenet.org first (pull/push above)
# 2. export a fresh bank from LEAP into ../LEAP/
python3 scripts/leap_sync.py "../LEAP/All Banks 10-22-2026.json"           # report only
python3 scripts/leap_sync.py "../LEAP/All Banks 10-22-2026.json" --write   # writes "... synced.json"
# 3. import "All Banks 10-22-2026 synced.json" into LEAP
# 4. delete the old copies of the imported banks in LEAP (the report lists them)
```

- **Only changed banks are imported.** LEAP's import adds banks rather than
  replacing them. So the synced file holds only the banks whose content
  changed, each labeled with the sync date, e.g.
  `Alg 1.1 - Algebra of real numbers / Properties (synced 10-23-2026)`.
  - The old copies must then be deleted in LEAP by hand.
  - A bank whose label has no sync date yet is always included, so the first
    dated sync replaces every bank.
  - `--all-banks` includes every bank regardless.
  - If a bank shows up twice in an export, the report flags it so the
    leftover copy can be deleted.

- **What it changes.** For each bank question linked to a library activity,
  the question's content is replaced with the library source. The
  `Doenet-Sync` header is stripped.
  - `LA - ` banks get the same source with `maxNumAttempts="1"` on every `<answer>`.
  - If the library has an `-LA` version of a problem (e.g. `Alg 18.1.1-LA ...`),
    the `LA - ` banks use that file as is.
- **What it never changes.** Questions that aren't from the library, points,
  and the export file itself.
- **`leap-map.json`** (this repo) links each bank question label to a library
  activity by `Doenet-Sync-ID`.
  - New labels are mapped automatically by problem number. Entries with a
    `review` note deserve a look.
  - Set `"id": null` to leave a question alone, or add `"skip": true` to freeze it.
- **LEAP-side edits.** The script keeps `../LEAP/leap-sync-state.json`. A
  question edited in LEAP after the last sync is reported as a `CONFLICT` and
  kept. Pass `--force "<question label>"` to overwrite it.
- **`variant_indexes`** lists the variant numbers LEAP picks from.
  - DoenetML wraps an out-of-range index back into range, so a mismatch never
    breaks a problem. It only makes some variants come up more often.
  - `--variants match` sets the list to `1..N` for files with
    `<variantControl numVariants="N"/>`. Doenet.org's own `NumVariants` isn't
    trusted for this; it can be stale.
- **Each report also lists** library activities that aren't in any bank (add
  them in LEAP) and bank questions with no library activity yet. Those are
  tracked in `../LEAP/missing-from-library-checklist.md`.

## Problem catalog

<https://virginiamae.github.io/PreCalculus-Library/> is the starting point for
instructors. Its "Start here" tab gives each course offering a LEAP file to
download (one bank per assignment) and import steps; link straight to a course
with `#<offering>`, e.g. `…/PreCalculus-Library/#MA1155`. It also lists every
problem with a doenet.org preview, the course assignments that use it, and
hand-kept notes; "Show maintainer details" adds source links, versions and
LEAP banks. GitHub Pages serves it from `docs/`, and
`scripts/build_catalog.py` regenerates it; never edit `docs/` by hand. Its
inputs are in `catalog/` (see `catalog/README.md`). To update it:

```
# after pulling from doenet.org, and after each LEAP import:
python3 scripts/build_catalog.py --leap-export "../LEAP/All Banks <date>.json"
# after editing catalog/assignments/*.csv or catalog/notes.csv:
python3 scripts/build_catalog.py
git add catalog docs && git commit -m "Rebuild catalog" && git push
```

## Unique graph names

A page that shows several DoenetML documents at once, like a LEAP assignment,
breaks when two documents render a graph with the same id. Every graph in the
library therefore carries a name built from its problem number, for example
`alg_8_3_7_g1`.

After adding or editing problems that contain graphs:

```
scripts/verify_graph_names.sh                    # check the proposed renames in the DoenetML engine
python3 scripts/unique_graph_names.py --apply    # then apply them
python3 scripts/doenet_push.py --all
```

- `unique_graph_names.py` renames graphs and updates their `$name`
  references. It also names unnamed `conditionalContent`/`select`/`repeat`
  blocks that hold a graph.
- It's safe to rerun: graphs that already carry their file's prefix are skipped.
- `verify_graph_names.sh` needs a built DoenetML checkout. It uses the fork in
  `../DoenetML-fork/DoenetML` unless you set `DOENETML_DIR`.
- The check runs each changed file before and after the rename, and flags:
  - graph ids that are still shared or fall back to `_id_N`
  - new errors or warnings
  - values that differ

  If a file draws fresh random numbers on every load, its values will differ
  even without the rename. Run the unchanged file twice to rule that out.

## Known limitations

- Only handles individual activities (`singleDoc` type) — problem
  sets/question banks as containers aren't separately editable files here.
- `numVariants` is carried over as-is on push, not recomputed. If an edit
  changes how many variants the activity actually generates, double-check
  the count in the Doenet editor afterward.
- Session cookies expire/rotate — refresh `.env` when pull/push starts
  failing with an auth-looking error.
- Creating a brand-new activity from scratch locally (a file with no
  `Doenet-Sync-ID` yet) isn't supported by `doenet_push.py` — only editing
  activities that already exist on Doenet.org.
