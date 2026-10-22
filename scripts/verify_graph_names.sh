#!/bin/zsh
# Check the renames unique_graph_names.py WOULD make, in the real DoenetML core.
# Run this BEFORE `unique_graph_names.py --apply` (afterwards there's nothing
# left to compare).
#
#   scripts/verify_graph_names.sh                 # every file that would change
#   scripts/verify_graph_names.sh path/to/a.doenetml ...
#
# Needs a built DoenetML checkout (wasm + node_modules); defaults to the fork
# in "DoenetML Batch Conversion". Override with DOENETML_DIR=/path/to/DoenetML.
# The test file is copied in for the run and always removed afterwards.
# Batches of 25 keep the vitest worker from running out of memory.
set -e
REPO="${0:A:h:h}"
DOENETML_DIR="${DOENETML_DIR:-$REPO/../DoenetML Batch Conversion/DoenetML}"
WORKER="$DOENETML_DIR/packages/doenetml-worker-javascript"
TEST="$WORKER/src/test/verifyGraphNames.test.ts"
[[ -f "$DOENETML_DIR/packages/doenetml-worker-rust/lib-js-wasm-binding/pkg/lib_doenetml_worker_bg.wasm" ]] \
  || { echo "No built DoenetML at $DOENETML_DIR (set DOENETML_DIR)"; exit 1; }

TMP=$(mktemp -d)
trap 'rm -f "$TEST"; rm -rf "$TMP"' EXIT

python3 "$REPO/scripts/unique_graph_names.py" --pairs "$TMP/pairs.json" "$@" | tail -1
N=$(python3 -I -c "import json,sys;print(len(json.load(open(sys.argv[1]))))" "$TMP/pairs.json")
[[ $N -eq 0 ]] && { echo "Nothing would change -- nothing to verify."; exit 0; }

cp "$REPO/scripts/verify_graph_names.test.ts" "$TEST"
cd "$WORKER"
for ((i=0; i<N; i+=25)); do
  echo "  checking files $((i+1))-$(( i+25 < N ? i+25 : N )) of $N..."
  GRAPH_PAIRS="$TMP/pairs.json" GRAPH_OUT="$TMP/results_$i.json" GRAPH_START=$i GRAPH_END=$((i+25)) \
    npx vitest run src/test/verifyGraphNames.test.ts >"$TMP/log_$i.txt" 2>&1 \
    || { echo "    vitest failed for this batch -- see output below"; tail -20 "$TMP/log_$i.txt"; }
done

python3 -I - "$TMP" "$N" <<'EOF'
import collections, glob, json, sys
tmp, n = sys.argv[1], int(sys.argv[2])
R = [r for f in glob.glob(tmp + "/results_*.json") for r in json.load(open(f))]
ok = [r for r in R if "error" not in r]
after = collections.Counter(i for r in ok for i in r["afterIds"])
before = collections.Counter(i for r in ok for i in r["beforeIds"])
print(f"\nVerified {len(R)} of {n} files.")
print(f"  graph ids: {sum(before.values())} before ({sum(k for k in before.values() if k > 1)} colliding) -> "
      f"{sum(after.values())} after ({sum(k for k in after.values() if k > 1)} colliding, "
      f"{sum(1 for i in after if i.startswith('_id_'))} '_id_' fallbacks)")
problems = 0
for r in R:
    issues = []
    if "error" in r: issues.append("ERROR " + r["error"])
    else:
        if r["newDiags"]: issues.append("new diagnostics: " + "; ".join(r["newDiags"][:3]))
        if r["componentsBefore"] != r["componentsAfter"]: issues.append(f"components {r['componentsBefore']} -> {r['componentsAfter']}")
        if any(i.startswith("_id_") for i in r["afterIds"]): issues.append("graph still has an _id_ fallback id: " + ", ".join(r["afterIds"]))
        if r["stateDiffs"]: issues.append("values differ in " + ", ".join(r["stateDiffs"][:4])
                                          + " (rerun on the unchanged file to rule out randomness)")
    if issues:
        problems += 1
        print("\n  " + r["path"] + "".join("\n      " + i for i in issues))
        for k, a, b in r.get("samples", [])[:2]:
            print(f"      {k}\n        before: {a}\n        after:  {b}")
dups = [i for i, k in after.items() if k > 1]
if dups: print("\n  ids shared between checked files:", ", ".join(dups[:10]))
missing = n - len(R)
if missing: print(f"\n  {missing} files didn't finish (worker crash?) -- rerun with those paths.")
print("\nAll clear." if not (problems or dups or missing) else f"\n{problems} file(s) to look at.")
EOF
