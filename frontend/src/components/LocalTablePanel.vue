<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { migrateLocalTable, archiveLocalTable, localTableError, localTables, refreshLocalTables, type LocalTable } from '../services/localTables'
import { exportTableCsv } from '../services/tabularImport'
const selectedId = ref(''), query = ref(''), page = ref(1), showArchived = ref(false), actionError = ref('')
const entries = computed(() => localTables.value.filter(t => !!t.archived === showArchived.value))
const selected = computed(() => entries.value.find(t => t.id === selectedId.value) || null)
const matching = computed(() => selected.value?.document.rows.filter(row => row.values.some(v => v.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase()))) || [])
const pages = computed(() => Math.max(1, Math.ceil(matching.value.length / 20)))
const visibleRows = computed(() => matching.value.slice((page.value - 1) * 20, page.value * 20))
const columnNames = computed(() => { const source = selected.value?.document; if (!source) return []; const width = Math.max(source.headers.length, ...source.rows.map(r => r.values.length)); return Array.from({ length: width }, (_, i) => source.headers[i] || `附加列 ${i - source.headers.length + 1}`) })
watch([query, selectedId, showArchived], () => { page.value = 1; actionError.value = '' })
watch(pages, value => { if (page.value > value) page.value = value })
onMounted(refreshLocalTables)
function open(item: LocalTable) { selectedId.value = item.id; query.value = '' }
async function migrate(item:LocalTable){try{await migrateLocalTable(item)}catch(e){actionError.value=(e as Error).message}}
async function archive(item: LocalTable, value: boolean) { try { await archiveLocalTable(item.id, value); if (selectedId.value === item.id) selectedId.value = '' } catch (e) { actionError.value = e instanceof Error ? e.message : '状态更新失败' } }
function download(item: LocalTable, filtered = false) {
 const doc = filtered ? { headers: item.document.headers, rows: matching.value } : item.document
 const url = URL.createObjectURL(new Blob([exportTableCsv(doc)], { type: 'text/csv;charset=utf-8' })), a = document.createElement('a')
 a.href = url; a.download = item.name.replace(/[\\/:*?"<>|]/g, '_').slice(0,80) + (filtered ? '_筛选' : '_完整') + '.csv'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>
<template>
 <section class="local-table-ledgers" aria-label="本机表格台账">
  <div class="vue-data-toolbar"><div><h2>本机表格台账</h2><p>完整保留 CSV 记录，包括无坐标和无法上图的行；与服务器空间图层分开管理。</p></div><button class="btn" @click="showArchived=!showArchived">{{showArchived?'查看使用中台账':'查看已归档台账'}}</button></div>
  <p class="local-table-record-notice">新增台账保存到本机服务，可跨浏览器读取。旧浏览器台账可转存；没有坐标的记录保留在表格中。</p>
  <p v-if="localTableError || actionError" role="alert" class="vue-error">{{actionError || localTableError}}</p>
  <div v-if="entries.length" class="vue-dataset-grid"><article v-for="item in entries" :key="item.id" class="vue-source-card"><div class="local-table-context"><span>{{item.scope==='server'?'服务端保存':'旧浏览器记录'}}</span><span>v{{item.version}}</span></div><h3>{{item.name}}</h3><p>{{item.document.rows.length}} 条记录 · {{item.document.headers.length}} 列</p><p>{{item.filename}} · {{new Date(item.createdAt).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}}</p><button v-if="item.scope==='browser'" class="btn" @click="migrate(item)">转存到本机服务</button><button class="btn primary" @click="open(item)">查看台账</button><button class="btn" @click="download(item)">导出 CSV</button><button class="btn" @click="archive(item,!item.archived)">{{item.archived?'恢复':'归档'}}</button></article></div>
  <p v-else class="local-table-record-notice">{{showArchived?'没有已归档表格。':'暂无本机表格。上传 CSV 后可选择“保存完整表格台账”。'}}</p>
  <section v-if="selected" class="local-table-view" aria-label="表格明细"><div class="import-section-heading"><div><h3>{{selected.name}}</h3><span>源文件：{{selected.filename}} · 原始值保留</span></div><button class="btn" @click="selectedId=''">收起明细</button></div><div class="local-table-filters"><label class="sr-only" for="local-table-search">搜索台账记录</label><input id="local-table-search" v-model="query" type="search" placeholder="搜索任意字段内容"><button class="btn" @click="query=''">恢复全部</button><button class="btn" :disabled="!matching.length" @click="download(selected,true)">导出全部匹配记录</button></div><p>共 {{selected.document.rows.length}} 条 · 匹配 {{matching.length}} 条；不按当前分页截断导出。</p><div class="import-table-wrap"><table><thead><tr><th>源记录序号</th><th v-for="(field,index) in columnNames" :key="index">{{field}}</th></tr></thead><tbody><tr v-for="row in visibleRows" :key="row.row"><td>{{row.row}}</td><td v-for="(_,index) in columnNames" :key="index">{{row.values[index] ?? '—'}}</td></tr><tr v-if="!matching.length"><td :colspan="columnNames.length+1">没有匹配记录，请调整查询。</td></tr></tbody></table></div><div class="local-table-paging"><span>每页 20 条 · {{page}} / {{pages}}</span><div><button class="btn" :disabled="page<=1" @click="page--">上一页</button><button class="btn" :disabled="page>=pages" @click="page++">下一页</button></div></div><p class="local-table-record-notice">导出时，对可能被表格软件解释为公式的文本增加单引号保护；台账原值不变。记录序号包含表头。</p></section>
 </section>
</template>
