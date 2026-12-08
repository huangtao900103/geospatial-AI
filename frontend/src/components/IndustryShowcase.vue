<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import AppIcon from './AppIcon.vue'
import { api } from '../services/api'
import { SCENE_MODULES } from '../workspaces/scene-catalog.js'
import { decodeIndustryApplications, decodeIndustryProducts, decodeIndustryTemplates, industryPreviewUrl } from '../services/industry-showcase'
import type { IndustryApplication, IndustryModule, IndustryProduct, IndustryScene, IndustryTemplate } from '../services/industry-showcase'
import '../styles/industry-showcase.css'

const props = withDefaults(defineProps<{ active?: boolean; initialIndustry?: string }>(), { active: true, initialIndustry: 'agriculture' })
const emit = defineEmits<{ openAtlas: [id: string, version: string]; startScenario: [id: string]; reuseTemplate: [id: string]; map: []; import: [] }>()
const industries: IndustryModule[] = SCENE_MODULES
const selectedIndustry = ref(industries.some(item => item.id === props.initialIndustry) ? props.initialIndustry : 'agriculture')
const search = ref(''), expanded = ref(false), loading = ref(false)
const applications = ref<IndustryApplication[]>([]), products = ref<IndustryProduct[]>([])
const applicationsLoaded = ref(false), productsLoaded = ref(false)
const applicationsError = ref(''), productsError = ref(''), businessNote = ref('')
const templates = ref<IndustryTemplate[]>([]), templatesLoaded = ref(false), templatesError = ref(''), templatesExpanded = ref(false)
const unavailableCount = ref(0), productionRecordCount = ref<number>()
const previews = ref<Record<string, { url: string | null; failed: boolean }>>({})
let generation = 0, previewGeneration = 0, controller: AbortController | undefined, previewController: AbortController | undefined, disposed = false

const industry = computed(() => industries.find(item => item.id === selectedIndustry.value) || industries[0]!)
const appById = computed(() => new Map(applications.value.map(item => [item.id, item])))
const matches = computed(() => {
 const query = search.value.trim().toLocaleLowerCase()
 return industry.value.items.filter(scene => [scene.name, scene.note, scene.data, ...scene.tools.map(id => appById.value.get(id)?.name || '')].join(' ').toLocaleLowerCase().includes(query))
})
const visibleScenes = computed(() => expanded.value || search.value.trim() ? matches.value : matches.value.slice(0, 6))
const industryProducts = computed(() => {
 const ids = new Set(industry.value.items.map(item => item.id))
 return products.value.filter(item => item.scene_ids.some(id => ids.has(id)))
})
const featuredProducts = computed(() => industryProducts.value.slice(0, 3))
const availableTools = computed(() => new Set(industry.value.items.flatMap(scene => scene.tools).filter(id => appById.value.get(id)?.ready)).size)
const visibleTemplates = computed(() => templatesExpanded.value ? templates.value : templates.value.slice(0, 3))
const sceneApps = (scene: IndustryScene) => scene.tools.flatMap(id => appById.value.get(id) ? [appById.value.get(id)!] : [])
const readyApps = (scene: IndustryScene) => sceneApps(scene).filter(app => app.ready)
const outputs = (scene: IndustryScene) => [...new Set(readyApps(scene).flatMap(app => app.outputs))].slice(0, 3)
const productKey = (product: IndustryProduct) => product.id + ':' + product.product_sha256
const preview = (product: IndustryProduct) => previews.value[productKey(product)]
function metric(product: IndustryProduct): string {
 const item = product.summary_metrics[0]
 if (!item) return product.layer_count === 0 ? '资料与来源记录' : '配准图层与来源记录'
 const value = typeof item.value === 'number' ? item.value.toLocaleString('zh-CN', { maximumFractionDigits: Math.max(0, Math.min(6, item.precision ?? 2)) }) : item.value ?? '未知'
 return `${item.label} ${value}${item.value === null ? '' : ' ' + item.unit}`
}
function chooseIndustry(id: string) { selectedIndustry.value = id; search.value = ''; expanded.value = false }
function openScenario(scene: IndustryScene) {
 if (!applicationsError.value && applicationsLoaded.value && readyApps(scene).length) emit('startScenario', scene.id)
}
function previewFailed(product: IndustryProduct) { previews.value[productKey(product)] = { url: null, failed: true } }
async function refresh() {
 if (!props.active || disposed) return
 const current = ++generation
 controller?.abort(); controller = new AbortController(); loading.value = true
 const responses = await Promise.allSettled(['/applications', '/agriculture-atlas', '/assistant/shortcuts'].map(path => api<unknown>(path, { signal: controller?.signal })))
 if (disposed || current !== generation) return
 for (const [index, response] of responses.entries()) {
  try {
   if (response.status === 'rejected') throw response.reason
   if (index === 0) { const catalog = decodeIndustryApplications(response.value); applications.value = catalog.applications; businessNote.value = catalog.businessNote; applicationsLoaded.value = true; applicationsError.value = '' }
   else if (index === 1) { const catalog = decodeIndustryProducts(response.value); for (const key of Object.keys(previews.value)) if (previews.value[key]?.failed) delete previews.value[key]; products.value = catalog.products; productionRecordCount.value = catalog.productionRecordCount; unavailableCount.value = catalog.unavailableCount; productsLoaded.value = true; productsError.value = '' }
   else { templates.value = decodeIndustryTemplates(response.value); templatesLoaded.value = true; templatesError.value = '' }
  } catch (error) { const message = error instanceof Error ? error.message : '读取失败，请重试'; if (index === 0) applicationsError.value = message; else if (index === 1) productsError.value = message; else templatesError.value = message }
 }
 loading.value = false
}
async function loadPreviews() {
 const current = ++previewGeneration
 previewController?.abort(); previewController = new AbortController()
 if (!props.active || disposed) return
 const pending = featuredProducts.value.filter(product => !preview(product))
 await Promise.all(pending.map(async product => {
  try {
   const detail = await api<unknown>('/agriculture-atlas/' + encodeURIComponent(product.id) + '?product_sha256=' + product.product_sha256, { signal: previewController?.signal })
   const url = industryPreviewUrl(detail, product)
   if (!disposed && current === previewGeneration) previews.value[productKey(product)] = { url, failed: false }
  } catch { if (!disposed && current === previewGeneration) previews.value[productKey(product)] = { url: null, failed: true } }
 }))
}
watch(featuredProducts, () => { void loadPreviews() })
watch(() => props.active, value => {
 if (value) { void refresh(); void loadPreviews() }
 else { ++generation; ++previewGeneration; controller?.abort(); previewController?.abort(); loading.value = false }
})
onMounted(() => { if (props.active) void refresh() })
onBeforeUnmount(() => { disposed = true; ++generation; ++previewGeneration; controller?.abort(); previewController?.abort() })
</script>

<template>
 <section class="industry-showcase" aria-labelledby="industry-title" :aria-busy="loading">
  <header class="industry-heading">
   <div><span class="industry-kicker">场景与成果</span><h1 id="industry-title">从业务问题开始</h1><p>了解所需数据、现有工具与交付成果，再进入地图配置分析。</p></div>
   <div class="industry-heading-actions"><button class="industry-button" @click="emit('import')"><AppIcon name="data" />导入我的数据</button><button class="industry-button primary" @click="emit('map')"><AppIcon name="map" />进入地图</button></div>
  </header>

  <nav class="industry-tabs" aria-label="选择行业">
   <button v-for="item in industries" :key="item.id" :aria-pressed="selectedIndustry === item.id" @click="chooseIndustry(item.id)"><span>{{ item.name }}</span><small>{{ item.items.length }}个场景</small></button>
  </nav>

  <div class="industry-summary">
   <div><h2>{{ industry.name }}场景</h2><p>{{ industry.description }}</p></div>
   <div class="industry-live-counts" aria-live="polite"><span><b>{{ applicationsLoaded ? availableTools : '—' }}</b>项工具{{ applicationsError ? '（上次读取）' : '就绪' }}</span><span><b>{{ productsLoaded ? industryProducts.length : '—' }}</b>个关联成果视图</span></div>
  </div>
  <div v-if="applicationsError || productsError" class="industry-notice" role="alert"><div><b>部分内容暂未更新{{ applicationsLoaded || productsLoaded ? '，已保留上次读取内容' : '' }}</b><p v-if="applicationsError">专题能力：{{ applicationsError }}</p><p v-if="productsError">区域成果：{{ productsError }}</p></div><button class="industry-button" :disabled="loading" @click="refresh">重试</button></div>
  <p class="industry-status-note">工具就绪表示具备基础分析能力，数据覆盖和质量仍需核验。行业台账、实时监测和部门系统以实际接入情况为准。</p>

  <div class="industry-layout">
   <section class="industry-scenes" aria-label="行业场景目录">
    <div class="industry-search"><label class="sr-only" for="industry-search">查找行业场景</label><input id="industry-search" v-model="search" type="search" placeholder="查找业务问题、场景或所需数据"><button class="industry-button quiet" :disabled="loading" @click="refresh">{{ loading ? '读取中…' : '刷新目录' }}</button></div>
    <div class="industry-scene-grid">
     <article v-for="scene in visibleScenes" :key="scene.id" class="industry-scene-card">
      <header><h3>{{ scene.name }}</h3><span class="industry-status" :class="{ ready: applicationsLoaded && !applicationsError && readyApps(scene).length }">{{ applicationsError ? '状态待更新' : !applicationsLoaded ? '读取状态中' : readyApps(scene).length ? '工具可用' : '工具待就绪' }}</span></header>
      <p class="industry-value">{{ scene.note }}</p>
      <dl><div><dt>需要数据</dt><dd>{{ scene.data }}</dd></div><div><dt>现有交付</dt><dd>{{ outputs(scene).length ? outputs(scene).join(' · ') : applicationsLoaded ? '现有工具尚未就绪，暂不承诺分析交付。' : '读取专题交付目录中…' }}</dd></div></dl>
      <details class="industry-tool-details"><summary>可用工具与范围 <span>{{ readyApps(scene).length }}/{{ sceneApps(scene).length }}</span></summary><ul v-if="sceneApps(scene).length"><li v-for="app in sceneApps(scene)" :key="app.id"><b>{{ app.name }}<small>{{ app.ready ? '已就绪' : '未就绪' }}</small></b><p>{{ app.scope_label }}</p><p v-if="!app.ready">{{ app.readiness_note }}</p></li></ul><p v-else>尚未读取到关联工具。</p></details>
      <footer><span>业务数据按需导入</span><button class="industry-button primary" :disabled="!applicationsLoaded || !!applicationsError || !readyApps(scene).length" @click="openScenario(scene)">使用此场景<span aria-hidden="true">→</span></button></footer>
     </article>
    </div>
    <p v-if="!matches.length" class="industry-empty">没有匹配场景，请调整搜索词。</p>
    <button v-else-if="!expanded && !search.trim() && matches.length > visibleScenes.length" class="industry-expand" @click="expanded = true">查看全部{{ matches.length }}个{{ industry.name }}场景 <span aria-hidden="true">↓</span></button>
   </section>

   <aside class="industry-results" aria-labelledby="industry-results-title">
    <header><span class="industry-kicker">已有成果</span><h2 id="industry-results-title">先看实际交付</h2><p>按目录返回的行业关联展示，打开时校验成果版本。</p></header>
    <div class="industry-product-list">
     <article v-for="product in featuredProducts" :key="productKey(product)" class="industry-product">
      <button class="industry-product-open" @click="emit('openAtlas', product.id, product.product_sha256)">
       <div v-if="preview(product)?.url" class="industry-product-image"><img :src="preview(product)!.url!" :alt="product.title + '配准成果预览'" loading="lazy" @error="previewFailed(product)"><span>实际成果预览</span></div>
       <div class="industry-product-info"><span class="industry-product-period">{{ product.period_label || '观测时间见成果详情' }}</span><h3>{{ product.title }}</h3><p>{{ product.scope_label || '适用范围见成果详情' }}</p><strong>{{ metric(product) }}</strong><p v-if="product.quality?.status === 'below_target'" class="industry-quality">低覆盖参考：{{ product.quality.warning || '有效覆盖未达到目标，请查看详情。' }}</p><p v-if="preview(product)?.failed" class="industry-preview-error">预览暂不可用，可打开详情核对。</p><span class="industry-product-link">{{ product.layer_count === 0 ? '查看资料与来源' : '查看成果与地图' }} <span aria-hidden="true">↗</span></span></div>
      </button>
     </article>
    </div>
    <p v-if="!productsLoaded && !productsError" class="industry-empty">读取实际成果中…</p>
    <div v-else-if="!industryProducts.length" class="industry-no-products"><AppIcon name="layers" /><p>{{ productsError ? '暂时无法读取此行业成果。' : '当前目录没有此行业的已归档成果。' }}</p><small>可先导入业务数据，再配置场景分析。</small><button class="industry-button" @click="emit('import')">导入业务数据</button></div>
    <p v-if="productsLoaded" class="industry-catalog-note">全目录{{ products.length }}个成果视图<span v-if="productionRecordCount !== undefined">，来自{{ productionRecordCount }}份生产记录</span>。视图数量不等于独立生产次数。<span v-if="unavailableCount">另有{{ unavailableCount }}个成果未通过可用性检查，未列入展示。</span></p>
   </aside>
  </div>

  <section class="industry-templates" aria-labelledby="industry-templates-title">
   <header><div><h2 id="industry-templates-title">我的分析模板 <small v-if="templatesLoaded">{{ templates.length }}</small></h2><p>复用已保存的分析条件，先核对新方案，再确认运行。</p></div><button v-if="templates.length > 3" class="industry-button quiet" @click="templatesExpanded = !templatesExpanded">{{ templatesExpanded ? '收起模板' : '查看全部模板' }}</button></header>
   <div v-if="templatesError" class="industry-notice" role="alert"><div><b>模板暂未更新</b><p>{{ templatesError }}</p></div><button class="industry-button" :disabled="loading" @click="refresh">重试</button></div>
   <div v-if="visibleTemplates.length" class="industry-template-grid"><article v-for="item in visibleTemplates" :key="item.id"><AppIcon name="clock" /><div><h3>{{ item.name }}</h3><p>{{ item.question }}</p><button class="industry-template-use" :disabled="!!templatesError" @click="emit('reuseTemplate', item.id)">生成新方案 <span aria-hidden="true">→</span></button></div></article></div>
   <p v-else-if="templatesLoaded && !templatesError" class="industry-template-empty">尚未保存分析模板。完成分析后，可在成果详情中选择“保存分析模板”。</p>
   <p v-else-if="!templatesError" class="industry-template-empty">读取分析模板中…</p>
  </section>
  <section class="industry-next" aria-label="从成果到复用"><AppIcon name="layers" /><div><h2>把场景用于自己的数据</h2><p>选择场景，关联业务数据并调整范围与条件。已有成果按原版本打开；更换数据或时期后需重新分析。</p><small v-if="businessNote">{{ businessNote }}</small></div><button class="industry-button" @click="emit('import')">准备业务数据</button></section>
 </section>
</template>
