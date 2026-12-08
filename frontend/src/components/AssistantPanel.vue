<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { assistantModes, routeNames, safeAssistantLink, taskRunning, turnStatusNames, type AssistantMode } from '../services/assistant'
import type { RecordItem } from '../services/platform'
import '../styles/assistant-panel.css'
const props=defineProps<{open:boolean;mode:AssistantMode;busy:boolean;turns:RecordItem[];conversations:RecordItem[];conversationId:string;pendingQuestion:string;status:RecordItem|null;statusError:string;error:string;loadingHistory:boolean;switchingConversation:boolean;taskStates:Record<string,RecordItem>;executing:string[];contextName:string;scope:string}>()
const emit=defineEmits<{close:[];mode:[mode:AssistantMode];send:[question:string];new:[];conversation:[id:string];refresh:[];stop:[];proposal:[turn:RecordItem];execute:[turn:RecordItem];cancelTask:[turnId:string];map:[task:RecordItem];navigate:[hash:string];retry:[turn:RecordItem]}>()
const followup=ref(''),feed=ref<HTMLElement>(),replyInput=ref<HTMLTextAreaElement>(),history=ref<HTMLDetailsElement>()
const suggestions=[{text:'解释 NDVI 与作物长势的关系',tag:'知识问答',mode:'general'},{text:'当前项目有哪些数据？',tag:'平台查询',mode:'auto'},{text:'将所选数据缓冲500米后合并统计',tag:'流程编排',mode:'production'},{text:'对所选影像计算NDVI，红光第3波段、近红外第4波段',tag:'遥感生产',mode:'production'}] as const
const modelLabel=computed(()=>{const m=props.status?.model;if(!m)return props.statusError?'状态待更新':'连接服务中';if(!m.enabled)return '通用模型未启用';if(m.inference_verified)return '通用模型已验证';if(m.available)return '模型已配置 · 推理待验证';return '通用模型暂不可用'})
const busyIds=computed(()=>new Set(props.executing))
const providerLabel=(p:string)=>({model:'模型规划',rule:'规则规划',codex_cli:'通用大模型',openai_compatible:'通用大模型',registered_tools:'专业工具',local:'本地服务',platform:'项目数据',unavailable:'服务未完成'}[p]||p||'平台助理')
const taskLabel=(s:string)=>({queued:'排队中',planning:'准备中',processing:'生产中',running:'运行中',answered:'已完成',needs_data:'待补充数据',unsupported:'能力暂不支持',failed:'执行失败',cancelling:'取消中',cancelled:'已取消'}[s]||s)
const taskFor=(turn:RecordItem)=>props.taskStates[turn.id]||turn.professional_task
function send(){if(!followup.value.trim()||props.busy||props.switchingConversation)return;const question=followup.value.trim();followup.value='';emit('send',question)}
function suggest(item:typeof suggestions[number]){emit('mode',item.mode);followup.value=item.text;void nextTick(()=>replyInput.value?.focus())}
function selectConversation(id:string){if(history.value)history.value.open=false;emit('conversation',id)}
function keydown(event:KeyboardEvent){if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing){event.preventDefault();send()}}
function dateText(value:string){if(!value)return '';return new Date(value).toLocaleDateString('zh-CN',{month:'2-digit',day:'2-digit',timeZone:'Asia/Shanghai'})}
const scrollToEnd=()=>void nextTick(()=>{if(feed.value)feed.value.scrollTop=props.turns.length||props.pendingQuestion?feed.value.scrollHeight:0})
watch(()=>[props.turns.length,props.pendingQuestion,props.busy,Object.values(props.taskStates).map(t=>t.status).join(',')],scrollToEnd)
watch(()=>props.open,open=>{if(open)void nextTick(()=>{scrollToEnd();replyInput.value?.focus()})})
watch(()=>props.conversationId,()=>{followup.value='';scrollToEnd()})
</script>
<template>
 <Teleport to="body"><aside v-if="open" class="ai-workbench" aria-label="AI工作助手" @keydown.esc.stop="emit('close')">
  <header class="ai-panel-header">
   <div class="ai-panel-identity"><span class="ai-orbit" aria-hidden="true">✦</span><div><h2>时空智能助手</h2><span>理解问题 · 调用能力 · 交付结果</span></div></div>
   <button class="ai-icon-button" type="button" aria-label="收起AI助手" title="收起后任务继续执行" @click="emit('close')">×</button>
  </header>
  <div class="ai-panel-utilities">
   <div class="ai-model-state" :class="{'is-ready':status?.model?.inference_verified}"><i/>{{modelLabel}}</div>
   <button class="ai-link-button" :disabled="busy||!!executing.length" @click="emit('new')">＋ 新对话</button>
   <details ref="history" class="ai-history"><summary>最近对话</summary><div class="ai-history-menu"><div class="ai-history-heading"><b>当前项目</b><button :disabled="loadingHistory" @click="emit('refresh')">{{loadingHistory?'读取中…':'刷新'}}</button></div><button v-for="item in conversations.slice(0,12)" :key="item.id" :class="{active:item.id===conversationId}" :disabled="busy||!!executing.length" @click="selectConversation(item.id)"><span>{{item.title}}</span><small>{{dateText(item.updated_at)}} · {{item.turn_count}}轮</small></button><p v-if="!conversations.length">暂无已保存对话</p></div></details>
  </div>
  <div v-if="contextName||scope!=='未指定范围'" class="ai-active-context"><span v-if="contextName">◈ {{contextName}}</span><span v-if="scope!=='未指定范围'" :title="scope">⌖ {{scope}}</span></div>
  <div ref="feed" class="ai-conversation-feed" aria-live="polite" aria-relevant="additions text">
   <p v-if="switchingConversation" class="ai-inline-notice" role="status">正在打开所选对话…</p>
   <section v-if="!turns.length&&!pendingQuestion" class="ai-welcome">
    <div class="ai-welcome-mark" aria-hidden="true"><svg viewBox="0 0 64 64"><ellipse cx="32" cy="32" rx="27" ry="11" transform="rotate(-35 32 32)"/><ellipse cx="32" cy="32" rx="27" ry="11" transform="rotate(35 32 32)"/><circle cx="32" cy="32" r="5"/><circle cx="53" cy="17" r="3"/></svg></div>
    <span class="ai-eyebrow">从一个问题开始</span><h3>想了解什么，<br>或完成哪项分析？</h3><p>知识问题由通用模型回答；数据分析交给已接入的生产能力。涉及计算时，先核对方案再运行。</p>
    <div class="ai-suggestion-grid"><button v-for="item in suggestions" :key="item.tag" @click="suggest(item)"><span>{{item.tag}} <b>↗</b></span><strong>{{item.text}}</strong></button></div>
    <p class="ai-small-note">示例参数需按实际数据调整；未接入的能力会明确提示。</p>
   </section>
   <article v-for="turn in turns" :key="turn.id" class="ai-turn">
    <div class="ai-user-message"><span>你</span><p>{{turn.question}}</p></div>
    <div class="ai-assistant-message">
     <div class="ai-response-meta"><span class="ai-route-badge">{{routeNames[turn.route]||'智能助理'}}</span><small>{{providerLabel(turn.provider)}}</small><span class="ai-response-status" :class="{'is-error':(taskFor(turn)?.status||turn.status)==='failed'}">{{taskFor(turn)?taskLabel(taskFor(turn).status):turnStatusNames[turn.status]||turn.status}}</span></div>
     <p class="ai-answer-text">{{turn.answer}}</p>
     <details v-if="turn.steps?.length" class="ai-execution-trace"><summary>{{turn.steps.length}}个处理环节 <span>查看执行依据</span></summary><ol><li v-for="(step,i) in turn.steps" :key="i" :class="step.status"><span class="ai-step-symbol">{{step.status==='done'?'✓':step.status==='failed'?'!':'·'}}</span><div><b>{{step.name}}</b><p v-if="step.detail">{{step.detail}}</p></div></li></ol></details>
     <p v-if="turn.context_changed&&(turn.proposal||turn.professional_plan)" class="ai-inline-notice">分析条件已变化，此方案不再直接执行。请按当前条件重新提问。</p>
     <section v-if="turn.proposal" class="ai-plan-card"><div class="ai-card-heading"><span>流程草案</span><b>{{turn.proposal.draft?.name||'待核对的流程'}}</b></div><ol class="ai-node-track"><li v-for="node in turn.proposal.draft?.nodes||[]" :key="node.id"><i>{{node.atom}}</i><span>{{node.name||({A01:'读取数据',A02:'属性关联',A03:'预处理',A04:'选区裁剪',A05:'距离缓冲',A06:'合并去重',A07:'空间叠加',A08:'分区统计',A09:'时期对比',A10:'规则判断',A11:'方案比较',A12:'成果整理',A13:'光谱指数'} as Record<string,string>)[node.atom]||node.atom}}</span></li></ol><ul v-if="turn.proposal.gaps?.length" class="ai-gaps"><li v-for="gap in turn.proposal.gaps" :key="gap">{{gap}}</li></ul><button class="ai-primary-button" :disabled="turn.context_changed||busy" @click="emit('proposal',turn)">打开流程草案 <span>↗</span></button><small>核对输入、步骤和参数后，再保存或运行。</small></section>
     <section v-if="turn.professional_plan" class="ai-plan-card"><div class="ai-card-heading"><span>遥感生产方案</span><b>{{turn.professional_plan.title}}</b></div><p>{{turn.professional_plan.summary}}</p><ol class="ai-professional-steps"><li v-for="step in turn.professional_plan.steps||[]" :key="step.id"><b>{{step.name}}</b><span>{{step.description}}</span></li></ol><div v-if="turn.professional_plan.missing_fields?.length||turn.professional_plan.blocking_gaps?.length" class="ai-inline-notice"><b>还需补充</b><ul><li v-for="field in turn.professional_plan.missing_fields||[]" :key="field">{{field}}</li><li v-for="gap in turn.professional_plan.blocking_gaps||[]" :key="gap">{{gap}}</li></ul></div><details v-if="turn.professional_plan.limitations?.length" class="ai-plan-limitations"><summary>数据与适用范围</summary><p v-for="line in turn.professional_plan.limitations" :key="line">{{line}}</p></details><button v-if="turn.professional_plan.executable&&!taskFor(turn)" class="ai-primary-button" :disabled="turn.context_changed||busyIds.has(turn.id)||busy" @click="emit('execute',turn)">{{busyIds.has(turn.id)?'正在提交…':turn.professional_plan.read_only?'确认查看':'确认运行'}}</button></section>
     <section v-if="taskFor(turn)" class="ai-task-card"><div class="ai-task-heading"><b>{{taskLabel(taskFor(turn).status)}}</b><span v-if="typeof taskFor(turn).progress==='number'">{{Math.round(taskFor(turn).progress)}}%</span></div><p>{{taskFor(turn).message||taskFor(turn).answer?.summary||'服务端保留任务与结果，离开页面不影响执行。'}}</p><progress v-if="taskRunning(taskFor(turn))" :value="typeof taskFor(turn).progress==='number'?taskFor(turn).progress:undefined" max="100"/><div v-if="taskFor(turn).answer?.metrics?.length" class="ai-result-metrics"><div v-for="(metric,i) in taskFor(turn).answer.metrics" :key="i"><span>{{metric.label||metric.name}}</span><b>{{metric.value??'—'}} <small>{{metric.unit}}</small></b></div></div><div class="ai-task-actions"><button v-if="taskRunning(taskFor(turn))" class="ai-secondary-button" :disabled="busyIds.has(turn.id)" @click="emit('cancelTask',turn.id)">取消任务</button><button v-if="taskFor(turn).answer?.result_ref&&taskFor(turn).answer?.map_effect!=='none'" class="ai-primary-button" @click="emit('map',taskFor(turn))">在地图查看</button><template v-for="(download,i) in taskFor(turn).answer?.downloads||[]" :key="i"><a v-if="safeAssistantLink(download.url)" :href="safeAssistantLink(download.url)" download class="ai-secondary-button">{{download.label||'下载成果'}}</a></template></div></section>
     <div v-if="turn.actions?.length||turn.status==='failed'||turn.status==='cancelled'" class="ai-response-actions"><button v-for="(action,i) in turn.actions||[]" :key="i" class="ai-secondary-button" @click="emit('navigate',action.hash)">{{action.label}}</button><button v-if="turn.status==='failed'||turn.status==='cancelled'" class="ai-secondary-button" :disabled="busy" @click="emit('retry',turn)">重新提问</button></div>
     <small v-if="turn.usage?.total_tokens!=null" class="ai-usage-note">本次调用 {{turn.usage.total_tokens.toLocaleString('zh-CN')}} Token</small>
    </div>
   </article>
   <article v-if="pendingQuestion" class="ai-turn"><div class="ai-user-message"><span>你</span><p>{{pendingQuestion}}</p></div><div class="ai-thinking" role="status"><span class="ai-thinking-dot"/><div><b>正在处理</b><p>识别需求并调用对应服务，尚未提交生产任务。</p></div></div></article>
   <p v-if="error" class="ai-panel-error" role="alert">{{error}}</p>
   <p v-if="statusError" class="ai-small-note">{{statusError}} <button class="ai-link-button" @click="emit('refresh')">重试连接</button></p>
  </div>
  <footer class="ai-panel-composer"><div class="ai-followup-controls"><label class="sr-only" for="ai-panel-mode">回答方式</label><select id="ai-panel-mode" :value="mode" :disabled="busy" @change="emit('mode',($event.target as HTMLSelectElement).value as AssistantMode)"><option v-for="item in assistantModes" :key="item.id" :value="item.id">{{item.name}}</option></select><span>{{mode==='auto'?'按问题自动选择能力':mode==='general'?'只回答问题，不运行任务':'生成可核对的生产方案'}}</span></div><label class="sr-only" for="ai-followup">继续提问</label><textarea id="ai-followup" ref="replyInput" v-model="followup" rows="2" maxlength="2000" placeholder="继续提问，或补充数据、范围与参数…" @keydown="keydown"/><div class="ai-followup-bottom"><span>Enter 发送 · Shift + Enter 换行</span><button v-if="busy" class="ai-secondary-button" @click="emit('stop')">停止生成</button><button v-else class="ai-primary-button" :disabled="!followup.trim()||switchingConversation" @click="send">发送 <span>↑</span></button></div></footer>
 </aside><button v-else class="ai-assistant-reopen" type="button" aria-label="打开AI助手" title="问答、流程与生产助手" @click="emit('refresh')">✦ <span>AI 助手</span><i v-if="busy"/></button></Teleport>
</template>
