#!/usr/bin/env python3
"""Give every <graph> in the library a name that is unique across ALL files.

Why: a page that shows several DoenetML documents at once (a LEAP
assignment) breaks when two of them render a graph with the same HTML id.
DoenetML uses a graph's name as its id when the name is unique in the file,
and otherwise falls back to "_id_<n>", which repeats from file to file. So
every graph needs a name that no other file uses.

Scheme: the file's problem number becomes a prefix -- "Alg 8.3.7" ->
"alg_8_3_7". A named graph keeps its old name after the prefix
(g1 -> alg_8_3_7_g1) and every "$g1" reference follows; an unnamed graph
gets the next free alg_8_3_7_g<k>. "-LA" versions get "_la"; drafts,
unnumbered files and numbers shared by two files add the first 6
characters of their Doenet-Sync-ID, so prefixes never repeat.

Usage:
    python3 scripts/unique_graph_names.py                 # report only
    python3 scripts/unique_graph_names.py --apply         # rewrite files
    python3 scripts/unique_graph_names.py --pairs out.json  # before/after bodies for verification

Safe to rerun: a graph whose name already starts with its file's prefix is
left alone, so a rerun only picks up graphs added since.
"""

import argparse
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import doenet_common as dc  # noqa: E402
import leap_sync  # noqa: E402

COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
GRAPH_TAG_RE = re.compile(r"<graph\b[^>]*?/?>")
NAME_ATTR_RE = re.compile(r'\bname="([^"]*)"')
ANY_NAME_RE = re.compile(r'<[\w-]+\b[^>]*?\bname="([^"]*)"')


def prefix_for(info, shared_numbers):
    number = leap_sync.problem_number(info["name"])
    sync_id = info["id"]
    if number and not info["draft"]:
        course, num = number.split(" ")
        prefix = course.lower() + "_" + num.replace(".", "_")
        if info["la"]:
            prefix += "_la"
        if (number, info["la"]) in shared_numbers:
            prefix += "_" + sync_id[:6]
        return prefix
    return "doc_" + sync_id[:6]


def outside_comments(text):
    """Spans of text that are not inside <!-- comments -->."""
    spans, pos = [], 0
    for m in COMMENT_RE.finditer(text):
        spans.append((pos, m.start()))
        pos = m.end()
    spans.append((pos, len(text)))
    return spans


def in_spans(i, spans):
    return any(a <= i < b for a, b in spans)


TAG_RE = re.compile(r"<(/?)([A-Za-z][\w-]*)\b([^>]*?)(/?)>")
# A graph inside one of these is rendered as a copy whose id runs through the
# container, so an unnamed container leaves the graph with a "_id_<n>" id.
CONTAINERS = {"conditionalContent", "select", "repeat", "repeatForSequence"}


def unnamed_containers_of_graphs(body, spans):
    """Start offsets of unnamed container tags that enclose a <graph>."""
    stack, found = [], set()
    for m in TAG_RE.finditer(body):
        if not in_spans(m.start(), spans):
            continue
        closing, tag, attrs, selfclose = m.groups()
        if closing:
            while stack and stack.pop()[0] != tag:
                pass
            continue
        if tag == "graph":
            found.update(pos for t, pos, named in stack if t in CONTAINERS and not named)
        if not selfclose:
            stack.append((tag, m.start(), bool(NAME_ATTR_RE.search(attrs))))
    return sorted(found)


def ref_re(name):
    # $g1, $g1.xMin, $(g1), $(g1.xMin) -- but not $g10 or $g1_cos
    return re.compile(r"\$(\(?)" + re.escape(name) + r"(?![\w-])")


def rename_graphs(body, prefix):
    """Return (new_body, notes, problems)."""
    spans = outside_comments(body)
    graphs = [m for m in GRAPH_TAG_RE.finditer(body) if in_spans(m.start(), spans)]
    if not graphs:
        return body, [], []

    all_names = collections.Counter(
        m.group(1) for m in ANY_NAME_RE.finditer(body) if in_spans(m.start(), spans)
    )
    graph_names = [(NAME_ATTR_RE.search(g.group(0)) or [None, None])[1] for g in graphs]
    taken = set(all_names)
    notes, problems = [], []

    # Old names that aren't graphs-only (another element shares the name) are
    # too ambiguous to rename by text; leave the whole file for a human.
    graph_name_counts = collections.Counter(n for n in graph_names if n)
    for n, k in graph_name_counts.items():
        if all_names[n] > k:
            problems.append(f'"{n}" names both a graph and another element')
    if problems:
        return body, notes, problems

    def fresh(candidate):
        new, k = candidate, 2
        while new in taken:
            new, k = f"{candidate}_{k}", k + 1
        taken.add(new)
        return new

    new_names = []
    unnamed_k = 0
    for n in graph_names:
        if n and n.startswith(prefix + "_"):
            new_names.append(n)  # already done on an earlier run
        elif n:
            new_names.append(fresh(f"{prefix}_{n}"))
        else:
            unnamed_k += 1
            while f"{prefix}_g{unnamed_k}" in taken:
                unnamed_k += 1
            new_names.append(fresh(f"{prefix}_g{unnamed_k}"))

    # Rewrite the graph tags (back to front so offsets stay valid).
    out = body
    for g, old, new in reversed(list(zip(graphs, graph_names, new_names))):
        if old == new:
            continue
        tag = g.group(0)
        if old:
            tag = NAME_ATTR_RE.sub(f'name="{new}"', tag, count=1)
        else:
            tag = "<graph" + f' name="{new}"' + tag[len("<graph"):]
        out = out[: g.start()] + tag + out[g.end():]

    # Rewrite references. A name used by several graphs in one file resolves
    # to the nearest one; we send each reference to the closest graph of that
    # name that starts before it (the verifier checks the result in DoenetML).
    renamed = [(old, new) for old, new in zip(graph_names, new_names) if old and old != new]
    if renamed:
        spans = outside_comments(out)
        starts = [m.start() for m in GRAPH_TAG_RE.finditer(out) if in_spans(m.start(), spans)]
        by_old = collections.defaultdict(list)
        for pos, old, new in zip(starts, graph_names, new_names):
            if old and old != new:
                by_old[old].append((pos, new))
        for old, targets in by_old.items():
            if len(targets) > 1 and ref_re(old).search(out):
                notes.append(f'"{old}" names {len(targets)} graphs; references sent to the nearest preceding one')

            def repl(m, targets=targets, spans=spans):
                if not in_spans(m.start(), spans):
                    return m.group(0)
                before = [new for pos, new in targets if pos < m.start()]
                new = before[-1] if before else targets[0][1]
                return "$" + m.group(1) + new
            out = ref_re(old).sub(repl, out)

    # Name unnamed containers that hold a graph (back to front again).
    spans = outside_comments(out)
    containers = unnamed_containers_of_graphs(out, spans)
    k = 0
    named = []
    for pos in containers:
        k += 1
        while f"{prefix}_c{k}" in taken:
            k += 1
        named.append((pos, fresh(f"{prefix}_c{k}")))
    for pos, new in reversed(named):
        tag = TAG_RE.match(out, pos).group(2)
        insert_at = pos + 1 + len(tag)
        out = out[:insert_at] + f' name="{new}"' + out[insert_at:]
    if named:
        notes.append(f"named {len(named)} container(s) holding graphs")

    changed = sum(1 for old, new in zip(graph_names, new_names) if old != new)
    if changed:
        notes.insert(0, f"{changed} graph(s) renamed")
    return out, notes, problems


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="rewrite the library files")
    parser.add_argument("--pairs", help="write [{path, before, after}] JSON for the DoenetML verifier")
    parser.add_argument("paths", nargs="*", help="limit to these files")
    args = parser.parse_args()

    library = leap_sync.load_library()
    for cid, info in library.items():
        info["id"] = cid
    number_count = collections.Counter(
        (leap_sync.problem_number(i["name"]), i["la"])
        for i in library.values() if leap_sync.problem_number(i["name"]) and not i["draft"]
    )
    shared = {k for k, v in number_count.items() if v > 1}

    only = {os.path.relpath(os.path.abspath(p), dc.REPO_ROOT) for p in args.paths}
    prefixes = collections.Counter()
    changed, skipped, pairs = [], [], []
    for cid, info in sorted(library.items(), key=lambda kv: kv[1]["path"]):
        if only and info["path"] not in only:
            continue
        prefix = prefix_for(info, shared)
        prefixes[prefix] += 1
        new_body, notes, problems = rename_graphs(info["body"], prefix)
        if problems:
            skipped.append((info["path"], problems))
            continue
        if new_body == info["body"]:
            continue
        changed.append((info["path"], notes))
        pairs.append({"path": info["path"], "prefix": prefix, "before": info["body"], "after": new_body})
        if args.apply:
            path = os.path.join(dc.REPO_ROOT, info["path"])
            with open(path, "r", encoding="utf-8") as f:
                fields, _body = dc.split_sync_header(f.read())
            # Keep the recorded hash: push compares against it to see the edit.
            with open(path, "w", encoding="utf-8") as f:
                f.write(dc.render_sync_block(cid, fields["version"], fields["numvariants"], fields["hash"]) + new_body)

    dup_prefixes = [p for p, k in prefixes.items() if k > 1]
    if dup_prefixes:
        raise SystemExit(f"BUG: prefixes not unique: {dup_prefixes}")

    print(f"{len(changed)} files {'changed' if args.apply else 'would change'}.")
    for path, notes in changed:
        extra = [n for n in notes if "renamed" not in n]
        if extra:
            print(f"  NOTE {path}\n       " + "\n       ".join(extra))
    if skipped:
        print(f"\nSkipped {len(skipped)} files -- fix by hand:")
        for path, problems in skipped:
            print(f"  {path}\n       " + "\n       ".join(problems))
    if args.pairs:
        with open(args.pairs, "w", encoding="utf-8") as f:
            json.dump(pairs, f)
        print(f"\nWrote {len(pairs)} before/after pairs to {args.pairs}")
    if not args.apply:
        print("\nReport only -- rerun with --apply to rewrite the files.")


if __name__ == "__main__":
    main()
