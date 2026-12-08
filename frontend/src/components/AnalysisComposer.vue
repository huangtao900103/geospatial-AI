<script setup lang="ts">
import { computed, nextTick, ref, watch, onMounted, onBeforeUnmount } from 'vue'
import type { WorkspaceRuntime } from '../adapters/runtime'
import { useWorkspaceStore } from '../stores/workspace'
import AssistantPanel from './AssistantPanel.vue'
import '../styles/analysis-composer.css'
import { platformApi,platformContext,pendingProposal,platformProject,type RecordItem } from '../services/platform'
import { workMode,setWorkMode,canLeaveWorkspace,approveNavigation,modeForRoute } from '../services/experience'
import { assistantModes,assistantContextSignature,createAssistantSession,permittedAssistantRoute,type AssistantMode } from '../services/assistant'
const props = defineProps<{ runtime: WorkspaceRuntime }>()
const store=useWorkspaceStore(),input=ref<HTMLTextAreaElement>(),settings=ref<HTMLDetailsElement>(),assets=ref<RecordItem[]>([])
const assistant=createAssistantSession(),{open,mode,busy,error,statusError,turns,conversations,conversationId,pendingQuestion,status,loadingHistory,switchingConversation,taskStates,executing}=assistant
let assetVersion=0,pollTimer:ReturnType<typeof setInterval>|undefined
async function refreshAssets(){const seq=++assetVersion;try{const data=await platformApi<RecordItem[]>('/assets');if(seq===assetVersion)assets.value=data.filter(a=>!a.archived)}catch{if(seq===assetVersion)assets.value=[]}}
const selectedName=computed(()=>platformContext.value.scene_id?'流程：'+(platformContext.value.scene_name||'当前流程'):platformContext.value.asset_name||assets.value.find(a=>a.id===platformContext.value.asset_id)?.name||'')
const placeholder=computed(()=>mode.value==='general'?'向AI提问，了解概念、方法或业务问题':mode.value==='production'||workMode.value==='produce'?'描述目标，让AI组织数据与生产流程':'用一句话提问、分析数据或组织生产')
function clearContext(){platformContext.value={};store.promptContext={};props.runtime.invalidateAnalysisPlan();pendingProposal.value=null;error.value=''}
const datasetId=computed({get:()=>String(platformContext.value.asset_id||''),set:(value:string)=>{const a=assets.value.find(a=>a.id===value);platformContext.value={asset_id:value||undefined,asset_name:a?.name};store.promptContext={...store.promptContext,dataset_id:undefined};props.runtime.invalidateAnalysisPlan();pendingProposal.value=null;error.value=''}})
const scope=computed(()=>{const bbox=store.promptContext.bbox;if(Array.isArray(bbox)&&bbox.length===4){if(store.area?.bbox?.every((v,i)=>v===bbox[i]))return store.area.name;return bbox.map(v=>Number(v).toFixed(3)).join(', ')}return store.area?.name||'未指定范围'})
function changed(){props.runtime.invalidateAnalysisPlan();pendingProposal.value=null;error.value=''}
function currentContext(){const raw={...store.promptContext,...platformContext.value};return Object.fromEntries(['asset_id','scene_id','scene_revision','result_id','bbox','dataset_id','observation_id','source_type','source_task_id','reference_execution_id','reference_question_id','atlas_product_sha256','soil_ndvi','vegetation_ndvi','field','threshold','processing_algorithm','index_id','scene_limit','cloud','direction','min_patch_pixels','periods','period','region','clarification_of','source_id','cropland_product'].filter(key=>raw[key]!==undefined).map(key=>[key,raw[key]]))}
async function prepare(value?:string){
 const question=(typeof value==='string'?value:store.promptDraft).trim();if(busy.value||switchingConversation.value||!question)return
 const explanation=/^(?:请|请你|帮我)?\s*(?:解释|介绍|什么是|如何理解|为什么|怎么理解)/.test(question)
 if(platformContext.value.scene_dirty&&mode.value!=='general'&&!explanation){error.value='请先保存流程中的步骤修改，再用AI调整或运行。知识问答可切换到“通用问答”。';open.value=true;return}
 if(settings.value)settings.value.open=false
 store.promptDraft=question
 const context=currentContext(),signature=assistantContextSignature(context)
 await assistant.send(question,context,()=>assistantContextSignature(currentContext())===signature)
}
function keyboard(event:KeyboardEvent){if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();void prepare()}}
async function openProposal(turn:RecordItem){
 if(!turn.proposal||!contextMatches(turn))return
 if(!canLeaveWorkspace())return
 setWorkMode('produce');const hash='#/platform/scenes';approveNavigation(hash);store.view='platform';location.hash=hash
 await nextTick();pendingProposal.value=turn.proposal;open.value=false
}
function contextMatches(turn:RecordItem){const original=turn.context_snapshot||turn.context||turn.proposal?.context||turn.professional_plan?.original_context;turn.context_changed=!!original&&assistantContextSignature(original)!==assistantContextSignature(currentContext());if(turn.context_changed)error.value='分析条件已变化，请按当前数据和范围重新生成方案。';return !turn.context_changed}
function executeProfessional(turn:RecordItem){if(contextMatches(turn))void assistant.executeProfessional(turn)}
function navigate(hash:string){
 if(!permittedAssistantRoute(hash)){error.value='此操作入口未登记，请从主导航继续。';return}
 if(platformProject.value!=='local'&&/^#\/(?:data|production|area|vector|map\/(?:chat|history|operations|applications))/.test(hash)){error.value='此工具属于本地参考项目，请先在左下角切换项目。';return}
 if(!canLeaveWorkspace())return
 setWorkMode(modeForRoute(hash));approveNavigation(hash);location.hash=hash;open.value=false
}
async function mapResult(task:RecordItem){if(!canLeaveWorkspace())return;try{await props.runtime.showAssistantResult({...task,id:String(task.id)});open.value=false}catch(e){error.value=e instanceof Error?e.message:'成果暂未上图'}}
function retry(turn:RecordItem){if(turn.mode==='general'||turn.mode==='production'||turn.mode==='auto')mode.value=turn.mode;void prepare(turn.question)}
function externalOpen(event:Event){const detail=(event as CustomEvent).detail||{};if(['auto','general','production'].includes(detail.mode))mode.value=detail.mode;if(typeof detail.question==='string')store.promptDraft=detail.question;if(detail.context&&typeof detail.context==='object'){store.promptContext={...store.promptContext,...detail.context};if(detail.context.asset_id||detail.context.scene_id)platformContext.value={...platformContext.value,...detail.context}}void assistant.show();if(detail.submit===true)void prepare();else void nextTick(()=>input.value?.focus())}
watch(platformProject,()=>{assistant.reset();store.promptContext={};store.promptDraft='';assets.value=[];void refreshAssets();void assistant.refreshStatus()})
watch(()=>JSON.stringify([platformContext.value.asset_id,platformContext.value.scene_id,platformContext.value.scene_revision]),()=>{pendingProposal.value=null})
watch(()=>platformContext.value.scene_dirty,dirty=>{if(dirty)pendingProposal.value=null})
watch(()=>[assistantContextSignature(currentContext()),turns.value.map(turn=>turn.id).join(',')],()=>{const actual=assistantContextSignature(currentContext());for(const turn of turns.value){const original=turn.context_snapshot||turn.context||turn.proposal?.context||turn.professional_plan?.original_context;if(original)turn.context_changed=assistantContextSignature(original)!==actual}})
watch(()=>store.promptFocus,async()=>{await nextTick();input.value?.focus()})
watch(()=>store.area,area=>{const context={...store.promptContext};if(area?.bbox)context.bbox=[...area.bbox];else delete context.bbox;store.promptContext=context;props.runtime.invalidateAnalysisPlan()},{deep:true})
onMounted(()=>{void refreshAssets();void assistant.refreshStatus();window.addEventListener('platform-assistant-open',externalOpen);pollTimer=setInterval(()=>{if(open.value)void assistant.pollTasks()},3000)})
onBeforeUnmount(()=>{++assetVersion;if(pollTimer)clearInterval(pollTimer);window.removeEventListener('platform-assistant-open',externalOpen);assistant.dispose()})
</script>
<template>
 <section class="analysis-composer" aria-label="对话分析入口">
  <span class="analysis-spark" aria-hidden="true">✦</span>
  <label class="sr-only" for="ai-entry-mode">AI处理方式</label><select id="ai-entry-mode" v-model="mode" class="ai-mode-select" :disabled="busy" title="选择问答或生产方式"><option v-for="item in assistantModes" :key="item.id" :value="item.id">{{item.name}}</option></select>
  <div class="analysis-composer-main"><label class="sr-only" for="analysis-demand">描述分析需求</label><textarea id="analysis-demand" ref="input" v-model="store.promptDraft" rows="1" maxlength="2000" :placeholder="placeholder" @input="changed" @keydown="keyboard"/></div>
  <div v-if="selectedName" class="analysis-context-chip" :title="selectedName"><span>{{selectedName}}</span><button aria-label="清除分析对象" @click="clearContext">×</button></div>
  <details ref="settings" class="analysis-options"><summary :title="`分析条件 · ${datasetId?'已选数据':'自动选择数据'} · ${scope}`">条件<span v-if="datasetId||store.area||store.promptContext.bbox" class="analysis-condition-dot" aria-label="已指定分析条件"/></summary><div class="analysis-composer-context"><strong>分析条件</strong><span v-if="selectedName" class="context-name">当前对象：{{selectedName}}</span><label>分析数据<select v-model="datasetId" aria-label="对话分析数据" @focus="refreshAssets"><option value="">按需求选择数据</option><option v-for="d in assets" :key="d.id" :value="d.id">{{d.name}}</option></select></label><span class="analysis-area" :title="scope">范围：{{scope}}</span><button type="button" @click="store.overlay='upload';settings&&(settings.open=false)">导入数据</button><button v-if="selectedName" type="button" @click="clearContext">清除当前分析对象</button><span class="analysis-planning-note">问答直接回复；生产任务核对后运行</span></div></details>
  <button type="button" class="analysis-prepare" aria-label="发送AI请求" :disabled="busy||switchingConversation||!store.promptDraft.trim()" @click="prepare()">{{busy?'处理中…':'发送'}}</button>
  <button type="button" class="ai-open-conversation" aria-label="打开AI对话" :aria-expanded="open" title="对话与执行记录" @click="assistant.show()">◫</button>
 </section>
 <AssistantPanel :open="open" :mode="mode" :busy="busy" :turns="turns" :conversations="conversations" :conversation-id="conversationId" :pending-question="pendingQuestion" :status="status" :status-error="statusError" :error="error" :loading-history="loadingHistory" :switching-conversation="switchingConversation" :task-states="taskStates" :executing="executing" :context-name="selectedName" :scope="scope" @close="open=false" @mode="mode=$event as AssistantMode" @send="prepare" @new="assistant.newConversation" @conversation="assistant.selectConversation" @refresh="assistant.show" @stop="assistant.stop" @proposal="openProposal" @execute="executeProfessional" @cancel-task="assistant.cancelTask" @map="mapResult" @navigate="navigate" @retry="retry"/>
</template>
