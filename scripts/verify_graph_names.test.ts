// Checks unique_graph_names.py in the real DoenetML core. Run it through
// scripts/verify_graph_names.sh, which copies this file into a DoenetML
// checkout's packages/doenetml-worker-javascript/src/test/ and removes it after.
//
// For each {path, prefix, before, after} pair it records the rendered graph
// ids, any new diagnostics, and which components compute different values
// once the prefixes are stripped back out.
import { describe, it, vi } from "vitest";
import fs from "fs";
import { createTestCore } from "./utils/test-core";

const Mock = vi.fn();
vi.stubGlobal("postMessage", Mock);
vi.mock("hyperformula");

const PAIRS = process.env.GRAPH_PAIRS!;
const OUT = process.env.GRAPH_OUT!;

// Keys that legitimately change when names change or text shifts.
function isNoise(key: string) {
    return (
        ["position", "doenetML", "name", "componentName", "rootName", "id", "stateId"].includes(key) ||
        key.endsWith("Position") ||
        key.endsWith("Dependencies") ||
        key.endsWith("DependenciesAtSubmit")
    );
}

function unprefix(s: string, prefix: string) {
    return s.split(prefix + "_").join("");
}

async function inspect(doenetML: string) {
    const { core } = await createTestCore({ doenetML });
    const inner: any = (core as any).core;
    const rootNames: Record<number, string> = inner.rootNames ?? {};
    const graphIds: string[] = [];
    for (const comp of Object.values<any>(inner._components ?? inner.components ?? {})) {
        if (comp?.componentType === "graph") {
            const idx = comp.componentOrAdaptedIdx ?? comp.componentIdx;
            graphIds.push(rootNames[idx] ?? `_id_${idx}`);
        }
    }
    const diags = (inner.diagnostics ?? []).map((d: any) => `${d.type}:${d.message}`);
    const state = await core.returnAllStateVariables(false, false);
    const flat: Record<string, string> = {};
    for (const c of Object.values<any>(state)) {
        flat[`${c.componentIdx}:${c.componentType}`] = JSON.stringify(c.stateValues, (key, value) =>
            isNoise(key) ? undefined : value,
        );
    }
    return { graphIds, diags, flat };
}

describe("verify graph renames", () => {
    it("before vs after", { timeout: 3_600_000 }, async () => {
        const all = JSON.parse(fs.readFileSync(PAIRS, "utf8"));
        const pairs = all.slice(
            Number(process.env.GRAPH_START ?? 0),
            Number(process.env.GRAPH_END ?? all.length),
        );
        const results: any[] = [];
        for (const p of pairs) {
            const r: any = { path: p.path };
            try {
                const a = await inspect(p.before);
                const b = await inspect(p.after);
                r.beforeIds = a.graphIds;
                r.afterIds = b.graphIds;
                r.newDiags = b.diags
                    .map((d: string) => unprefix(d, p.prefix))
                    .filter((d: string) => !a.diags.includes(d));
                r.componentsBefore = Object.keys(a.flat).length;
                r.componentsAfter = Object.keys(b.flat).length;
                r.stateDiffs = [];
                r.samples = [];
                for (const k of new Set([...Object.keys(a.flat), ...Object.keys(b.flat)])) {
                    const x = a.flat[k];
                    const y = b.flat[k] && unprefix(b.flat[k], p.prefix);
                    if (x === y) continue;
                    r.stateDiffs.push(k);
                    if (r.samples.length < 3 && x && y) {
                        let i = 0;
                        while (i < x.length && x[i] === y[i]) i++;
                        r.samples.push([k, x.slice(Math.max(0, i - 60), i + 80), y.slice(Math.max(0, i - 60), i + 80)]);
                    }
                }
            } catch (e: any) {
                r.error = String(e?.message ?? e).slice(0, 300);
            }
            results.push(r);
            fs.writeFileSync(OUT, JSON.stringify(results));
        }
    });
});
