#!/usr/bin/env node
// Static, dependency-free analyzer for Vue 3 single-file components.
//
// Usage: node analyze_vue.mjs [file-or-dir ...] [--max N]
//   Defaults to client/src (relative to the current directory).
//
// It is deliberately heuristic (regex + a small quote-aware tag scanner, no
// real Vue compiler). Every finding is a *lead* for Claude to verify by
// reading the code, not a verdict. Output is a single JSON document on stdout.
// Line numbers are 1-based and refer to the original .vue file.

import fs from 'node:fs'
import path from 'node:path'

const args = process.argv.slice(2)
let MAX = 15 // cap per cross-file list so output stays readable
const targets = []
for (let i = 0; i < args.length; i++) {
  if (args[i] === '--max') MAX = parseInt(args[++i], 10) || MAX
  else targets.push(args[i])
}
if (targets.length === 0) targets.push('client/src')

// ---------------------------------------------------------------- file walk
function collectVue(p, out) {
  if (!fs.existsSync(p)) {
    console.error(`Path not found: ${p}`)
    process.exit(1)
  }
  const st = fs.statSync(p)
  if (st.isDirectory()) {
    for (const name of fs.readdirSync(p)) {
      if (name === 'node_modules' || name.startsWith('.')) continue
      collectVue(path.join(p, name), out)
    }
  } else if (p.endsWith('.vue')) out.push(p)
}
const files = []
targets.forEach(t => collectVue(t, files))
files.sort()

// ------------------------------------------------------------ SFC splitting
// Top-level blocks start at column 0. <template v-if> inside the template is
// indented, so matching on column 0 avoids confusing nested <template> tags.
function splitSfc(src) {
  const lines = src.split('\n')
  const blocks = {}
  let cur = null
  lines.forEach((ln, i) => {
    const open = ln.match(/^<(template|script|style)\b[^>]*>/)
    if (open && !cur) {
      cur = { tag: open[1], start: i } // start = index of the opening tag line
      if (new RegExp(`</${open[1]}>\\s*$`).test(ln)) { // one-line block
        blocks[cur.tag] = { ...cur, end: i }
        cur = null
      }
      return
    }
    if (cur && new RegExp(`^</${cur.tag}>`).test(ln)) {
      blocks[cur.tag] = { ...cur, end: i }
      cur = null
    }
  })
  const body = b => (b ? lines.slice(b.start + 1, b.end).join('\n') : '')
  return {
    lines,
    template: body(blocks.template),
    script: body(blocks.script),
    style: body(blocks.style),
    // line number (1-based) of the first line of each block's body
    tplLine: blocks.template ? blocks.template.start + 2 : 0,
    scriptLine: blocks.script ? blocks.script.start + 2 : 0,
    styleLine: blocks.style ? blocks.style.start + 2 : 0,
    sizes: {
      template: blocks.template ? blocks.template.end - blocks.template.start - 1 : 0,
      script: blocks.script ? blocks.script.end - blocks.script.start - 1 : 0,
      style: blocks.style ? blocks.style.end - blocks.style.start - 1 : 0,
      total: lines.length,
    },
  }
}

// ------------------------------------------------------- template tag scan
const VOID = new Set(['input', 'img', 'br', 'hr', 'meta', 'link', 'col', 'source'])

// Walks the template once and emits open/close/text events. Quote-aware so
// that `=>` or `>` inside attribute expressions does not end a tag early.
function scanTemplate(text, baseLine) {
  const events = []
  const lineAt = idx => baseLine + (text.slice(0, idx).match(/\n/g) || []).length
  // Pre-compute newline offsets for a fast idx->line lookup.
  const nl = []
  for (let i = 0; i < text.length; i++) if (text[i] === '\n') nl.push(i)
  const fastLine = idx => {
    let lo = 0, hi = nl.length
    while (lo < hi) { const m = (lo + hi) >> 1; if (nl[m] < idx) lo = m + 1; else hi = m }
    return baseLine + lo
  }
  let i = 0
  while (i < text.length) {
    if (text.startsWith('<!--', i)) {
      const e = text.indexOf('-->', i)
      i = e === -1 ? text.length : e + 3
      continue
    }
    if (text[i] === '<' && /[a-zA-Z]/.test(text[i + 1] || '')) {
      const start = i
      let j = i + 1
      while (j < text.length && /[\w-]/.test(text[j])) j++
      const name = text.slice(i + 1, j)
      let quote = null
      while (j < text.length) {
        const c = text[j]
        if (quote) { if (c === quote) quote = null }
        else if (c === '"' || c === "'") quote = c
        else if (c === '>') break
        j++
      }
      const raw = text.slice(i + 1 + name.length, j)
      events.push({
        type: 'open', name, attrs: raw.replace(/\/\s*$/, ''),
        selfClosing: /\/\s*$/.test(raw) || VOID.has(name),
        line: fastLine(start), start, end: j + 1,
      })
      i = j + 1
      continue
    }
    if (text.startsWith('</', i)) {
      const e = text.indexOf('>', i)
      const name = text.slice(i + 2, e).trim()
      events.push({ type: 'close', name, line: fastLine(i), start: i, end: e + 1 })
      i = e + 1
      continue
    }
    // text run up to the next tag
    let e = text.indexOf('<', i + 1)
    if (e === -1) e = text.length
    events.push({ type: 'text', text: text.slice(i, e), line: fastLine(i) })
    i = e
  }
  return events
}

const ATTR_EXPR = /(?:^|\s)((?:v-(?!on)[\w:.-]+|:[\w.:-]+))\s*=\s*"([^"]*)"/g
const norm = s => s.replace(/\s+/g, ' ').trim()
const kebab = s => s.replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase()

// ------------------------------------------------------------ per-file pass
const perFile = []
const svgIndex = new Map() // normalized svg -> [{file,line,lines}]
const classSets = new Map() // file -> Set of static classes in template
const cssRules = [] // {file,line,selector,bodyKey,decls}
const dupSource = [] // for window-based duplicate detection

for (const file of files) {
  const src = fs.readFileSync(file, 'utf8')
  const sfc = splitSfc(src)
  const rel = path.relative(process.cwd(), file) || file
  const findings = []
  const add = (kind, line, detail, extra = {}) => findings.push({ kind, line, detail, ...extra })

  // ---- script facts
  const script = sfc.script
  const scriptLineOf = idx => sfc.scriptLine + (script.slice(0, idx).match(/\n/g) || []).length
  const count = re => (script.match(re) || []).length
  const stats = {
    refs: count(/(?<![.\w])ref\(/g),
    shallowRefs: count(/shallowRef\(/g),
    computeds: count(/(?<![.\w])computed\(/g),
    watchers: count(/(?<![.\w])watch(Effect)?\(/g),
    lifecycleHooks: count(/\bon(Mounted|Unmounted|BeforeUnmount|Updated)\(/g),
    isScriptSetup: /^<script[^>]*\bsetup\b/m.test(src),
  }

  // function-like names, used to spot "method called from template"
  const methodNames = new Set()
  for (const m of script.matchAll(/function\s+(\w+)\s*\(/g)) methodNames.add(m[1])
  for (const m of script.matchAll(/(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>/g)) methodNames.add(m[1])

  // array refs that are replaced wholesale could be shallowRef (verify by reading)
  for (const m of script.matchAll(/const\s+(\w+)\s*=\s*ref\(\s*\[\s*\]\s*\)/g)) {
    add('array-ref', scriptLineOf(m.index), `\`${m[1]}\` is ref([]); if it is only replaced (never mutated deeply) shallowRef avoids deep reactive proxying`, { name: m[1] })
  }

  // watchers: flag deep / immediate options in the first ~12 lines of the call
  for (const m of script.matchAll(/(?<![.\w])watch\(/g)) {
    const win = script.slice(m.index, m.index + 600).split('\n').slice(0, 12).join('\n')
    const opts = []
    if (/deep\s*:\s*true/.test(win)) opts.push('deep')
    if (/immediate\s*:\s*true/.test(win)) opts.push('immediate')
    const multi = /watch\(\s*\[/.test(win)
    if (opts.length || multi) add('watcher', scriptLineOf(m.index), `watch(${multi ? 'multi-source ' : ''}${opts.join('+')}) - check it could be a computed or a single narrower source`, { options: opts, multiSource: multi })
  }

  // unused imports (named + default)
  const scriptNoImports = script.replace(/^\s*import[\s\S]*?from\s*['"][^'"]+['"]\s*;?\s*$/gm, '')
  for (const m of script.matchAll(/^\s*import\s+([\s\S]*?)\s+from\s*['"]([^'"]+)['"]/gm)) {
    const names = []
    const named = m[1].match(/\{([^}]*)\}/)
    if (named) named[1].split(',').forEach(n => { const nm = n.trim().split(/\s+as\s+/).pop(); if (nm) names.push(nm) })
    const def = m[1].replace(/\{[^}]*\}/, '').replace(/,/g, '').trim()
    if (def && !def.startsWith('*')) names.push(def.split(/\s+/)[0])
    for (const n of names) {
      const used = new RegExp(`\\b${n}\\b`).test(scriptNoImports) ||
        new RegExp(`\\b${n}\\b|<${kebab(n)}[\\s>/]`).test(sfc.template)
      if (!used) add('unused-import', scriptLineOf(m.index), `\`${n}\` imported from '${m[2]}' but never referenced`, { name: n })
    }
    // statically imported modals/views inflate the initial bundle
    if (/Modal|\/views\//.test(m[2])) {
      const nm = (m[1].match(/^\s*(\w+)/) || [])[1]
      add('static-import', scriptLineOf(m.index), `\`${nm}\` is imported statically from '${m[2]}'; modals opened on demand are candidates for defineAsyncComponent / lazy route`, { name: nm })
    }
  }

  // ---- template facts
  const events = sfc.template ? scanTemplate(sfc.template, sfc.tplLine) : []
  const classes = new Set()
  const stack = []
  let svgCount = 0
  let vForCount = 0
  const loopDepth = () => stack.filter(s => s.vfor).length
  const checkExpr = (expr, line, inLoop, where) => {
    // method calls re-run on every render; computed values are cached
    for (const m of expr.matchAll(/(?<![.\w$'"])(\w+)\s*\(/g)) {
      if (methodNames.has(m[1])) {
        add('method-in-template', line, `\`${m[1]}()\` called in ${where}${inLoop ? ' inside a v-for' : ''}; runs every render - consider a computed${inLoop ? ' or precomputing per item' : ''}`, { name: m[1], inLoop })
      }
    }
    if (/\.(filter|map|reduce|sort|flatMap)\s*\(/.test(expr)) {
      add('heavy-template-expression', line, `array transform in ${where}: \`${norm(expr).slice(0, 80)}\` - move into a computed`, { inLoop })
    }
  }
  for (const ev of events) {
    if (ev.type === 'text') {
      for (const m of ev.text.matchAll(/\{\{([\s\S]*?)\}\}/g)) {
        const ln = ev.line + (ev.text.slice(0, m.index).match(/\n/g) || []).length
        checkExpr(m[1], ln, loopDepth() > 0, 'interpolation')
      }
    } else if (ev.type === 'open') {
      const a = ev.attrs
      const vf = a.match(/(?:^|\s)v-for\s*=\s*"([^"]*)"/)
      if (vf) {
        vForCount++
        const keyM = a.match(/(?:^|\s)(?::key|v-bind:key)\s*=\s*"([^"]*)"/)
        const decl = vf[1].match(/^\s*\(?\s*(\w+)\s*(?:,\s*(\w+))?\s*(?:,\s*(\w+))?\s*\)?\s+(?:in|of)\s+/)
        const idxName = decl && decl[2]
        const onTemplateTag = ev.name === 'template'
        if (!keyM && !onTemplateTag) add('v-for-no-key', ev.line, `v-for="${vf[1]}" on <${ev.name}> has no :key`)
        else if (keyM && idxName && keyM[1].trim() === idxName) add('v-for-index-key', ev.line, `:key="${idxName}" uses the loop index on <${ev.name}>; use a stable id (sku, month, id)`, { expr: vf[1] })
        if (/(?:^|\s)v-if\s*=/.test(a)) add('v-if-with-v-for', ev.line, `v-if and v-for on the same <${ev.name}>; v-if is evaluated per item - filter in a computed or wrap in <template v-for>`)
        // v-for iterable expression may itself call a method
        const iter = vf[1].replace(/^[^]*?\s(?:in|of)\s/, '')
        checkExpr(iter, ev.line, loopDepth() > 0, 'v-for source')
      }
      for (const m of a.matchAll(ATTR_EXPR)) {
        if (m[1] === 'v-for') continue
        if (m[1] === ':key') continue
        checkExpr(m[2], ev.line, loopDepth() > 0 || !!vf, `binding ${m[1]}`)
      }
      const cls = a.match(/(?:^|\s)class\s*=\s*"([^"]*)"/)
      if (cls) cls[1].split(/\s+/).filter(Boolean).forEach(c => classes.add(c))
      if (ev.name === 'svg') svgCount++
      if (!ev.selfClosing) stack.push({ name: ev.name, vfor: !!vf, line: ev.line, start: ev.start })
    } else if (ev.type === 'close') {
      for (let k = stack.length - 1; k >= 0; k--) {
        if (stack[k].name === ev.name) {
          const top = stack[k]
          stack.length = k
          if (ev.name === 'svg') {
            const svgText = norm(sfc.template.slice(top.start, ev.end))
            const lines = ev.line - top.line + 1
            const list = svgIndex.get(svgText) || []
            list.push({ file: rel, line: top.line, lines })
            svgIndex.set(svgText, list)
            if (lines > 30) add('large-inline-svg', top.line, `inline <svg> spans ${lines} lines; consider extracting to a chart/icon component`, { lines })
          }
          break
        }
      }
    }
  }
  classSets.set(rel, classes)

  // ---- style rules (for cross-file CSS duplication)
  const style = sfc.style.replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '))
  for (const m of style.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    const selector = norm(m[1])
    if (selector.startsWith('@')) continue
    const decls = m[2].split(';').map(norm).filter(Boolean).sort()
    if (decls.length < 3) continue // tiny rules are noise
    const line = sfc.styleLine + (style.slice(0, m.index).match(/\n/g) || []).length +
      (m[1].match(/^\s*/)[0].match(/\n/g) || []).length
    cssRules.push({ file: rel, line, selector, bodyKey: decls.join(';'), decls: decls.length })
  }

  // ---- normalized lines for window-based duplicate detection
  const prep = (text, base, drop) => text.split('\n')
    .map((l, i) => ({ t: norm(l), line: base + i }))
    .filter(o => o.t.length > 3 && !drop(o.t))
  dupSource.push({
    file: rel,
    template: prep(sfc.template, sfc.tplLine, t => /^<!--/.test(t) || /^<\/?\w+>$/.test(t)),
    script: prep(sfc.script, sfc.scriptLine, t => /^(\/\/|import )/.test(t) || /^[})\]{;,]+$/.test(t)),
  })

  // ---- size / structure signals
  if (sfc.sizes.total > 500) add('large-file', 1, `${sfc.sizes.total} lines (template ${sfc.sizes.template}, script ${sfc.sizes.script}, style ${sfc.sizes.style}); look for sections to split into child components`)
  if (sfc.sizes.template > 300) add('large-template', sfc.tplLine, `template is ${sfc.sizes.template} lines with ${vForCount} v-for loops`)

  // Collapse repeated template calls of the same method into one finding so a
  // helper used 12 times is one lead with 12 line numbers, not 12 lines of noise.
  // Pure formatters (money, formatDate) are cheap; get*/calc* helpers usually
  // filter or aggregate and are the ones worth moving into computeds.
  const merged = []
  const calls = new Map()
  for (const f of findings) {
    if (f.kind !== 'method-in-template') { merged.push(f); continue }
    const g = calls.get(f.name)
    if (g) { g.callSites.push(f.line); g.inLoop = g.inLoop || f.inLoop; continue }
    const likelyFormatter = /^(format|fmt|money|to[A-Z]|t$|\$t$)/.test(f.name)
    const entry = { kind: 'method-in-template', line: f.line, name: f.name, inLoop: f.inLoop, likelyFormatter, callSites: [f.line] }
    calls.set(f.name, entry)
    merged.push(entry)
  }
  for (const e of calls.values()) {
    e.detail = `\`${e.name}()\` is called from the template ${e.callSites.length}x${e.inLoop ? ' (at least once inside a v-for)' : ''}; it re-runs on every render. ${e.likelyFormatter ? 'Looks like a pure formatter, so usually low priority.' : 'If it filters/aggregates data, make it a computed (or a computed map keyed by argument).'}`
  }

  perFile.push({
    file: rel,
    sizes: sfc.sizes,
    stats: { ...stats, vFor: vForCount, inlineSvgs: svgCount },
    findings: merged.sort((a, b) => a.line - b.line),
  })
}

// ------------------------------------------------ cross-file: duplicate SVGs
const duplicateSvgs = [...svgIndex.entries()]
  .filter(([, locs]) => locs.length >= 2)
  .map(([svg, locs]) => ({ occurrences: locs.length, files: [...new Set(locs.map(l => l.file))].length, lines: locs[0].lines, preview: svg.slice(0, 140), locations: locs.slice(0, 12) }))
  .sort((a, b) => b.occurrences * b.lines - a.occurrences * a.lines)
  .slice(0, MAX)

// --------------------------------------------- cross-file: similar skeletons
const names = [...classSets.keys()]
const similarComponents = []
for (let a = 0; a < names.length; a++) {
  for (let b = a + 1; b < names.length; b++) {
    const A = classSets.get(names[a]), B = classSets.get(names[b])
    if (A.size < 8 || B.size < 8) continue
    const shared = [...A].filter(c => B.has(c))
    const jac = shared.length / (A.size + B.size - shared.length)
    if (jac >= 0.3 && shared.length >= 8) similarComponents.push({ a: names[a], b: names[b], similarity: +jac.toFixed(2), sharedClassCount: shared.length, sharedClasses: shared.slice(0, 14) })
  }
}
similarComponents.sort((x, y) => y.similarity - x.similarity)

// ----------------------------------------------- cross-file: duplicate CSS
const byBody = new Map()
for (const r of cssRules) {
  const g = byBody.get(r.bodyKey) || []
  g.push(r)
  byBody.set(r.bodyKey, g)
}
const duplicateCss = [...byBody.values()]
  .filter(g => new Set(g.map(r => r.file)).size >= 2)
  .map(g => ({ declarations: g[0].decls, occurrences: g.length, files: [...new Set(g.map(r => r.file))].length, locations: g.slice(0, 10).map(r => ({ file: r.file, line: r.line, selector: r.selector })) }))
  .sort((x, y) => y.declarations * y.occurrences - x.declarations * x.occurrences)
  .slice(0, MAX)

// ------------------------------------- cross-file: duplicate code/markup runs
// Slide a window over normalized lines, hash it, and merge consecutive
// matching windows into runs so one copy-pasted block is one finding.
function findDuplicateRuns(kind, W, minLen) {
  const map = new Map()
  const order = []
  for (const src of dupSource) {
    const ls = src[kind]
    for (let i = 0; i + W <= ls.length; i++) {
      const key = ls.slice(i, i + W).map(o => o.t).join('\n')
      if (key.length < minLen) continue
      let rec = map.get(key)
      if (!rec) { rec = { locs: [] }; map.set(key, rec); order.push(rec) }
      const prev = rec.locs.filter(l => l.file === src.file).pop()
      if (prev && i - prev.idx < W) continue // overlapping self-match
      rec.locs.push({ file: src.file, idx: i })
      if (rec.locs.length === 1) rec.first = { file: src.file, idx: i }
    }
  }
  const multi = order.filter(r => r.locs.length >= 2)
  const fileOrder = new Map(dupSource.map((s, i) => [s.file, i]))
  multi.sort((x, y) => fileOrder.get(x.first.file) - fileOrder.get(y.first.file) || x.first.idx - y.first.idx)
  const runs = []
  let cur = null
  const shifted = (p, n) => p.locs.length === n.locs.length &&
    p.locs.every((l, k) => n.locs[k].file === l.file && n.locs[k].idx === l.idx + 1)
  let prev = null
  for (const rec of multi) {
    if (cur && prev && rec.first.file === prev.first.file && rec.first.idx === prev.first.idx + 1 && shifted(prev, rec)) cur.windows++
    else { cur = { rec, windows: 1 }; runs.push(cur) }
    prev = rec
  }
  const lineMap = Object.fromEntries(dupSource.map(s => [s.file, s[kind]]))
  return runs
    .map(r => {
      const len = r.windows + W - 1
      return {
        lines: len,
        occurrences: r.rec.locs.length,
        locations: r.rec.locs.map(l => ({ file: l.file, startLine: lineMap[l.file][l.idx].line, endLine: lineMap[l.file][l.idx + len - 1].line })),
        preview: lineMap[r.rec.first.file].slice(r.rec.first.idx, r.rec.first.idx + 3).map(o => o.t.slice(0, 90)),
      }
    })
    .filter(r => r.lines >= W + 2)
    .sort((x, y) => y.lines * (y.occurrences - 1) - x.lines * (x.occurrences - 1))
    .slice(0, MAX)
}
const duplicateMarkup = findDuplicateRuns('template', 6, 90)
const duplicateScript = findDuplicateRuns('script', 5, 90)

// ------------------------------------------- existing reuse targets to cite
const reuseTargets = {}
let probe = path.resolve(targets[0])
for (let up = 0; up < 5; up++) {
  for (const dir of ['composables', 'utils']) {
    const d = path.join(probe, dir)
    if (!reuseTargets[dir] && fs.existsSync(d)) reuseTargets[dir] = fs.readdirSync(d).map(f => path.relative(process.cwd(), path.join(d, f)))
  }
  probe = path.dirname(probe)
}

// ------------------------------------------------------------------ output
const totals = {}
perFile.forEach(f => f.findings.forEach(x => { totals[x.kind] = (totals[x.kind] || 0) + 1 }))
const largest = [...perFile].sort((a, b) => b.sizes.total - a.sizes.total).slice(0, 8).map(f => ({ file: f.file, lines: f.sizes.total }))

console.log(JSON.stringify({
  note: 'Heuristic leads only. Read the flagged code before reporting a finding; discard false positives.',
  summary: { filesAnalyzed: perFile.length, findingCountsByKind: totals, largestFiles: largest },
  reuseTargets,
  crossFile: { duplicateSvgs, similarComponents: similarComponents.slice(0, MAX), duplicateCss, duplicateMarkup, duplicateScript },
  files: perFile.filter(f => f.findings.length || f.sizes.total > 300),
}, null, 2))
