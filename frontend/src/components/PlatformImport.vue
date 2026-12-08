<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { platformApi, requestId, type RecordItem } from '../services/platform'
const emit=defineEmits<{saved:[asset:RecordItem]}>()
const job=ref<RecordItem|null>(null),error=ref(''),busy=ref(false),file=ref<File|null>(null)
const meta=ref({name:'',source:'用户提供',period:'',license:'仅限当前项目内部使用',confirm_crs:false,exclude_invalid:false})
const mapping=ref({id:'',name:'',longitude:'',latitude:''}),options=ref({encoding:'utf-8-sig',sheet:'',crs:'EPSG:4326'})
let mappingTimer:ReturnType<typeof setTimeout>|undefined
const mappingBusy=ref(false),mappingValid=ref<number|null>(null)
const missingMetadata=computed(()=>Object.entries({source:'数据来源',period:'业务时段',license:'使用许可'}).filter(([key])=>!meta.value[key as 'source'|'period'|'license'].trim()).map(([,label])=>label))
watch(mapping,()=>{if(mappingTimer)clearTimeout(mappingTimer);mappingTimer=setTimeout(()=>void checkMapping(),250)},{deep:true})
onBeforeUnmount(()=>{if(mappingTimer)clearTimeout(mappingTimer)})
async function checkMapping(){if(!job.value||job.value.type!=='table')return;const id=job.value.id;mappingBusy.value=true;try{const r=await platformApi(`/imports/${id}/preview`,{mapping:mapping.value});if(job.value?.id===id){job.value.issues=r.issues;mappingValid.value=r.valid_count;error.value=''}}catch(e){error.value=(e as Error).message}finally{mappingBusy.value=false}}
function downloadIssues(){const text='原行号,问题\n'+(job.value?.issues||[]).map((r:RecordItem)=>[r.row,'"'+r.message.replaceAll('"','""')+'"'].join(',')).join('\n');const url=URL.createObjectURL(new Blob(['\ufeff'+text],{type:'text/csv'}));const a=document.createElement('a');a.href=url;a.download='导入问题记录.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
const headers=computed<string[]>(()=>job.value?.document?.headers||[])
const rows=computed(()=>job.value?.document?.rows?.slice(0,5)||[])
async function choose(event:Event){file.value=(event.target as HTMLInputElement).files?.[0]||null;job.value=null;error.value='';if(file.value)meta.value.name=file.value.name.replace(/\.[^.]+$/,'')}
async function inspect(){
 if(!file.value||busy.value)return;busy.value=true;error.value=''
 try{
  if(file.value.size>16*1024*1024)throw Error('单文件上限16MiB，请先拆分或裁剪')
  const content=await new Promise<string>((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(String(r.result).split(',')[1]);r.onerror=()=>reject(Error('文件读取失败'));r.readAsDataURL(file.value!)})
  job.value=await platformApi('/imports',{...options.value,name:meta.value.name,filename:file.value.name,content,request_id:requestId()})
  const find=(names:string[])=>headers.value.find(h=>names.includes(h.toLowerCase()))||''
  mapping.value={id:find(['id','编号','对象编号']),name:find(['name','名称']),longitude:find(['lon','lng','longitude','经度']),latitude:find(['lat','latitude','纬度'])}
 }catch(e){error.value=(e as Error).message}finally{busy.value=false}
}
async function confirm(){if(!job.value)return;busy.value=true;error.value='';try{const a=await platformApi(`/imports/${job.value.id}/confirm`,{...meta.value,mapping:mapping.value,base_revision:job.value.revision,request_id:requestId()});emit('saved',a);job.value=null;file.value=null}catch(e){error.value=(e as Error).message}finally{busy.value=false}}
</script>
<template><section class="pf-import" aria-label="统一数据导入">
 <p class="pf-help">支持 CSV、Excel、GeoJSON、Shapefile ZIP、GeoTIFF/COG，以及外部成果附件。先检查，确认后登记到本机服务。</p>
 <div class="pf-form-grid"><label>选择文件<input type="file" accept=".csv,.xlsx,.geojson,.json,.zip,.tif,.tiff,.pdf,.png,.jpg,.jpeg,.docx" :disabled="busy" @change="choose"></label><label>数据名称<input v-model="meta.name" maxlength="120"></label><label>文字编码<select v-model="options.encoding"><option value="utf-8-sig">UTF-8</option><option value="gb18030">GB18030</option></select></label><label>源坐标系<input v-model="options.crs" placeholder="如 EPSG:4326"></label></div>
 <div class="pf-actions"><button class="btn primary" :disabled="!file||busy" @click="inspect">{{busy?'正在处理…':job?'重新检查文件':'检查并预览'}}</button><span>单文件16MiB · 表格/矢量10000条 · 超限须先拆分</span></div>
 <p v-if="error" class="vue-error" role="alert">{{error}}</p>
 <template v-if="job"><div class="pf-notice"><b>检查完成，尚未登记</b><span>{{job.filename}} · {{job.document?.rows.length ?? job.source_count ?? (job.raster?job.raster.width+' × '+job.raster.height:'附件')}} {{job.note}}</span></div>
 <label v-if="job.sheets?.length>1">工作表<select v-model="options.sheet" @change="inspect"><option v-for="s in job.sheets" :key="s">{{s}}</option></select></label>
 <div v-if="headers.length" class="pf-form-grid"><label v-for="(caption,key) in {id:'对象编号',longitude:'经度字段',latitude:'纬度字段'}" :key="key">{{caption}}<select v-model="mapping[key]"><option value="">{{key==='id'?'使用原行号':'无坐标，保存台账'}}</option><option v-for="h in headers" :key="h">{{h}}</option></select></label></div>
 <div v-if="rows.length" class="pf-table-scroll"><table><thead><tr><th>原行号</th><th v-for="h in headers" :key="h">{{h}}</th></tr></thead><tbody><tr v-for="r in rows" :key="r.row"><td>{{r.row}}</td><td v-for="(v,i) in r.values" :key="i">{{v||'—'}}</td></tr></tbody></table></div>
 <button v-if="job.issues?.length" class="btn" @click="downloadIssues">下载问题记录</button><p v-if="job.type==='table'&&mapping.longitude" class="pf-help">{{mappingBusy?'正在核对坐标…':'有效空间记录：'+(mappingValid??'待检查')}}</p><p v-if="job.issues?.length" class="vue-error">{{job.issues.length}}条空间记录需修正：{{job.issues.slice(0,3).map((x:RecordItem)=>'第'+x.row+'条 '+x.message).join('；')}}</p>
 <p v-if="job.raster" class="pf-help">{{job.raster.crs}} · {{job.raster.bands}}波段 · {{job.raster.dtype}} · 原生分辨率 {{job.raster.resolution.join(' × ')}}</p>
 <p class="pf-help">以下三项为必填；无时间维度时，业务时段填写“不适用”。</p>
 <div class="pf-form-grid"><label>数据来源<input v-model="meta.source" required></label><label>业务时段<input v-model="meta.period" required placeholder="如2026年11月；无时段填不适用"></label><label>使用许可<input v-model="meta.license" required></label></div>
 <label v-if="job.geojson||mapping.longitude" class="pf-check"><input v-model="meta.confirm_crs" type="checkbox">确认上图坐标为 WGS84，其他源坐标按所填坐标系转换。</label>
 <label class="pf-check"><input v-model="meta.exclude_invalid" type="checkbox">若存在无效记录，仅排除其上图；完整原文件、原表与问题记录继续保留。</label>
 <div class="pf-actions"><button class="btn primary" :disabled="busy||mappingBusy||!!error||!!missingMetadata.length" @click="confirm">确认登记</button><span aria-live="polite">{{missingMetadata.length?'请补充：'+missingMetadata.join('、'):'不启动计算，不自动发布。'}}</span></div></template>
</section></template>
