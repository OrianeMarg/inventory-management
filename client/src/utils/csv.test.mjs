// Run with: node --test src/utils/csv.test.mjs (from client/)
import test from 'node:test'
import assert from 'node:assert/strict'
import { escapeCsvCell, buildCsv } from './csv.js'

test('escapes commas, quotes and newlines', () => {
  assert.equal(escapeCsvCell('a,b'), '"a,b"')
  assert.equal(escapeCsvCell('say "hi"'), '"say ""hi"""')
  assert.equal(escapeCsvCell('a\nb'), '"a\nb"')
  assert.equal(escapeCsvCell(null), '')
  assert.equal(escapeCsvCell(5), '5')
})

test('neutralizes formula injection', () => {
  for (const c of ['=1+1', '+1', '-1', '@x']) {
    assert.equal(escapeCsvCell(c), "'" + c)
  }
})

test('buildCsv prefixes BOM and joins rows with CRLF', () => {
  const out = buildCsv([{ a: 'x,y' }], [{ header: 'A', value: r => r.a }])
  assert.equal(out, '﻿A\r\n"x,y"')
})
