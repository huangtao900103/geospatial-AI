<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useWorkspaceStore } from '../stores/workspace'
import { convertCsv, exportIssuesCsv, exportTableCsv, importLimits, parseCsv, suggestedMapping, type CsvDocument, type CsvMapping } from '../services/tabularImport'
import { saveLocalTable } from '../services/localTables'
const emit = defineEmits<{ uploaded: [id: string]; tableSaved: [id: string] }>()
const store = useWorkspaceStore(), name = ref(''), error = ref(''), busy = ref(false), filename = ref(''), encoding = ref('utf-8')
const content = ref<unknown>(null), document = ref<CsvDocument | null>(null), selectedFile = ref<File | null>(null)
const mapping = ref<CsvMapping>({ name: '', longitude: '', latitude: '', numeric: '', unit: '' })
const confirmedCrs = ref(false), excludeInvalid = ref(false), keepTable = ref(true), savedTableId = ref('')
function openAdvanced(){window.location.hash='#/platform/assets'}
let sequence = 0
const conversion = computed(() => document.value ? convertCsv(document.value, mapping.value) : null)
const issueCount = computed(() => conversion.value?.issues.filter(i => i.level === 'error' && i.row > 0).length || 0)
const geometryCount = computed(() => conversion.value?.geojson.features.length ?? (content.value as {features?: unknown[]})?.features?.length ?? 0)
const canUpload = computed(() => !busy.value && confirmedCrs.value && geometryCount.value > 0 && (!document.value || (!!conversion.value && !conversion.value.blocked && (!issueCount.value || excludeInvalid.value))))
watch(mapping, () => { excludeInvalid.value = false; savedTableId.value = '' }, { deep: true })
watch(name, () => { savedTableId.value = '' })
async function readFile(file: File) {
 const id = ++sequence; content.value = null; document.value = null; error.value = ''; confirmedCrs.value = false; excludeInvalid.value = false; savedTableId.value = ''; filename.value = file.name
 try {
  if (file.size > importLimits.bytes) throw Error('文件超过 2MiB，请拆分文件')
  if (/\.xlsx?$/i.test(file.name)) throw Error('当前请在 Excel 中另存为 CSV UTF-8，再选择该文件；暂不直接读取 Excel 工作簿')
  const buffer = await file.arrayBuffer()
  const csv = /\.csv$/i.test(file.name)
  let text: string
  try { text = new TextDecoder(csv ? encoding.value : 'utf-8', { fatal: true }).decode(buffer) }
  catch { throw Error('文字编码无法解码，请切换 CSV 编码，或在 Excel 另存为 CSV UTF-8') }
  if (id !== sequence) return
  if (csv) { document.value = parseCsv(text); mapping.value = suggestedMapping(document.value.headers) }
  else {
   const geo = JSON.parse(text.replace(/^\uFEFF/, ''))
   if (!geo || geo.type !== 'FeatureCollection' || !Array.isArray(geo.features)) throw Error('请选择 CSV 或 GeoJSON FeatureCollection 文件')
   if (geo.features.length < 1 || geo.features.length > importLimits.features) throw Error('地图图层须为 1 至 500 个要素')
   content.value = geo
  }
  name.value = file.name.replace(/\.(csv|geojson|json)$/i, '')
 } catch (e) { if (id === sequence) error.value = e instanceof Error ? e.message : '文件读取失败' }
}
async function select(event: Event) { const file = (event.target as HTMLInputElement).files?.[0]; selectedFile.value = file || null; if (file) await readFile(file) }
async function changeEncoding() { if (selectedFile.value && /\.csv$/i.test(selectedFile.value.name)) await readFile(selectedFile.value) }
function download(text: string, suffix: string) { const url = URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' })), link = window.document.createElement('a'); link.href = url; link.download = (name.value || '导入数据').replace(/[\\/:*?"<>|]/g, '_').slice(0,80) + suffix; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000) }
async function retainTable() {
 if (!document.value) throw Error('没有可保存的表格')
 if (!savedTableId.value) savedTableId.value = (await saveLocalTable({ name: name.value.trim() || filename.value, filename: filename.value, document: document.value, mapping: mapping.value })).id
 return savedTableId.value
}
async function saveTable() { if(busy.value)return;busy.value=true;error.value = ''; try { const id = await retainTable(); emit('tableSaved', id); store.overlay = null; store.toast('完整表格已保存为本机台账；没有坐标的记录不会上图') } catch (e) { error.value = e instanceof Error ? e.message : '表格保存失败' }finally{busy.value=false} }
async function submit() {
 if (!canUpload.value) return
 busy.value = true; error.value = ''
 try {
  if (document.value && keepTable.value) await retainTable()
  const geojson = conversion.value?.geojson || content.value
  const dataset = await store.importDataset(name.value.trim() || '上传图层', geojson)
  const excluded = conversion.value?.excluded || 0
  emit('uploaded', dataset.id); store.overlay = null
  store.toast(`已导入 ${geometryCount.value} 个空间对象${excluded ? `，按确认排除 ${excluded} 条无法上图记录` : ''}${savedTableId.value ? '；完整表格另存于本机台账' : ''}`)
 } catch (e) { error.value = (e instanceof Error ? e.message : '导入失败') + (savedTableId.value ? '；完整表格已保留在本机台账，空间图层尚未确认导入成功。' : '') }
 finally { busy.value = false }
}
</script>
<template>
 <form class="import-wizard" @submit.prevent="submit">
  <p class="import-lead">导入自己的业务数据，先核对，再保存或上图。</p><button type="button" class="btn" @click="store.overlay=null;store.view='platform';openAdvanced()">导入 Excel、SHP、栅格或成果附件 →</button>
  <div class="import-file-row"><label class="field">数据名称<input v-model="name" maxlength="100" autocomplete="off" :disabled="busy"></label><label class="field">CSV 文字编码<select v-model="encoding" :disabled="busy" @change="changeEncoding"><option value="utf-8">UTF-8（推荐）</option><option value="gb18030">GB18030 / 中文编码</option></select></label></div>
  <label class="field">选择文件<input id="upload-file" type="file" accept=".csv,.geojson,.json,text/csv,application/geo+json,application/json" :disabled="busy" @change="select"></label>
  <p class="import-note">CSV 或 WGS84 GeoJSON，单文件 ≤ 2MiB。Excel 请另存为 CSV UTF-8。地图最多 500 个要素、5000 个坐标；本机表格最多 2000 行。</p>
  <template v-if="document">
   <div class="import-summary"><strong>{{filename}}</strong><span>{{document.rows.length}} 条原始记录 · {{document.headers.length}} 列</span><span>原始字段保留</span></div>
   <h3>字段映射</h3>
   <div class="import-mapping-grid"><label class="field">对象名称<select v-model="mapping.name" :disabled="busy"><option value="">使用记录编号</option><option v-for="field in document.headers" :key="field" :value="field">{{field}}</option></select></label><label class="field">经度字段<select v-model="mapping.longitude" :disabled="busy"><option value="">无经度 / 暂不上图</option><option v-for="field in document.headers" :key="field" :value="field">{{field}}</option></select></label><label class="field">纬度字段<select v-model="mapping.latitude" :disabled="busy"><option value="">无纬度 / 暂不上图</option><option v-for="field in document.headers" :key="field" :value="field">{{field}}</option></select></label><label class="field">数值字段（可选）<select v-model="mapping.numeric" :disabled="busy"><option value="">保留原值，暂不转换</option><option v-for="field in document.headers" :key="field" :value="field">{{field}}</option></select></label><label v-if="mapping.numeric" class="field">数值单位<input v-model="mapping.unit" maxlength="30" placeholder="如：亩、吨、台" :disabled="busy"></label></div>
   <p v-if="conversion?.numericField" class="import-note">新增“{{conversion.numericField}}”“{{conversion.unitField}}”供后续统计选择，原字段不覆盖，缺值不填零；此处不做单位换算。</p>
   <p v-if="mapping.name && document.headers.includes('name') && mapping.name!=='name'" class="import-note">原表已有 name 字段，地图名称沿用原 name，所选名称字段仍完整保留。</p>
   <div class="import-table-wrap"><table><caption>原始数据预览 · 前 5 条</caption><thead><tr><th>记录</th><th v-for="field in document.headers" :key="field">{{field}}</th></tr></thead><tbody><tr v-for="row in document.rows.slice(0,5)" :key="row.row"><td>{{row.row}}</td><td v-for="(value,index) in row.values" :key="index">{{value || '—'}}</td></tr></tbody></table></div>
   <section v-if="conversion?.issues.length" class="import-issues" aria-label="导入校验问题"><div class="import-section-heading"><strong>{{conversion.blocked ? '上图配置待完善' : `上图检查：${geometryCount} 条有效，${issueCount} 条无法上图`}}</strong><button class="btn" type="button" @click="download(exportIssuesCsv(conversion.issues),'_检查问题.csv')">下载问题清单</button></div><ul><li v-for="(issue,index) in conversion.issues.slice(0,8)" :key="index" :class="issue.level">{{issue.row ? `第 ${issue.row} 条（含表头）` : '配置'}}：{{issue.message}}</li></ul><p v-if="conversion.issues.length>8">其余 {{conversion.issues.length-8}} 项见问题清单。</p></section>
   <p v-else class="import-success" role="status">{{geometryCount}} 条空间记录通过前端检查，提交后仍由服务端校验。</p>
   <label v-if="issueCount && !conversion?.blocked" class="import-check"><input v-model="excludeInvalid" type="checkbox" :disabled="busy">我确认地图只导入 {{geometryCount}} 条有效记录，排除上述 {{issueCount}} 条问题记录。</label>
   <label class="import-check"><input v-model="keepTable" type="checkbox" :disabled="busy">上图时同时保存完整 CSV 为本机台账（包含无坐标和问题记录）。</label>
  </template>
  <p v-else-if="content" class="import-summary">已读取 {{filename}} · {{geometryCount}} 个要素。提交时继续检查几何、坐标和属性。</p>
  <label v-if="content || document" class="import-check"><input v-model="confirmedCrs" type="checkbox" :disabled="busy">我确认用于上图的坐标为 WGS84，经度在前、纬度在后；不是 GCJ-02、BD-09 或投影坐标。</label>
  <p v-if="document" class="import-note">没有坐标也可保存完整表格；完整台账保存到本机服务，可跨浏览器读取；无坐标记录不会生成位置。导出 CSV 会对可能被表格软件解释为公式的文本加前缀保护。</p>
  <p v-if="error" class="vue-error" role="alert">{{error}}</p>
  <div class="dialog-actions import-actions"><button v-if="document" class="btn" type="button" :disabled="busy" @click="download(exportTableCsv(document),'_完整表格.csv')">下载完整表格</button><button v-if="document" class="btn" type="button" :disabled="busy" @click="saveTable">保存完整表格台账</button><button class="btn primary" type="submit" :disabled="!canUpload">{{busy ? '正在校验并导入…' : `确认并上图${geometryCount ? '（'+geometryCount+'）' : ''}`}}</button></div>
 </form>
</template>
