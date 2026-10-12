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
