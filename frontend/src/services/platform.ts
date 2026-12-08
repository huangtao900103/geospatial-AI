import { ref } from 'vue'
export type RecordItem = Record<string, any>
export const platformProject=ref(typeof localStorage==='undefined'?'local':localStorage.getItem('geoai-platform-project')||'local')
export const platformContext=ref<RecordItem>({})
export const pendingProposal=ref<RecordItem|null>(null)
export function setPlatformProject(id:string){platformProject.value=id;localStorage.setItem('geoai-platform-project',id);platformContext.value={};pendingProposal.value=null;window.dispatchEvent(new Event('platform-project-changed'))}
export function requestId(){return crypto.randomUUID()}
export async function platformApi<T=RecordItem>(path:string,body?:RecordItem,signal?:AbortSignal,projectOverride?:string):Promise<T>{
 const project=projectOverride||platformProject.value;let receiptKey='';let sentBody=body
 if(body?.request_id&&path!=='/proposals'&&path!=='/assistant/messages'){
  try{const value={...body};delete value.request_id;const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(value)));const hash=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');receiptKey='geoai-request:'+project+':'+path+':'+hash;const previous=localStorage.getItem(receiptKey);sentBody={...body,request_id:previous||body.request_id};localStorage.setItem(receiptKey,sentBody.request_id)}catch{receiptKey=''}
 }
 const controller=new AbortController();const abort=()=>controller.abort();signal?.addEventListener('abort',abort,{once:true})
 const timer=setTimeout(abort,path==='/proposals'||path==='/assistant/messages'?310000:45000)
 try{
  const response=await fetch('/api/platform'+path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-Project-ID':project},body:sentBody?JSON.stringify(sentBody):undefined,signal:controller.signal})
  const value=await response.json()
  if(receiptKey&&response.status<500){try{localStorage.removeItem(receiptKey)}catch{}}
  if(!response.ok)throw Error(value?.error?.message||'操作未完成')
  if(!value||typeof value!=='object')throw Error('服务返回格式异常')
  return value as T
 }catch(e){if(e instanceof Error&&e.name==='AbortError')throw Error('请求超时或取消，请刷新对象状态后重试');throw e}
 finally{clearTimeout(timer);signal?.removeEventListener('abort',abort)}
}
export function platformFile(kind:string,id:string,format:string){return `/api/platform/files/${kind}/${encodeURIComponent(id)}/${format}?project=${encodeURIComponent(platformProject.value)}`}
export const statusLabel:Record<string,string>={draft:'草稿',published:'已发布',disabled:'已停用',queued:'排队中',running:'运行中',waiting_review:'等待核查',succeeded:'已完成',failed:'失败',cancelled:'已取消',cancelling:'取消中',skipped:'已跳过',enabled:'已启用',paused:'已暂停',internal:'项目内部',pending_review:'待审核',approved:'审核通过',rejected:'已驳回',pending:'待处理',unverified:'待业务核验',registered:'已登记',available:'可用',dependency_missing:'依赖未就绪'}
export function label(status:string){return statusLabel[status]||status}
export function when(value:string){return value?new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):'—'}
