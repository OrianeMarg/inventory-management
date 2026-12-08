---
name: vue-component-optimizer
description: Analyze Vue 3 component structure and suggest performance and code-reuse optimizations for the client app (client/src). Use this skill whenever the user asks to review, audit, optimize, refactor, slim down, or speed up Vue components or views, asks what is duplicated or copy-pasted across components or modals, wants to split a large .vue file like Dashboard.vue, asks about re-renders, computed vs methods, v-for keys, shallowRef, lazy loading, or shared composables/base components, even if they never say "optimize" or name this skill.
---

# Vue component optimizer

Produce an evidence-based review of Vue components: where they are slow, and where
code is duplicated and should be shared. The bundled script finds candidates quickly
and consistently, even in 1000-line files; your job is to verify each candidate by
reading the code, judge whether it matters, and turn it into a concrete, ranked
suggestion. The script is regex-based, so treat its output as leads, not verdicts.

## Workflow

1. **Pick the scope** from the request: one file, a folder, or all of `client/src`.
   If the user did not say, use `client/src`.

2. **Run the analyzer** from the repo root and read the JSON once (do not re-grep for
   the same things):
   ```bash
   node .claude/skills/vue-component-optimizer/scripts/analyze_vue.mjs <path> [--max N]
   ```
   Output sections: `summary` (counts, largest files), `reuseTargets` (composables and
   utils that already exist), `crossFile` (duplicate SVGs, similar components, duplicate
   CSS, duplicate markup, duplicate script), and `files[]` with per-file `findings`
   (each has `kind`, `line`, `detail`). If it exits non-zero, check the path.

3. **Verify before you report.** Open the flagged regions (use Read with offset/limit
   around the reported line). Drop false positives and note why when it is not obvious.
   For anything involving reactivity (shallowRef, watcher changes) read how the value is
   used, because a wrong suggestion there introduces bugs rather than speed.
   Triage `method-in-template` by function, never as one group. Entries flagged
   `likelyFormatter` (money, formatDate) are cheap. A helper that filters, groups or
   aggregates a list (names like `get*By*`, `calculate*`, or a body with
   `.filter/.reduce`) re-runs that work on every render, once per call site: look at
   `callSites` and rank by that count (for example one helper called 12 times in a
   template is a top finding, not a formatter).
   Read `references/patterns.md` for the entry that matches each finding kind; it holds
   the fix recipe, the traps, and the ranking guide.

4. **Look at what the script cannot see.** It reads templates and class names, not
   data flow or how code relates to shared helpers, and these two areas produced real
   findings in past runs, so check them by hand for every file in scope:
   - *Data loading*: compare each `loadData`/watcher with the "Data Loading Pattern" in
     `client/CLAUDE.md` (reset `error` at the start, `finally` clears `loading`). Look
     for refetching on every filter change an endpoint that takes no filters (check
     `server/main.py` and `client/src/api.js`), no guard against a slow earlier response
     overwriting a newer one, fetching a whole collection only to build a lookup, and
     `loading` swapping the whole page so cards and modals unmount on each filter change.
   - *Bypassed shared helpers*: grep the scope for `toLocaleString`, `Intl.`, `formatDate`,
     `translate*` and status-to-class helpers, and compare with `client/src/utils/` and
     `client/src/composables/`. A helper that exists but is re-implemented (or ignored)
     per file is a reuse finding, and when the copies behave differently (locale, thresholds,
     empty-value guards) it is also a correctness finding. Note that `client/CLAUDE.md`'s
     generic number-formatting snippet is a fallback; where `utils/currency.js` applies
     (it handles currency conversion), prefer it.

5. **Apply the repo's own extraction thresholds.** Read the "Code Organization" and
   "Performance Considerations" sections of `client/CLAUDE.md` before ranking. It says to
   extract a component when the template is over 100 lines, the logic is over 150 lines,
   it is reused, or it has a distinct responsibility, and to create a composable for shared
   state, reusable logic and API interaction. Quote the threshold when you recommend a
   split ("template is 295 lines vs the 100-line guideline") so the suggestion rests on the
   team's own rule.

6. **Check what already exists** before proposing new files. `reuseTargets` lists the
   current composables and utils (for example `useFilters`, `useI18n`, `currency.js`).
   If a component re-implements one of them, the suggestion is "use the existing one".

7. **Write the report** in the format below. Be specific: a reviewer should be able to
   act on each item without re-investigating.

8. **Offer to apply** the suggestions; do not edit anything during analysis. Ask which
   items the user wants. See "Applying changes".

## Report format

```
# Vue optimization report: <scope>

## Summary
<2-4 sentences: what you analyzed (N files), the 2-3 biggest opportunities, and
the overall picture.>

## Top opportunities
| # | Finding | Category | Impact | Effort | Where |
|---|---------|----------|--------|--------|-------|
| 1 | ... | reuse / performance / correctness | High/Med/Low | S/M/L | path:line (every row) |

## Details
### 1. <title>
- **Evidence**: file:line references and numbers (e.g. "same 14-line close-button
  header in 7 modals").
- **Why it matters**: one sentence on the cost (re-renders, bundle size, maintenance).
- **Suggested change**: the concrete refactor. For a shared component, give its name,
  props, emits and slots. For a computed, show the before/after of the key lines.
- **Risks / how to verify**: what could break and how to check (behavior to retest).

## Lower priority / not worth doing
<Short list, including candidates you checked and rejected, so the user knows they
were considered.>
```

Every row in the table needs a `path:line` (or `path:start-end`) in the Where column,
including file-level and duplication findings. For "same block copied into N files" give
one line per file (`BacklogDetailModal.vue:9`, `CostDetailModal.vue:9`, ...) and for "this
file is too big" give the template and script ranges. A reviewer jumps straight from the
table to the code, so a bare file name or a glob like `components/*Modal.vue` sends them
searching. The analyzer output already has these lines (`locations`, `callSites`, `line`).

Rank with the guide at the bottom of `references/patterns.md` (impact x breadth over
effort). If the user asked for "top N", give exactly N in the table and put the rest in
one line. Keep the report proportional: a single-file request needs a short report, a
whole-app audit needs the full structure.

Report real numbers (occurrences, lines saved, number of call sites) rather than
adjectives. Do not pad with generic Vue advice that the code does not need. If the
code is already fine in an area, say so in a line.

## Project conventions to respect in every suggestion

These come from this repo's CLAUDE.md; a suggestion that violates them will be rejected
in review.
- Use unique, stable `v-for` keys (`sku`, `month`, `id`), never the loop index.
- Validate dates before calling `.getMonth()` and similar.
- Filters (Time Period, Warehouse, Category, Order Status) flow through `useFilters` and
  `client/src/api.js`; keep raw data in refs and derived data in computeds.
- Design system: slate/gray palette, green/blue/yellow/red status colors, custom SVG
  charts, CSS grid, **no emojis** in the UI. Shared styles live in `client/src/App.vue`.
- Document non-obvious logic changes with comments.
- The repo is public: nothing in a suggestion or edit should include credentials,
  internal hostnames, or registry URLs.

## Applying changes

Only after the user picks items:
- CLAUDE.md requires that creating or significantly modifying a `.vue` file is
  delegated to the `vue-expert` subagent. Hand it the exact approved items, the
  file paths, the proposed component API, and the conventions above. Small edits to
  `.js` composables can be done directly.
- Do refactors one item at a time so a regression is easy to localize; keep the
  rendered output identical (these are refactors, not redesigns).
- Afterwards run the `test` skill (frontend and backend tests) and, for UI-affecting
  changes, check the affected views in the browser with the Playwright MCP tools against
  `http://localhost:3000` (use the `start` skill if the servers are not running).
- Summarize what changed and what was verified; do not claim a verification you
  did not run.
