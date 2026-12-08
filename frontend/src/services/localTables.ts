import { ref } from 'vue'
import { platformApi, platformProject, requestId } from './platform'
import type { CsvDocument, CsvMapping } from './tabularImport'
export interface LocalTable { id: string; name: string; filename: string; createdAt: string; version: 1; document: CsvDocument; mapping: CsvMapping; scope: 'browser' | 'server'; archived: boolean }
const storageKey = 'geoai-local-table-ledgers-v1'
export function readLocalTables(storage: Pick<Storage, 'getItem'>): LocalTable[] {
 const value: unknown = JSON.parse(storage.getItem(storageKey) || '[]')
 if (!Array.isArray(value)) throw Error('本机表格目录格式异常，已有内容没有覆盖')
 if (value.some(v => !v || typeof v.id !== 'string' || v.scope !== 'browser' || v.version !== 1 || !Array.isArray(v.document?.headers) || !Array.isArray(v.document?.rows) || v.document.headers.some((h: unknown) => typeof h !== 'string') || v.document.rows.some((r: unknown) => !r || typeof r !== 'object' || !Array.isArray((r as {values?:unknown}).values) || (r as {values:unknown[]}).values.some(x => typeof x !== 'string')))) throw Error('本机表格记录格式异常，已有内容没有覆盖；请保留浏览器数据后再处理')
 return value as LocalTable[]
}
export function persistLocalTables(items: LocalTable[], storage: Pick<Storage, 'setItem'>) { storage.setItem(storageKey, JSON.stringify(items)) }
export const localTables = ref<LocalTable[]>([]), localTableError = ref('')
export async function refreshLocalTables() {
 try { const project=platformProject.value;const server=await platformApi<LocalTable[]>('/tables');if(project!==platformProject.value)return
  const legacy=project==='local'?readLocalTables(localStorage):[];localTables.value=[...server,...legacy];localTableError.value=''
 } catch(e){localTableError.value=e instanceof Error?e.message:'表格目录读取失败'}
}
export async function saveLocalTable(value: Omit<LocalTable, 'id' | 'createdAt' | 'version' | 'scope' | 'archived'>):Promise<LocalTable>{
 const item=await platformApi<LocalTable>('/tables',{...value,request_id:requestId()});await refreshLocalTables();return item
}
export async function migrateLocalTable(item:LocalTable){
 await platformApi('/tables',{name:item.name,filename:item.filename,document:item.document,mapping:item.mapping,request_id:'migrate-'+item.id})
 const legacy=readLocalTables(localStorage).filter(x=>x.id!==item.id);persistLocalTables(legacy,localStorage);await refreshLocalTables()
}
export async function archiveLocalTable(id:string,archived:boolean){
 const item=localTables.value.find(x=>x.id===id);if(!item)throw Error('台账不存在')
 if(item.scope==='server')await platformApi('/tables/'+id+'/archive',{archived})
 else {const items=readLocalTables(localStorage).map(x=>x.id===id?{...x,archived}:x);persistLocalTables(items,localStorage)}
 await refreshLocalTables()
}
