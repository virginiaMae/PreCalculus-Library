# Catalog inputs

These files feed the problem catalog at
<https://virginiamae.github.io/PreCalculus-Library/>, which
`scripts/build_catalog.py` builds into `docs/`. The page is generated, never
edited by hand: change a file here (or a problem in the library), rebuild, and
commit.

## `assignments/<course offering>.csv`

One file per course offering, e.g. `MA1031_main.csv`; the file name is how
the offering is listed on the page. Keep the layout of the course planning
sheet (export it from Sheets or Excel as CSV):

```
MA 1031 Assignments,,
Week 1 Module 1: Intro to Course and Recursions,,
HW 2.2 Sequences,,
Problem #,Bank #,Bank Title
1,Alg 18.1.1,Given recursive formula for an arithmetic sequence find a_n (version 1)
2,Alg 18.1.4,Given explicit formula for an arithmetic sequence find a_n
```

- **First line**: the offering's title.
- **A line with only text in the first column**: an assignment name if the
  `Problem #,Bank #,Bank Title` header comes right after it, otherwise a
  heading (week, module) that groups the assignments below it.
- **Problem rows**: `Problem #` is the slot in the assignment, `Bank #` is
  the library problem number (`Alg 18.1.1`, `Trig 2.10.14b`, `Alg 18.1.1-LA`),
  and `Bank Title` is optional. The build checks it against the library
  title to catch a mistyped number.
- Empty lines are ignored.

### Points (optional)

Add a `Points` column to the header row to set a problem's points in the
LEAP download; problems without a value get 1. On a `Select N` row it is the
points for every problem in that pool.

```
Problem #,Bank #,Bank Title,Points
1,Alg 18.1.1,Given recursive formula ...,2
Select 3,Alg 10.5.1,,1.5
```

### The LEAP download

Each CSV also becomes `docs/leap/<offering>-leap-banks.json`, the file behind
the page's "Download for LEAP" button: one bank per assignment (its fixed
problems, in order) and one bank per random pool, each labeled
`<offering> - <assignment> (...) (MM-DD-YYYY)`. The date only changes when the
course's banks change, so a rebuild with nothing new leaves the file alone.
Problems that aren't in the library are left out.

### Random problems

When LEAP picks problems at random, put `Select N` in the `Problem #`
column. The pool is one of these:

- **Listed problems**: the problems on that row and the rows under it
  that have an empty `Problem #`.

  ```
  Select 5,Alg 10.5.1,Simplify the difference of two rational expressions
  ,Alg 10.5.2,Add two rational expressions; numerators are constants
  ,Alg 10.5.3,Subtract two rational expressions; numerators are constants
  ```

- **A whole section**: a section number in `Bank #`, with its course prefix.

  ```
  Select 4,Alg 17.2,
  ```

  Every non-draft problem in the library numbered `Alg 17.2.*` is in the
  pool. A numbered row with a section (`1,Alg 17.2,`) is one problem from
  that section. Rows like `2,,` that only hold the place of the other picks
  are fine to leave in.

The page shows a random slot as "N problems chosen from …" with its pool,
and marks those problems "(random)" where it lists their uses.

The build prints any row it can't place: an unknown problem number, a
section without `Alg`/`Trig`/`Prob`, a title that doesn't match the number,
or a problem row outside an assignment. Fix those rows and rebuild.

## `notes.csv`

Hand-kept notes, one row per problem, keyed by its Doenet-Sync ID (the
`problem` column is only there for reading). Fill in `accessibility` (e.g.
`reviewed 12/2026`, `graph needs a description`) and `notes`. The build adds
a row for each new problem and never changes cells you've written.

## `leap-banks.json`

Which questions each LEAP bank holds, taken from a LEAP export. Don't edit
it: refresh it when the banks change (after a `leap_sync.py` import):

```
python3 scripts/build_catalog.py --leap-export "../LEAP/All Banks <date>.json"
```

## `course-descriptions.csv`

One row per course offering (`offering, name, description`). The name is shown
in the course menus ("MA1155 · Intensive PreCalculus") and the description
next to the course picker on the "Start here" tab. The build adds a row for each new
offering and never changes descriptions you've written.
