// CSV utilities (client-side export)

// Neutralize CSV formula injection: spreadsheet apps (Excel, Sheets) execute
// cells that start with = + - @ (and tab/CR) as formulas. Prefixing a single
// quote forces them to be treated as plain text.
const FORMULA_PREFIX = /^[=+\-@\t\r]/

// Escape one cell per RFC 4180: wrap in quotes if it contains a comma,
// quote or newline, and double any embedded quotes.
export function escapeCsvCell(value) {
  if (value === null || value === undefined) return ''
  let str = String(value)
  if (FORMULA_PREFIX.test(str)) str = "'" + str
  if (/[",\r\n]/.test(str)) str = '"' + str.replace(/"/g, '""') + '"'
  return str
}

// Build CSV text. columns: [{ header, value: row => any }]
// A UTF-8 BOM is prefixed so Excel detects the encoding (needed for Japanese text).
export function buildCsv(rows, columns) {
  const lines = [columns.map(c => escapeCsvCell(c.header)).join(',')]
  for (const row of rows) {
    lines.push(columns.map(c => escapeCsvCell(c.value(row))).join(','))
  }
  return '﻿' + lines.join('\r\n')
}

// Trigger a browser download using a Blob and a temporary anchor element.
export function downloadCsv(filename, csvText) {
  const blob = new Blob([csvText], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
