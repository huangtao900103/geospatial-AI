import type { FeatureCollection } from '../types/api'

export const importLimits = { bytes: 2 * 1024 * 1024, rows: 2000, features: 500, columns: 40, coordinates: 5000 }
export interface ImportIssue { row: number; level: 'error' | 'warning'; message: string }
export interface CsvRow { row: number; values: string[] }
export interface CsvDocument { headers: string[]; rows: CsvRow[] }
export interface CsvMapping { name: string; longitude: string; latitude: string; numeric: string; unit: string }
export interface CsvConversion { geojson: FeatureCollection; issues: ImportIssue[]; excluded: number; numericField: string | null; unitField: string | null; blocked: boolean }
const forbidden = new Set(['__proto__', 'prototype', 'constructor'])
const decimal = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/
export function parseCsv(text: string): CsvDocument {
 const input = text.replace(/^\uFEFF/, '')
 if (!input.trim()) throw Error('文件为空，请选择包含表头和数据的 CSV')
 const records: string[][] = []; let record: string[] = [], value = '', quoted = false, ended = false
 for (let i = 0; i < input.length; i++) {
  const c = input[i]
  if (quoted) {
   if (c === '"') { if (input[i + 1] === '"') { value += '"'; i++ } else { quoted = false; ended = true } }
   else value += c
  } else if (c === '"') {
   if (value || ended) throw Error(`第 ${records.length + 1} 条记录的引号位置不正确`)
   quoted = true
  } else if (c === ',') { record.push(value); value = ''; ended = false }
  else if (c === '\r' || c === '\n') {
   if (c === '\r' && input[i + 1] === '\n') i++
   record.push(value); records.push(record); record = []; value = ''; ended = false
  } else {
   if (ended) throw Error(`第 ${records.length + 1} 条记录的闭合引号后有额外字符`)
   value += c
  }
  if (records.length > importLimits.rows + 1) throw Error(`表格最多 ${importLimits.rows} 条记录，请拆分文件`)
 }
 if (quoted) throw Error('CSV 引号未闭合，请检查文件格式')
 if (record.length || value || ended) { record.push(value); records.push(record) }
 while (records.length && records[records.length - 1].every(v => v === '')) records.pop()
 const headers = records.shift()?.map(v => v.trim()) || []
 if (!headers.length || headers.length > importLimits.columns) throw Error(`表头须为 1 至 ${importLimits.columns} 列`)
 if (headers.some(h => !h || h.length > 80 || forbidden.has(h))) throw Error('列名须非空、不超过 80 字符，且不能使用保留字段名')
 if (new Set(headers).size !== headers.length) throw Error('表头存在重复列名，请先为每列设置不同名称')
 if (!records.length) throw Error('CSV 只有表头，没有数据记录')
 if (records.length > importLimits.rows) throw Error(`表格最多 ${importLimits.rows} 条记录，请拆分文件`)
 if (records.some(r => r.length > importLimits.columns || r.some(v => v.length > 1000))) throw Error('每行最多 40 列，单元格文本不能超过 1000 字符')
 return { headers, rows: records.map((values, index) => ({ row: index + 2, values })) }
}
export function suggestedMapping(headers: string[]): CsvMapping {
 const find = (names: string[]) => headers.find(h => names.includes(h.toLowerCase())) || ''
 return { name: find(['name', '名称', '对象名称', '设施名称', '地块名称']), longitude: find(['longitude', 'lon', 'lng', '经度']), latitude: find(['latitude', 'lat', '纬度']), numeric: '', unit: '' }
}
function unusedField(base: string, fields: Set<string>) { let key = base.slice(0, 70), index = 2; while (fields.has(key)) key = base.slice(0, 68) + '_' + index++; fields.add(key); return key }
export function convertCsv(doc: CsvDocument, mapping: CsvMapping): CsvConversion {
 const issues: ImportIssue[] = [], features: Array<Record<string, unknown>> = [], fields = new Set(doc.headers)
 const error = (message: string) => issues.push({ row: 0, level: 'error', message })
 if (!mapping.longitude || !mapping.latitude) error('请选择经度和纬度字段；没有坐标时可保存完整表格台账')
 for (const key of ['name', 'longitude', 'latitude', 'numeric'] as const) if (mapping[key] && !fields.has(mapping[key])) error('所选字段已不存在，请重新核对映射')
 if (mapping.longitude && mapping.longitude === mapping.latitude) error('经度和纬度必须使用不同字段')
 if (mapping.numeric && !mapping.unit.trim()) error('数值字段须明确填写单位；原始字段不会被覆盖')
 if (mapping.unit.length > 30) error('数值单位不能超过 30 字符')
 const numericField = mapping.numeric ? unusedField(mapping.numeric + '_数值', fields) : null
 const unitField = mapping.numeric ? unusedField(mapping.numeric + '_单位', fields) : null
 const addName = !!mapping.name && !fields.has('name')
 if (addName) fields.add('name')
 if (fields.size > importLimits.columns) error('派生字段使属性超过 40 列，请减少原始列或取消可选映射')
 const blocked = issues.some(i => i.row === 0 && i.level === 'error')
 if (blocked) return { geojson: { type: 'FeatureCollection', features }, issues, excluded: doc.rows.length, numericField, unitField, blocked }
 const lonIndex = doc.headers.indexOf(mapping.longitude), latIndex = doc.headers.indexOf(mapping.latitude)
 for (const row of doc.rows) {
  if (row.values.length !== doc.headers.length) { issues.push({ row: row.row, level: 'error', message: `列数为 ${row.values.length}，与表头 ${doc.headers.length} 列不一致` }); continue }
  const lon = row.values[lonIndex].trim(), lat = row.values[latIndex].trim()
  if (!lon || !lat) { issues.push({ row: row.row, level: 'error', message: '缺少经度或纬度；该记录不能上图' }); continue }
  if (!decimal.test(lon) || !decimal.test(lat) || !Number.isFinite(Number(lon)) || !Number.isFinite(Number(lat))) { issues.push({ row: row.row, level: 'error', message: '坐标须为有限数值，不能包含单位或公式' }); continue }
  if (Number(lon) < -180 || Number(lon) > 180 || Number(lat) < -85 || Number(lat) > 85) { issues.push({ row: row.row, level: 'error', message: '坐标超出平台范围：经度 -180 至 180，纬度 -85 至 85' }); continue }
  const properties: Record<string, unknown> = Object.fromEntries(doc.headers.map((h, i) => [h, row.values[i]]))
  if (addName) properties.name = properties[mapping.name]
  if (numericField && unitField) {
   const raw = row.values[doc.headers.indexOf(mapping.numeric)].trim()
   properties[numericField] = raw && decimal.test(raw) && Number.isFinite(Number(raw)) ? Number(raw) : null
   properties[unitField] = mapping.unit.trim()
   if (properties[numericField] === null) issues.push({ row: row.row, level: 'warning', message: raw ? '数值字段格式无效，派生数值保留为空；原值保留' : '数值字段未提供，派生数值保留为空' })
  }
  features.push({ type: 'Feature', id: 'csv-row-' + row.row, geometry: { type: 'Point', coordinates: [Number(lon), Number(lat)] }, properties })
 }
 if (features.length > importLimits.features) issues.push({ row: 0, level: 'error', message: '地图图层最多 500 个有效点，请拆分文件；完整表格仍可保存为本机台账' })
 return { geojson: { type: 'FeatureCollection', features }, issues, excluded: doc.rows.length - features.length, numericField, unitField, blocked: issues.some(i => i.row === 0 && i.level === 'error') }
}
export function csvCell(value: unknown): string {
 let text = String(value ?? '')
 if (/^[\s]*[=+@-]/.test(text)) text = "'" + text
 return '"' + text.replace(/"/g, '""') + '"'
}
export function exportTableCsv(doc: CsvDocument): string { return '\uFEFF' + [doc.headers, ...doc.rows.map(r => r.values)].map(r => r.map(csvCell).join(',')).join('\r\n') }
export function exportIssuesCsv(issues: ImportIssue[]): string { return '\uFEFF' + [['记录序号（含表头）', '级别', '问题'], ...issues.map(i => [i.row || '配置', i.level === 'error' ? '错误' : '提示', i.message])].map(r => r.map(csvCell).join(',')).join('\r\n') }
