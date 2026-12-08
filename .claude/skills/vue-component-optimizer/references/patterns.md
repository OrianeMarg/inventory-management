# Optimization patterns catalog

Read the section that matches the finding you are writing up. Each entry says
when the pattern applies, why it matters, and what the fix looks like, so your
suggestion can be concrete instead of generic.

Contents: Performance (P1-P8), Reuse (R1-R7), Correctness risks (C1-C2),
Ranking guide.

## Performance

### P1. Method called from the template -> computed
- **Signal**: `method-in-template`. A function is called in `{{ }}` or a binding.
- **Why**: Methods re-run on every render of the component; computeds cache until
  their reactive inputs change. It matters most when the function filters, sorts
  or aggregates a list, or when it is called inside a `v-for` (N calls per render).
- **Fix**: Turn it into a `computed`. If it takes an argument per item (for
  example `getOrdersByStatus('shipped')`), precompute a map once:
  `const ordersByStatus = computed(() => groupBy(orders.value, 'status'))` and read
  `ordersByStatus.value.shipped`.
- **Count the call sites**: the script merges repeated calls into one finding with
  `callSites`. A list-filtering helper called 12 times in one template (for example
  `getForecastsByTrend` in Demand.vue) does 12 full passes per render and belongs in a
  top-5 audit; do not let a long list of cheap formatter hits hide it.
- **Skip**: Pure, cheap formatters (`money(x)`, `formatDate(d)`) are fine as functions
  unless they run thousands of times. Call them out as low priority at most.

### P2. Array transforms inside template expressions
- **Signal**: `heavy-template-expression` (`.filter/.map/.reduce/.sort` in the template).
- **Fix**: Move into a `computed` and give it a name that says what it is.
- **Gotcha**: `.sort()` mutates the source array; use `[...list].sort()` or `toSorted()`.

### P3. v-if on the same element as v-for
- **Signal**: `v-if-with-v-for`.
- **Why**: The `v-if` is evaluated per item and, in Vue 3, has higher priority than
  `v-for` so it cannot see the loop variable (a common bug source).
- **Fix**: Filter in a computed and loop over the filtered list, or wrap in
  `<template v-for>` with the `v-if` on the inner element.

### P4. Deep reactivity on large, replaced-not-mutated data
- **Signal**: `array-ref` (`const x = ref([])`).
- **Why**: `ref` makes the whole structure deeply reactive. Lists fetched from the API
  and replaced wholesale (`items.value = await fetch...`) gain nothing from deep proxies.
- **Fix**: `shallowRef([])` when the code only ever reassigns `.value`. Do **not**
  suggest it if the code does `items.value[i].qty++` or `push`: those need deep or
  `triggerRef`. Read the usages before recommending.

### P5. Load heavy components lazily
- **Signal**: `static-import` of `*Modal.vue` or views.
- **Why**: Modals are only shown on demand but their code (and CSS) ships in the first
  bundle. Several of the repo's modals are 400-680 lines.
- **Fix**: `const PurchaseOrderModal = defineAsyncComponent(() => import('./PurchaseOrderModal.vue'))`;
  for views, lazy route imports. Keep `v-if` on the modal so it is not even created
  until opened. Only worth it for large components.

### P6. Watchers that should be computeds or narrower
- **Signal**: `watcher` with `deep`, `immediate`, or many sources.
- **Why**: A watcher that only derives state is a computed in disguise; a deep watcher
  traverses the entire object on every change.
- **Fix**: Replace derive-only watchers with `computed`; watch a specific getter
  (`() => filters.period`) instead of `deep: true`. A multi-source watcher that triggers
  a refetch (like this app's four-filter reload) is legitimate: just confirm it is not
  fired several times for one user action (debounce or batch if so).

### P7. Static or rarely changing subtrees
- **Signal**: big template regions rendered from data that changes rarely.
- **Fix**: `v-once` for truly static blocks, `v-memo="[dep1, dep2]"` for large `v-for`
  rows that re-render needlessly. Use sparingly and only with a measured or obvious
  cost; both make code harder to read.

### P8. Data-loading waste (invisible to the script; read the code)
- **Signals**: a `watch` on filters that calls a `loadData` which fetches several endpoints.
- **Check each of these**:
  - An endpoint that takes no filters (look at its signature in `client/src/api.js` and
    `server/main.py`; the repo's `/api/demand` and `/api/backlog` take none) refetched on
    every filter change. Fetch it once on mount and filter client-side.
  - No stale-response guard: two quick filter changes can finish out of order and show old
    data. Fix with a request counter (ignore responses that are not the latest) or an
    `AbortController`.
  - `loading.value = true` that swaps the whole page for a spinner, which unmounts every
    card and modal on each filter change. Keep content mounted and show a light overlay.
  - `error` not reset at the start of a load (the repo's Data Loading Pattern does reset
    it), so one failure leaves the banner up forever.
  - A whole collection fetched only to build a lookup set (all inventory for a SKU filter).
  - One "reset filters" click firing several loads; batch or debounce.

## Reuse

### R1. Duplicated modal shell -> base modal component
- **Signal**: `crossFile.similarComponents` among `*Modal.vue`, `duplicateMarkup`
  containing `modal-overlay`/`modal-container`/`modal-header`, `duplicateCss` for the
  same selectors, and `duplicateSvgs` for the close icon.
- **Fix**: A `BaseModal.vue` owning `<Teleport>`, `<Transition>`, overlay click,
  Escape key, header with title + close button, and slots `#default` / `#footer`.
  Props: `isOpen`, `title`, optional `size`. Emits: `close`. Each modal keeps only its
  own body. Propose the API explicitly and list which modals would adopt it.
- **Includes**: the shared `.modal-*` CSS moves into the base component (or App.vue
  design tokens) and disappears from each modal.

### R2. Repeated inline SVG icons -> icon component
- **Signal**: `duplicateSvgs` with several occurrences.
- **Fix**: `IconClose.vue` (or one `BaseIcon` with a `name` prop and a path map).
  Icons must stay inline SVG with `currentColor`; this repo uses no emojis in the UI.

### R3. Repeated card / table / badge markup -> presentational component
- **Signal**: `duplicateMarkup` blocks inside views, or several `v-for` blocks with the
  same class skeleton (`summary-card`, `kpi-card`, status pills).
- **Fix**: Extract a small component with props for the varying text/values and a slot
  for the variable region. Name the props in your suggestion. Prefer components with
  no data fetching so they stay trivially reusable.

### R4. Duplicated stateful logic -> composable
- **Signal**: `duplicateScript` (same fetch/filter/format code in several files),
  repeated `loading`/`error` ref triplets, identical `watch` on filters.
- **Fix**: Extract to `client/src/composables/useX.js`. Check `reuseTargets` in the
  script output first: the repo already has `useFilters` (shared singleton filter
  state), `useI18n`, `useAuth`, and `utils/currency.js`. If a view re-implements
  something they offer, say "use the existing one" rather than inventing a new file.
  Common new candidates: `useAsyncData(fetchFn)` (loading/error/data),
  `useModal()` (open/close state), shared status->class mapping (see
  `getStockStatusClass` / `getStockBadgeClass` in two modals).

### R5. Duplicated CSS -> shared styles
- **Signal**: `duplicateCss` (identical rule bodies across files).
- **Fix**: Move to the extracted base component, or to `App.vue` global styles if it is
  a design-system primitive (the repo keeps shared styles there). Respect the design
  system: slate/gray palette, status colors green/blue/yellow/red.

### R6. Giant view -> section components
- **Signal**: `large-file` / `large-template` (Dashboard.vue, Spending.vue).
- **Threshold**: `client/CLAUDE.md` says to extract when the template is over 100 lines or
  the logic over 150; quote the actual numbers.
- **Fix**: Split along the `<h3 class="section-title">` sections or visual cards into
  child components that receive computed data as props. Splitting also gives Vue
  smaller update units (a child only re-renders when its props change), which is a
  performance win as well as a readability one. Large inline SVG charts
  (`large-inline-svg`) are the first things to extract (`DonutChart`, `BarChart`).

### R7. Existing helper bypassed or re-implemented
- **Signal**: not detected by the script. Found by grepping the scope for `toLocaleString`,
  `Intl.`, `formatDate`, `translate`, and status/stock class mappings, then comparing with
  `client/src/utils/` and `client/src/composables/` (`reuseTargets` in the script output).
- **Why it matters**: copies drift. Past examples in this repo: `formatDate` defined in
  seven files with three behaviours (some ignore the Japanese locale, some lack empty-value
  guards), stock-status thresholds that differ between files, and currency formatted inline
  so the USD to JPY conversion in `utils/currency.js` is skipped.
- **Fix**: say which existing helper to use; if none fits, propose extending it (for example
  a locale-aware `formatDate` next to `currency.js`) and list the call sites. Before merging
  copies that differ, flag the differences so the user decides which behaviour wins.

## Correctness risks (report these even though the ask is performance/reuse)

### C1. Index as v-for key
- **Signal**: `v-for-index-key`, `v-for-no-key`. CLAUDE.md requires unique keys
  (`sku`, `month`, ...). Index keys cause wrong DOM reuse when the list is filtered or
  reordered, which this app does constantly through its filter bar.
- **Fix**: Name the stable field. If rows have none (for example computed quarter rows),
  say which field is unique in practice (`q.quarter`) or recommend adding an id.

### C2. Unused imports / dead code
- **Signal**: `unused-import`. Trivial to fix, slightly reduces bundle size.

## Ranking guide

Rank by (impact x breadth) / effort, and say so in the report:

| Impact | Typical examples |
|---|---|
| High | Duplicate block copied 5+ times; aggregation helper called in a loop; 1000+ line view |
| Medium | Duplicate across 2-3 files; shallowRef on a big list; lazy modal that is 500+ lines |
| Low | Pure formatter in template; unused import; single small duplicate |

| Effort | Meaning |
|---|---|
| S | One file, under ~20 lines changed |
| M | New small component/composable and 2-4 call sites |
| L | Touches many files or changes component APIs |

Lead with high impact and S/M effort. Mention L items as follow-ups.
