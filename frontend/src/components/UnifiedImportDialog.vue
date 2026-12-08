<script setup lang="ts">
import {computed,ref} from 'vue'
import PlatformImport from './PlatformImport.vue'
import {platformApi,platformContext,type RecordItem} from '../services/platform'
import {useWorkspaceStore} from '../stores/workspace'
import '../styles/platform-workspace.css'
const emit=defineEmits<{map:[asset:RecordItem];open:[asset:RecordItem,flow:boolean]}>()
const saved=ref<RecordItem|null>(null),error=ref(''),loading=ref(false),store=useWorkspaceStore()
const hasGeometry=computed(()=>!!saved.value?.geojson?.features?.length)
async function imported(asset:RecordItem){loading.value=true;try{saved.value=await platformApi('/assets/'+asset.id);platformContext.value={asset_id:asset.id,asset_name:asset.name};store.toast('数据已登记到当前项目')}catch(e){saved.value=asset;error.value=(e as Error).message}finally{loading.value=false}}
function showMap(){if(!saved.value)return;store.overlay=null;emit('map',saved.value)}
</script>
<template>
 <PlatformImport v-if="!saved" @saved="imported"/>
 <section v-else class="unified-import-success" aria-label="导入完成">
  <span class="pf-tag">已保存到当前项目</span><h3>{{saved.name}}</h3><p>原文件、字段和来源已保留，可在数据资源中继续使用。</p>
  <p v-if="!hasGeometry">{{saved.type==='raster'?'栅格已登记，可在数据详情预览并参与流程分析。':'此数据没有已确认的空间对象，可查看明细或用于流程。'}}</p>
  <div class="import-next-actions"><button v-if="hasGeometry" class="btn primary" :disabled="loading" @click="showMap">在地图查看</button><button class="btn" :disabled="loading" @click="emit('open',saved,true)">用于流程</button><button class="btn" :disabled="loading" @click="emit('open',saved,false)">查看数据</button><button class="btn" @click="saved=null">继续导入</button></div>
  <p v-if="error" class="vue-error" role="alert">{{error}}</p>
 </section>
</template>
