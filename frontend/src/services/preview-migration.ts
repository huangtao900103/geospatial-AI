import { readLocalTables } from './localTables'
const key='geoai-local-table-ledgers-v1',oldOrigin='http://127.0.0.1:8017',newOrigin='http://127.0.0.1:8018'
// A bounded same-machine transfer preserves old-origin browser ledgers during the port upgrade.
export function receivePreviewMigration(){
 const source=window.opener as Window|null
 const root=document.getElementById('app')!
 root.textContent='正在接收原入口台账。原记录将继续保留。'
 if(!source){migrationRecovery('请从原8017入口启动台账迁移',newOrigin+'/#/platform/overview');return}
 window.addEventListener('message',async event=>{
  if(event.origin!==oldOrigin||event.source!==source||event.data?.type!=='geoai-transfer-ledgers')return
  try{
   const raw=JSON.stringify(event.data.items);if(raw.length>8*1024*1024)throw Error('原浏览器台账过大，请先导出')
   const entries=readLocalTables({getItem:()=>raw});if(entries.length>30)throw Error('台账数量超过迁移上限')
   for(const item of entries){
    const response=await fetch('/api/platform/tables',{method:'POST',headers:{'Content-Type':'application/json','X-Project-ID':'local'},body:JSON.stringify({name:item.name,filename:item.filename,document:item.document,mapping:item.mapping,request_id:'migrate-'+item.id})})
    const value=await response.json();if(!response.ok)throw Error(value?.error?.message||'台账迁移失败')
    if(item.archived){const archived=await fetch('/api/platform/tables/'+value.id+'/archive',{method:'POST',headers:{'Content-Type':'application/json','X-Project-ID':'local'},body:JSON.stringify({archived:true})});if(!archived.ok)throw Error('归档状态待恢复')}
   }
   source.postMessage({type:'geoai-transfer-complete',success:true},oldOrigin)
  }catch(e){source.postMessage({type:'geoai-transfer-complete',success:false,message:(e as Error).message},oldOrigin)}
 })
 source.postMessage({type:'geoai-transfer-ready'},oldOrigin)
}
export async function migratePreviewLedgers(){
 const entries=readLocalTables(localStorage);if(!entries.length)return
 await new Promise<void>((resolve,reject)=>{
  // Use a user-opened top-level page: keep SAMEORIGIN frame protection intact.
  let receiver:Window|null=null,timer:ReturnType<typeof setTimeout>|undefined
  const finish=(error?:string)=>{window.removeEventListener('message',listener);clearTimeout(timer);receiver?.close();error?reject(Error(error)):resolve()}
  const listener=(event:MessageEvent)=>{
   if(event.origin!==newOrigin||event.source!==receiver||!receiver)return
   if(event.data?.type==='geoai-transfer-ready')receiver.postMessage({type:'geoai-transfer-ledgers',items:entries},newOrigin)
   if(event.data?.type==='geoai-transfer-complete')finish(event.data.success?undefined:event.data.message||'台账迁移未完成')
  }
  const destination=newOrigin+location.pathname+location.search+location.hash
  migrationRecovery('检测到 '+entries.length+' 份原入口台账，可转存到增强版后继续使用',destination)
  const button=document.createElement('button');button.textContent='迁移台账并进入增强版';button.style.cssText='display:block;margin-top:24px;padding:12px 20px;cursor:pointer'
  button.onclick=()=>{
   button.disabled=true;window.addEventListener('message',listener)
   receiver=window.open(newOrigin+'/#/preview-migration','geoai-local-ledger-migration')
   if(!receiver){finish('迁移页未打开，可下载备份后重试');return}
   button.textContent='正在迁移，请保留此页面'
   timer=setTimeout(()=>finish('台账迁移超时；原浏览器记录仍完整保留'),30000)
  }
  document.querySelector('#app section')!.appendChild(button)
 })
}
export function migrationRecovery(message:string,destination:string){
 const root=document.getElementById('app')!;const box=document.createElement('section');box.style.cssText='padding:40px;font:16px sans-serif;line-height:1.8';const p=document.createElement('p');p.textContent=message+'。请先备份旧台账，再进入增强版。原记录未删除。';box.appendChild(p)
 const download=document.createElement('a');download.textContent='下载旧浏览器台账备份';download.href=URL.createObjectURL(new Blob([localStorage.getItem(key)||'[]'],{type:'application/json'}));download.download='旧浏览器台账备份.json';box.appendChild(download)
 const link=document.createElement('a');link.href=destination;link.textContent='打开增强版';link.style.marginLeft='24px';box.appendChild(link);root.replaceChildren(box)
}
