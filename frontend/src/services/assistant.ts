import { ref } from 'vue'
import { platformApi, platformProject, requestId, type RecordItem } from './platform'

export type AssistantMode = 'auto' | 'general' | 'production'
export const assistantModes = [{id:'auto',name:'自动'}, {id:'general',name:'通用问答'}, {id:'production',name:'专业生产'}] as const
export const routeNames:Record<string,string>={general:'通用问答',workflow:'流程编排',remote_sensing:'遥感生产',platform:'平台操作'}
export const turnStatusNames:Record<string,string>={answered:'已回答',awaiting_confirmation:'待确认',needs_input:'待补充',failed:'未完成',cancelled:'已停止'}
export function assistantContextSignature(context:RecordItem){return JSON.stringify(Object.fromEntries(Object.entries(context).filter(([,value])=>value!==undefined).sort(([a],[b])=>a.localeCompare(b))))}
const activeTaskStates=new Set(['queued','planning','processing','running','waiting_review'])
export function taskRunning(task:RecordItem|undefined){return !!task&&activeTaskStates.has(task.status)}
export function safeAssistantLink(value:unknown):string|undefined {
 if(typeof value!=='string'||!value.startsWith('/api/')||value.startsWith('//')||/[\\\r\n]/.test(value))return
 try { const url=new URL(value,'http://local.invalid');if(url.origin!=='http://local.invalid'||url.username||url.password)return;return url.pathname+url.search }catch{return}
}
export function permittedAssistantRoute(value:unknown):value is string {
 return typeof value==='string'&&/^#\/(?:platform\/(?:overview|assets|scenes|apps|tasks|results|schedules|capabilities|reviews|usage|settings)|map\/(?:map|applications|history|chat|operations)|integrations|data|production|area|vector)$/.test(value)
}

/** One visible conversation; server history remains the source of truth. */
export function createAssistantSession(){
 const open=ref(false),mode=ref<AssistantMode>('auto'),busy=ref(false),error=ref(''),statusError=ref('')
 const turns=ref<RecordItem[]>([]),conversations=ref<RecordItem[]>([]),conversationId=ref(''),status=ref<RecordItem|null>(null)
 const pendingQuestion=ref(''),loadingHistory=ref(false),switchingConversation=ref(false),taskStates=ref<Record<string,RecordItem>>({}),executing=ref<string[]>([])
 let epoch=0,historySequence=0,conversationSequence=0,statusSequence=0,polling=false,disposed=false
 let active:{id:string;project:string;controller:AbortController;cancelled:boolean}|undefined
 const same=(project:string,version:number)=>!disposed&&project===platformProject.value&&version===epoch
 async function refreshStatus(){const project=platformProject.value,version=epoch,seq=++statusSequence;try{const value=await platformApi('/assistant/status',undefined,undefined,project);if(same(project,version)&&seq===statusSequence){status.value=value;statusError.value=''}}catch(e){if(same(project,version)&&seq===statusSequence)statusError.value=e instanceof Error?e.message:'助理状态暂未更新'}}
 async function refreshHistory(){const project=platformProject.value,version=epoch,seq=++historySequence;loadingHistory.value=true;try{const value=await platformApi<RecordItem[]>('/assistant/conversations',undefined,undefined,project);if(same(project,version)&&seq===historySequence)conversations.value=Array.isArray(value)?value:[]}catch(e){if(same(project,version)&&seq===historySequence)error.value=e instanceof Error?e.message:'会话记录暂未读取'}finally{if(same(project,version)&&seq===historySequence)loadingHistory.value=false}}
 async function show(){open.value=true;await Promise.all([refreshStatus(),refreshHistory()])}
 function newConversation(){if(busy.value||executing.value.length)return;conversationId.value='';turns.value=[];taskStates.value={};pendingQuestion.value='';error.value='';loadingHistory.value=false;switchingConversation.value=false;++historySequence;++conversationSequence}
 async function selectConversation(id:string){
  if(busy.value||executing.value.length)return
  const project=platformProject.value,version=epoch,seq=++conversationSequence;switchingConversation.value=true;error.value=''
  try{const value=await platformApi('/assistant/conversations/'+encodeURIComponent(id),undefined,undefined,project);if(!same(project,version)||seq!==conversationSequence)return;conversationId.value=value.id;turns.value=Array.isArray(value.turns)?value.turns:[];taskStates.value={};for(const turn of turns.value){if(turn.professional_task?.id)taskStates.value[turn.id]=turn.professional_task}void pollTasks()}
  catch(e){if(same(project,version)&&seq===conversationSequence)error.value=e instanceof Error?e.message:'会话暂未打开'}finally{if(same(project,version)&&seq===conversationSequence){switchingConversation.value=false}}
 }
 async function send(question:string,context:RecordItem={},contextStillCurrent:()=>boolean=()=>true){
  if(busy.value||!question.trim())return
  if(switchingConversation.value){error.value='正在打开所选对话，请稍候再发送。';return}
  const project=platformProject.value,version=epoch,id=requestId(),controller=new AbortController(),request={id,project,controller,cancelled:false}
  active=request;busy.value=true;open.value=true;pendingQuestion.value=question.trim();error.value=''
  const selectedMode=mode.value,contextSnapshot=JSON.parse(JSON.stringify(context))
  try{
   const turn=await platformApi('/assistant/messages',{question:question.trim(),mode:selectedMode,conversation_id:conversationId.value||undefined,context:contextSnapshot,request_id:id},controller.signal,project)
   if(!same(project,version)||active!==request||request.cancelled)return
   if(turn.project_id&&turn.project_id!==project)throw Error('回复所属项目不一致，请刷新会话')
   conversationId.value=turn.conversation_id||conversationId.value
   turns.value=[...turns.value,{...turn,mode:selectedMode,context_snapshot:contextSnapshot,context_changed:!contextStillCurrent()}]
   if(turn.professional_task?.id)taskStates.value[turn.id]=turn.professional_task
   void refreshHistory();void refreshStatus()
  }catch(e){
   if(!same(project,version)||active!==request||request.cancelled)return
   turns.value=[...turns.value,{id:'local-'+id,request_id:id,project_id:project,question:question.trim(),answer:e instanceof Error?e.message:'请求未完成，请重试',route:selectedMode==='general'?'general':'platform',provider:'unavailable',status:'failed',steps:[],actions:[],context_snapshot:context}]
  }finally{if(same(project,version)&&active===request){busy.value=false;pendingQuestion.value='';active=undefined}}
 }
 async function stop(){
  const request=active;if(!request)return
  const version=epoch;request.cancelled=true
  try{await platformApi('/assistant/requests/'+encodeURIComponent(request.id)+'/cancel',{},undefined,request.project)}catch(e){if(same(request.project,version))error.value=e instanceof Error?e.message:'停止请求暂未确认'}
  finally{request.controller.abort();if(same(request.project,version)&&active===request){turns.value=[...turns.value,{id:'local-'+request.id,request_id:request.id,question:pendingQuestion.value,answer:'已停止等待本次回复。可在最近对话中核对服务端最终状态。',status:'cancelled',route:'platform',provider:'local',steps:[],actions:[]}];busy.value=false;pendingQuestion.value='';active=undefined;void refreshHistory()}}
 }
 async function executeProfessional(turn:RecordItem){
  const plan=turn.professional_plan;if(!plan?.executable||turn.context_changed||executing.value.includes(turn.id))return
  const project=platformProject.value,version=epoch;executing.value=[...executing.value,turn.id];error.value=''
  try{const task=await platformApi('/assistant/plans/'+encodeURIComponent(plan.id)+'/execute',{confirmed:true,plan_hash:plan.plan_hash},undefined,project);if(!same(project,version))return;taskStates.value={...taskStates.value,[turn.id]:task};turn.professional_task=task;void refreshHistory()}
  catch(e){if(same(project,version))error.value=e instanceof Error?e.message:'任务尚未提交'}finally{if(same(project,version))executing.value=executing.value.filter(id=>id!==turn.id)}
 }
 async function pollTasks(){
  if(polling||disposed)return
  const project=platformProject.value,version=epoch,entries=Object.entries(taskStates.value).filter(([,task])=>taskRunning(task));if(!entries.length)return
  polling=true
  try{await Promise.all(entries.map(async([turnId,task])=>{try{const value=await platformApi('/assistant/tasks/'+encodeURIComponent(task.id),undefined,undefined,project);if(same(project,version)&&taskStates.value[turnId]?.id===task.id)taskStates.value={...taskStates.value,[turnId]:value}}catch(e){if(same(project,version))error.value='任务状态暂未更新：'+(e instanceof Error?e.message:'请重试')}}))}finally{polling=false}
 }
 async function cancelTask(turnId:string){const task=taskStates.value[turnId];if(!taskRunning(task)||executing.value.includes(turnId))return;const project=platformProject.value,version=epoch;executing.value=[...executing.value,turnId];try{const value=await platformApi('/assistant/tasks/'+encodeURIComponent(task.id)+'/cancel',{},undefined,project);if(same(project,version))taskStates.value={...taskStates.value,[turnId]:value}}catch(e){if(same(project,version))error.value=e instanceof Error?e.message:'取消未确认'}finally{if(same(project,version))executing.value=executing.value.filter(id=>id!==turnId)}}
 function reset(){const request=active;++epoch;++historySequence;++conversationSequence;++statusSequence;active=undefined;if(request){request.cancelled=true;request.controller.abort();void platformApi('/assistant/requests/'+encodeURIComponent(request.id)+'/cancel',{},undefined,request.project).catch(()=>{})}turns.value=[];conversations.value=[];conversationId.value='';status.value=null;taskStates.value={};executing.value=[];busy.value=false;pendingQuestion.value='';error.value='';statusError.value='';loadingHistory.value=false;switchingConversation.value=false;open.value=false}
 function dispose(){reset();disposed=true}
 return {open,mode,busy,error,statusError,turns,conversations,conversationId,status,pendingQuestion,loadingHistory,switchingConversation,taskStates,executing,show,refreshStatus,refreshHistory,newConversation,selectConversation,send,stop,executeProfessional,pollTasks,cancelTask,reset,dispose}
}
