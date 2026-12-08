<script setup lang="ts">
import { computed, getCurrentInstance, markRaw, onBeforeUnmount, onMounted, shallowRef, ref, watch } from 'vue'
import PlatformWorkspace from './components/PlatformWorkspace.vue'
import AnalysisComposer from './components/AnalysisComposer.vue'
import IndustryShowcase from './components/IndustryShowcase.vue'
import AppIcon from './components/AppIcon.vue'
import EngineWorkspace from './components/EngineWorkspace.vue'
import WorkspaceDialog from './components/WorkspaceDialog.vue'
import DataWorkspace from './components/DataWorkspace.vue'
import ResourceNotice from './components/ResourceNotice.vue'
import VectorAnalysis from './components/VectorAnalysis.vue'
import IntegrationsView from './components/IntegrationsView.vue'
import type { WorkspaceRuntime } from './adapters/runtime'
import { useWorkspaceStore } from './stores/workspace'
import { parseRoute, routeHash } from './services/navigation'
import type { Analysis, MapTab, View } from './types/api'
import { workMode,workModes,workEntries,setWorkMode,modeForRoute,activeEntry,canLeaveWorkspace,approvedNavigation,pendingWorkspaceIntent,type WorkMode } from './services/experience'
import { platformProject,platformApi,setPlatformProject,platformContext,pendingProposal,type RecordItem } from './services/platform'
import './styles/focused-workspace.css'
const appContext=getCurrentInstance()?.appContext
const store = useWorkspaceStore()
const preview=!!document.querySelector('meta[name="geoai-preview"]')
const runtime=shallowRef<WorkspaceRuntime>(),route=ref(location.hash),projects=ref<RecordItem[]>([]),projectError=ref('')
let acceptedHash=location.hash,projectVersion=0,runtimeVersion=0
let projectTransition:Promise<void>=Promise.resolve()
const navigation=computed(()=>workEntries[workMode.value])
const modeInfo=computed(()=>workModes.find(m=>m.id===workMode.value)!)
const currentTitle=computed(()=>navigation.value.find(i=>i.key===activeEntry(route.value,workMode.value))?.label||'时空智能')
const legacyPage=computed(()=>store.view==='data'||['production','area','vector'].includes(store.view)||store.view==='map'&&store.tab!=='map')
async function ensureLocalProject(){
 if(platformProject.value==='local')return true
 if(!window.confirm('此功能使用本地参考项目的资料。切换到“本地工作项目”后继续？'))return false
 setPlatformProject('local');await projectTransition;return true
}
function openHash(hash:string,mode?:WorkMode){
 if(hash===location.hash&&(!mode||mode===workMode.value))return
 if(!canLeaveWorkspace())return
 if(mode)setWorkMode(mode);else setWorkMode(modeForRoute(hash))
 acceptedHash=hash;location.hash=hash;routeChanged();store.sidebar=false
}
async function navigate(view:View,tab?:MapTab){
 if(!canLeaveWorkspace())return
 if((['data','production','area','vector'].includes(view)||view==='map'&&tab&&tab!=='map')&&!await ensureLocalProject())return
 if(view==='platform'){openHash(workEntries[workMode.value][0].hash);return}
 const hash=routeHash(view,view==='map'?(tab||'map'):undefined)
 if(hash===location.hash&&view==='map'&&tab)runtime.value?.setTab(tab)
 openHash(hash)
}
function changeMode(event:Event){const input=event.target as HTMLSelectElement,mode=input.value as WorkMode;input.value=workMode.value;openHash(workEntries[mode][0].hash,mode)}
async function refreshProjects(){const version=++projectVersion;try{const b=await platformApi('/bootstrap');if(version!==projectVersion)return;projects.value=b.projects;projectError.value=''}catch(e){if(version===projectVersion)projectError.value=(e as Error).message}}
function changeProject(event:Event){const input=event.target as HTMLSelectElement,project=input.value;input.value=platformProject.value;if(canLeaveWorkspace())setPlatformProject(project)}
function projectChanged(){projectTransition=rebuildProject()}
async function rebuildProject(){
 const generation=++runtimeVersion
 store.promptDraft='';store.promptContext={};store.setArea(null);pendingProposal.value=null;pendingWorkspaceIntent.value=null;store.overlay=null;store.dialog=null
 runtime.value?.destroy();runtime.value=undefined
 const module=await import('./adapters/runtime');if(generation!==runtimeVersion)return;runtime.value=markRaw(new module.WorkspaceRuntime(navigate,appContext))
 if(platformProject.value!=='local'&&legacyPage.value)openHash('#/map/map','use')
 await refreshProjects()
}
function openLegacy(value:{view:View;tab?:MapTab}){navigate(value.view,value.tab)}
function importData(){if(canLeaveWorkspace())store.overlay='upload'}
function openAsset(asset:RecordItem,flow=false){if(!canLeaveWorkspace())return;store.overlay=null;platformContext.value={asset_id:asset.id,asset_name:asset.name};pendingWorkspaceIntent.value={action:flow?'flow':'asset',asset_id:asset.id};openHash(flow?'#/platform/scenes':'#/platform/assets','produce')}
async function platformMap(item:Record<string,any>){try{await runtime.value?.showPlatformResult(item)}catch(e){store.toast(e instanceof Error?e.message:'成果上图未完成')}}
async function tableSaved(){openHash('#/platform/assets','produce')}
async function openAtlas(id:string,version:string){if(!canLeaveWorkspace()||!await ensureLocalProject())return;try{await runtime.value?.openAtlasVersion(id,version)}catch(e){store.toast(e instanceof Error?e.message:'成果暂未打开')}}
async function startScenario(id:string){if(!canLeaveWorkspace()||!await ensureLocalProject())return;try{await runtime.value?.openIndustryScenario(id)}catch(e){store.toast(e instanceof Error?e.message:'场景暂未打开')}}
async function reuseTemplate(id:string){if(!canLeaveWorkspace()||!await ensureLocalProject())return;try{await runtime.value?.reuseAnalysisTemplate(id)}catch(e){store.toast(e instanceof Error?e.message:'模板暂未打开')}}
function reconnect(){if(!runtime.value)location.reload();else void store.initialize()}
function routeChanged(event?:HashChangeEvent){
 const approved=approvedNavigation.value===location.hash;approvedNavigation.value=''
 if(event&&!approved&&acceptedHash!==location.hash&&!canLeaveWorkspace()){history.replaceState(null,'',acceptedHash);event.stopImmediatePropagation();return}
 const value=parseRoute(location.hash);acceptedHash=location.hash;route.value=location.hash;setWorkMode(modeForRoute(location.hash));store.view=value.view;if(value.tab)store.setTab(value.tab)
}
function keydown(event:KeyboardEvent){if((event.metaKey||event.ctrlKey)&&event.key.toLowerCase()==='k'){event.preventDefault();store.dialog=null;store.overlay='command'}if(event.key==='Escape')store.sidebar=false}
async function uploaded(id:string){try{await runtime.value?.showDataset(id)}catch(e){store.toast(e instanceof Error?e.message:'数据已上传，上图暂未完成')}}
async function action(name:string,target:HTMLElement){try{await runtime.value?.action(name,target)}catch(e){store.toast(e instanceof Error?e.message:'操作未完成')}}
async function showAnalysis(result:Analysis){try{await runtime.value?.showAnalysis(result)}catch(e){store.toast(e instanceof Error?e.message:'成果上图未完成')}}
watch(()=>store.tab,tab=>{if(store.view==='map')runtime.value?.setTab(tab)})
watch(()=>store.datasets,()=>runtime.value?.refreshUserData())
onMounted(async()=>{if(!location.hash||location.hash==='#/')location.hash=workEntries[workMode.value][0].hash;routeChanged();window.addEventListener('platform-project-changed',projectChanged);void refreshProjects();window.addEventListener('hashchange',routeChanged);window.addEventListener('keydown',keydown);try{const module=await import('./adapters/runtime');runtime.value=markRaw(new module.WorkspaceRuntime(navigate,appContext));await store.initialize()}catch(e){store.error=e instanceof Error?e.message:'页面模块加载失败'}})
onBeforeUnmount(()=>{window.removeEventListener('platform-project-changed',projectChanged);window.removeEventListener('hashchange',routeChanged);window.removeEventListener('keydown',keydown);runtime.value?.destroy();store.dispose()})
</script>
<template>
 <a class="skip" href="#main">跳到主要内容</a>
 <aside id="sidebar" class="sidebar" :class="{open:store.sidebar}">
  <a class="brand" href="#/map/map" aria-label="时空智能工作台"><span class="brand-mark"><svg viewBox="0 0 42 42"><path d="M21 3 39 13 21 23 3 13Z M3 21 21 31 39 21 M3 29 21 39 39 29" fill="none" stroke="currentColor" stroke-width="2.5"/></svg></span><span>时空智能<small>业务与生产工作台</small></span></a>
  <div class="workspace-switch"><label for="work-mode">工作模式</label><select id="work-mode" :value="workMode" @change="changeMode"><option v-for="mode in workModes" :key="mode.id" :value="mode.id">{{mode.name}}</option></select><small>{{modeInfo.description}}</small></div>
  <nav id="nav" aria-label="主导航"><button v-for="item in navigation" :key="item.key" class="nav-link" :class="{active:activeEntry(route,workMode)===item.key}" :aria-current="activeEntry(route,workMode)===item.key?'page':undefined" :title="item.hint" @click="openHash(item.hash,workMode)"><AppIcon :name="item.icon"/><span>{{item.label}}</span></button></nav>
  <div class="workspace-project"><label for="current-project">当前项目</label><select id="current-project" :value="platformProject" @change="changeProject"><option v-for="p in projects" :key="p.id" :value="p.id">{{p.name}}</option></select><p v-if="projectError" role="alert">{{projectError}}<button @click="refreshProjects">重试</button></p><small>本机所有者 · 工作模式切换不改变权限</small></div>
 </aside>
 <button v-if="store.sidebar" class="vue-nav-backdrop" aria-label="关闭导航" @click="store.sidebar=false"/>
 <div class="shell"><header class="topbar"><div class="topbar-left"><button class="icon-button menu-toggle" aria-label="打开导航" :aria-expanded="store.sidebar" aria-controls="sidebar" @click="store.sidebar=!store.sidebar">☰</button><a class="topbar-brand" href="#/map/map"><span>时空智能</span><b>{{modeInfo.name}}</b><small>地图 · 数据 · 分析</small></a><span class="breadcrumb">工作空间 <span>/</span> <b>{{currentTitle}}</b></span></div><AnalysisComposer v-if="runtime && store.ready" :runtime="runtime"/><div class="topbar-right"><button class="showcase-trigger" @click="importData">导入数据</button><button class="command-trigger" aria-label="查找功能" @click="store.overlay='command'">⌕ <span>查找功能</span><kbd>⌘ K</kbd></button><span class="environment" :title="preview?'改版验证：新数据与任务独立保存，原平台成果仅供展示':'本地工作空间'"><i/>{{preview?'改版预览':'本地工作空间'}}</span><button class="icon-button" aria-label="使用指南" @click="store.overlay='guide'">?</button><span class="topbar-divider"/><span class="avatar small-avatar" title="本机所有者">本</span></div></header>
 <main id="main" tabindex="-1"><section v-if="!store.ready" class="initial-loading"><span v-if="store.loading" class="spinner"/><h2>{{store.error?'工作空间暂未连接':'正在打开工作台'}}</h2><p>{{store.error||'加载数据目录、任务与应用配置…'}}</p><button v-if="store.error" class="btn primary" @click="reconnect">重新连接</button></section><template v-else><div v-if="store.error" class="workspace-refresh-error" role="alert">{{store.error}}；已有内容保留。<button class="btn" @click="reconnect">重新连接</button></div><div v-if="legacyPage" class="legacy-context-bar"><button @click="openHash(store.view==='data'?'#/platform/assets':store.tab==='history'?'#/platform/results':'#/platform/apps',store.view==='data'?'produce':'use')">返回{{store.view==='data'?'数据资源':store.tab==='history'?'我的成果':'应用中心'}}</button><span>本地参考项目 · {{store.view==='data'?'影像与来源目录':store.tab==='operations'?'农业业务专题':store.tab==='history'?'已有专题任务与成果':'专题分析工具'}}；来源和时段以资料说明为准</span></div><details v-if="store.view!=='data' && store.issues.length" class="workspace-resource-issues"><summary>{{store.issues.length}}类资源暂未更新 · 查看与重试</summary><ResourceNotice v-for="key in store.issues" :key="key" :resource="key"/></details><section v-if="legacyPage && platformProject!=='local'" class="vue-form"><h2>此专题属于本地参考项目</h2><p>切换项目后再查看已有专题资料，当前项目的数据不会混入。</p><button class="btn primary" @click="ensureLocalProject">切换到本地工作项目</button></section><IndustryShowcase v-else-if="store.view==='showcase'" @open-atlas="openAtlas" @start-scenario="startScenario" @reuse-template="reuseTemplate" @map="navigate('map','map')" @import="importData"/><DataWorkspace v-else-if="store.view==='data' && runtime" :runtime="runtime"/><VectorAnalysis v-else-if="store.view==='vector'" @show="showAnalysis"/><IntegrationsView v-else-if="store.view==='integrations'" @data="navigate('data')"/><PlatformWorkspace v-else-if="store.view==='platform'" @map="platformMap" @legacy="openLegacy" @atlas="openAtlas" @industry-scenario="startScenario" @reuse-template="reuseTemplate" @import-data="importData"/><EngineWorkspace v-else-if="runtime" :view="store.view" :runtime="runtime"/></template></main>
 <footer><span><i class="status-dot"/><span id="service-status">{{store.error?'服务暂未连接':store.ready?'本地服务运行正常':'本地服务连接中'}}</span><span class="footer-dot">·</span>来源与适用范围见成果说明</span><span>时空智能工作台 <b>2026</b></span></footer></div>
 <div id="toast" class="toast" :class="{show:!!store.notice}" role="status" aria-live="polite">{{store.notice}}</div>
 <WorkspaceDialog @navigate="navigate" @uploaded="uploaded" @table-saved="tableSaved" @action="action" @platform-map="platformMap" @open-asset="openAsset" @open-route="openHash"/>
</template>
