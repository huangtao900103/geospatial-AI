import { ref } from 'vue'
export type WorkMode = 'use' | 'produce' | 'manage'
export interface WorkEntry { key:string; label:string; icon:string; hash:string; hint:string }
export const workModes: {id:WorkMode;name:string;description:string}[] = [
 {id:'use',name:'应用使用',description:'看地图 · 用应用 · 查成果'},
 {id:'produce',name:'流程生产',description:'接数据 · 编流程 · 发布应用'},
 {id:'manage',name:'运营管理',description:'管用量 · 核成果 · 配项目'},
]
function initialMode():WorkMode { try { const v=localStorage.getItem('geoai-work-mode');return v==='produce'||v==='manage'?v:'use' }catch{return 'use'} }
export const workMode=ref<WorkMode>(initialMode())
export const workEntries:Record<WorkMode,WorkEntry[]>={
 use:[
  {key:'map',label:'一张图',icon:'map',hash:'#/map/map',hint:'导入上图、查看图层与空间查询'},
  {key:'apps',label:'应用中心',icon:'grid',hash:'#/platform/apps',hint:'已发布应用与行业专题'},
  {key:'results',label:'我的成果',icon:'layers',hash:'#/platform/results',hint:'查看运行记录、成果与下载'},
 ],
 produce:[
  {key:'overview',label:'生产总览',icon:'grid',hash:'#/platform/overview',hint:'当前项目与下一步工作'},
  {key:'scenes',label:'流程编排',icon:'layers',hash:'#/platform/scenes',hint:'组织步骤、校验试跑与能力目录'},
  {key:'tasks',label:'任务运行',icon:'clock',hash:'#/platform/tasks',hint:'运行状态、周期计划与成果'},
  {key:'assets',label:'数据资源',icon:'data',hash:'#/platform/assets',hint:'统一导入、数据资产与来源'},
  {key:'apps',label:'应用发布',icon:'grid',hash:'#/platform/apps',hint:'配置组件、预览与发布'},
 ],
 manage:[
  {key:'usage',label:'Token与用量',icon:'layers',hash:'#/platform/usage',hint:'模型回执、额度与计量明细'},
  {key:'reviews',label:'成果审核',icon:'check',hash:'#/platform/reviews',hint:'核对来源及使用范围'},
  {key:'settings',label:'项目管理',icon:'data',hash:'#/platform/settings',hint:'项目配置、审计与备份'},
  {key:'integrations',label:'系统接入',icon:'grid',hash:'#/integrations',hint:'模型、引擎与数据服务'},
 ]
}
const guards=new Set<()=>boolean>()
export const approvedNavigation=ref('')
export function approveNavigation(hash:string){approvedNavigation.value=hash}
export const pendingWorkspaceIntent=ref<{action:'asset'|'flow';asset_id:string}|null>(null)
export function registerNavigationGuard(guard:()=>boolean){guards.add(guard);return ()=>guards.delete(guard)}
export function canLeaveWorkspace(){return [...guards].every(guard=>guard())}
export function setWorkMode(mode:WorkMode){workMode.value=mode;try{localStorage.setItem('geoai-work-mode',mode)}catch{/* Preference is optional. */}}
export function modeForRoute(hash:string,current:WorkMode=workMode.value):WorkMode {
 const [view,section]=hash.replace(/^#\/?/,'').split('/')
 if(view==='integrations'||(view==='platform'&&['usage','reviews','settings'].includes(section)))return 'manage'
 if(['production','area','vector','data'].includes(view)||(view==='platform'&&['overview','scenes','capabilities','schedules','assets'].includes(section)))return 'produce'
 if(view==='showcase'||view==='map'&&['applications','operations','history','chat'].includes(section))return 'use'
 if(view==='platform'&&['apps','results','tasks'].includes(section))return current==='manage'?'use':current
 return current
}
export function activeEntry(hash:string,mode:WorkMode=workMode.value):string {
 const [view,section]=hash.replace(/^#\/?/,'').split('/')
 if(mode==='use')return view==='showcase'||view==='map'&&['applications','operations'].includes(section)?'apps':view==='platform'&&section==='apps'?'apps':view==='platform'&&['results','tasks'].includes(section)||view==='map'&&['history','chat'].includes(section)?'results':'map'
 if(mode==='manage')return view==='integrations'?'integrations':['usage','reviews','settings'].includes(section)?section:'usage'
 if(view==='data')return 'assets'
 if(['production','area','vector'].includes(view))return 'scenes'
 if(['scenes','capabilities'].includes(section))return 'scenes'
 if(['tasks','schedules','results'].includes(section))return 'tasks'
 return ['overview','assets','apps'].includes(section)?section:'overview'
}
