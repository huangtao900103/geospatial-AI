import { describe, expect, it } from 'vitest'
import { convertCsv, csvCell, exportTableCsv, parseCsv, suggestedMapping, type CsvMapping } from '../services/tabularImport'
import { persistLocalTables, readLocalTables } from '../services/localTables'
const mapping: CsvMapping = { name: '名称', longitude: '经度', latitude: '纬度', numeric: '', unit: '' }
describe('CSV import with independent map and ledger paths', () => {
 it('reads BOM, quoted commas, escaped quotes and multiline cells as raw properties', () => {
  const doc = parseCsv('\uFEFF名称,说明,经度,纬度\r\n"A, B","他说""好""\n下一行",114.1,30.5\r\n')
  expect(doc.rows).toEqual([{ row: 2, values: ['A, B', '他说"好"\n下一行', '114.1', '30.5'] }])
  const converted = convertCsv(doc, mapping)
  expect(converted.geojson.features[0].properties).toEqual({ 名称: 'A, B', 说明: '他说"好"\n下一行', 经度: '114.1', 纬度: '30.5', name: 'A, B' })
  expect(converted.geojson.features[0].geometry).toEqual({ type: 'Point', coordinates: [114.1, 30.5] })
 })
 it('rejects ambiguous headers, broken quotes and dangerous property names', () => {
  for (const text of ['名称,名称\na,b', '名称,\na,b', '__proto__,x\na,b', '名称,x\n"a,b', '名称,x\n"a"extra,b']) expect(() => parseCsv(text)).toThrow()
 })
 it('does not infer X/Y, addresses or arbitrary numbers as longitude and latitude', () => {
  expect(suggestedMapping(['地址', 'X', 'Y', '编号']).longitude).toBe('')
  const doc = parseCsv('名称,地址,编号\n门店,测试路,114')
  const result = convertCsv(doc, suggestedMapping(doc.headers))
  expect(result.blocked).toBe(true)
  expect(result.geojson.features).toEqual([])
  expect(doc.rows[0].values).toEqual(['门店', '测试路', '114'])
 })
 it('keeps the complete table while explicitly reporting missing, out-of-range and malformed rows', () => {
  const doc = parseCsv('名称,经度,纬度\n正常,114,30\n缺值,,30\n越界,400,30\n多列,114,30,多余')
  const result = convertCsv(doc, mapping)
  expect(doc.rows).toHaveLength(4)
  expect(result.geojson.features).toHaveLength(1)
  expect(result.excluded).toBe(3)
  expect(result.issues.filter(i => i.level === 'error').map(i => i.row)).toEqual([3, 4, 5])
  expect(exportTableCsv(doc)).toContain('"多列","114","30","多余"')
 })
 it('uses the server coordinate bounds and never treats blanks or formulas as zero coordinates', () => {
  const doc = parseCsv('名称,经度,纬度\n零,0,0\n公式,=114,30\n高纬,114,86\n空白, ,30')
  const result = convertCsv(doc, mapping)
  expect(result.geojson.features).toHaveLength(1)
  expect(result.geojson.features[0].geometry).toEqual({ type: 'Point', coordinates: [0, 0] })
 })
 it('requires explicit numeric units, preserves source text and separates missing values from zero', () => {
  const doc = parseCsv('名称,经度,纬度,容量\nA,114,30,0\nB,114,30,\nC,114,30,001.50\nD,114,30,未知')
  expect(convertCsv(doc, { ...mapping, numeric: '容量' }).blocked).toBe(true)
  const result = convertCsv(doc, { ...mapping, numeric: '容量', unit: '吨' })
  const props = result.geojson.features.map(f => f.properties as Record<string, unknown>)
  expect(props.map(p => p['容量_数值'])).toEqual([0, null, 1.5, null])
  expect(props[2]['容量']).toBe('001.50')
  expect(props.map(p => p['容量_单位'])).toEqual(['吨', '吨', '吨', '吨'])
  expect(result.excluded).toBe(0)
  expect(result.issues.filter(i => i.level === 'warning')).toHaveLength(2)
 })
 it('does not overwrite existing source properties when deriving numeric columns', () => {
  const doc = parseCsv('名称,经度,纬度,面积,面积_数值,面积_单位\nA,114,30,1.25,原值,原单位')
  const result = convertCsv(doc, { ...mapping, numeric: '面积', unit: '亩' })
  expect(result.numericField).toBe('面积_数值_2')
  expect((result.geojson.features[0].properties as Record<string, unknown>)['面积_数值']).toBe('原值')
 })
 it('blocks 501-point map uploads while retaining a table under the local ledger limit', () => {
  const doc = parseCsv('名称,经度,纬度\n' + Array.from({ length: 501 }, (_, i) => `A${i},114,30`).join('\n'))
  expect(convertCsv(doc, mapping).blocked).toBe(true)
  expect(doc.rows).toHaveLength(501)
  expect(() => parseCsv('名称\n' + Array(2001).fill('A').join('\n'))).toThrow('最多 2000')
 })
 it('blocks mappings that exceed the backend property cap rather than dropping columns', () => {
  const fields = ['名称', '经度', '纬度', ...Array.from({ length: 37 }, (_, i) => '字段' + i)]
  const doc = parseCsv(fields.join(',') + '\n' + ['A', '114', '30', ...Array(37).fill('value')].join(','))
  expect(convertCsv(doc, mapping).blocked).toBe(true)
  expect(doc.headers).toHaveLength(40)
 })
 it('treats user text as data and protects whitespace-prefixed formula exports', () => {
  for (const input of ['=1+1', '  =SUM(A1)', '\t@command', '-2+3', '+1']) expect(csvCell(input)).toMatch(/^"'/)
  const doc = parseCsv('名称,经度,纬度\n<script>alert(1)</script>,114,30')
  expect((convertCsv(doc, mapping).geojson.features[0].properties as Record<string, unknown>).name).toBe('<script>alert(1)</script>')
  expect(csvCell('正常文本')).toBe('"正常文本"')
 })
 it('decodes legacy Chinese CSV without silently replacing invalid UTF-8', () => {
  const bytes = new Uint8Array([0xd6, 0xd0, 0xce, 0xc4])
  expect(new TextDecoder('gb18030', { fatal: true }).decode(bytes)).toBe('中文')
  expect(() => new TextDecoder('utf-8', { fatal: true }).decode(bytes)).toThrow()
 })
})
describe('separate browser ledger persistence', () => {
 it('does not silently erase malformed saved records', () => {
  expect(() => readLocalTables({ getItem: () => '{bad' })).toThrow()
  expect(() => readLocalTables({ getItem: () => '[{"id":"broken"}]' })).toThrow('没有覆盖')
  expect(readLocalTables({ getItem: () => null })).toEqual([])
 })
 it('propagates storage failures instead of claiming that the table was saved', () => {
  let stored = 'existing'
  expect(() => persistLocalTables([], { setItem: () => { throw Error('quota') } })).toThrow('quota')
  persistLocalTables([], { setItem: (_key, value) => { stored = value } })
  expect(stored).toBe('[]')
 })
})
