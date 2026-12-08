<script setup lang="ts">
import { computed, ref } from 'vue'
import {workEntries,workModes,type WorkMode} from '../services/experience'
const emit = defineEmits<{ open:[hash:string,mode:WorkMode] }>()
const query=ref('')
const commands=Object.entries(workEntries).flatMap(([mode,entries])=>entries.map(entry=>({...entry,mode:mode as WorkMode,modeName:workModes.find(m=>m.id===mode)!.name})))
const aliases:Record<string,string>={apps:'农业 行业 专题 场景与应用 工坊',scenes:'场景 编排 能力 算法',assets:'导入 上传 台账 影像 数据',results:'任务与成果 下载 导出',usage:'token Token 费用 计量 额度 计费',tasks:'周期 计划 定时 重试'}
const filtered=computed(()=>commands.filter(c=>(c.label+c.hint+c.modeName+(aliases[c.key]||'')).toLowerCase().includes(query.value.trim().toLowerCase())))
</script>
<template><label class="sr-only" for="command-search">查找功能</label><input id="command-search" v-model="query" autofocus placeholder="搜索地图、农业、流程或Token" @keydown.enter.prevent="filtered[0] && emit('open',filtered[0].hash,filtered[0].mode)"><div class="vue-command-results"><button v-for="item in filtered" :key="item.mode+item.key" class="command-item" @click="emit('open',item.hash,item.mode)"><b>{{item.label}} <small>· {{item.modeName}}</small></b><span>{{item.hint}}</span></button><p v-if="!filtered.length">没有匹配功能，请换个关键词。</p></div></template>
