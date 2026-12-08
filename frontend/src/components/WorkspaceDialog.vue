<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useWorkspaceStore } from '../stores/workspace'
import type { MapTab, View } from '../types/api'
import UnifiedImportDialog from './UnifiedImportDialog.vue'
import type { RecordItem } from '../services/platform'
import { workMode,type WorkMode } from '../services/experience'
import CommandPalette from './CommandPalette.vue'
const emit = defineEmits<{ navigate: [view: View, tab?: MapTab]; uploaded: [id: string]; tableSaved:[id:string]; action: [name: string, target: HTMLElement]; platformMap:[asset:RecordItem]; openAsset:[asset:RecordItem,flow:boolean]; openRoute:[hash:string,mode:WorkMode] }>()
const store = useWorkspaceStore(), element = ref<HTMLDialogElement>()
let previousFocus: HTMLElement | null = null
const title = computed(() => store.dialog?.title || ({upload:'上传数据',command:'查找功能',tools:'专业工具',guide:'使用指南'}[store.overlay || 'guide']))
function close() { store.dialog = null; store.overlay = null }
const shown = computed(() => !!store.dialog || !!store.overlay)
watch(shown, async (value) => {
 await nextTick(); const dialog = element.value; if (!dialog) return
 if (value && !dialog.open) { previousFocus = document.activeElement as HTMLElement; dialog.showModal(); dialog.querySelector<HTMLElement>('input,select,textarea,button')?.focus() }
 if (!value && dialog.open) { dialog.close(); previousFocus?.focus() }
})
function click(event: MouseEvent) {
 const target = event.target as HTMLElement
 const action = target.closest<HTMLElement>('[data-action]'); if (action) { event.preventDefault(); if (action.dataset.action === 'close-dialog') close(); else emit('action', action.dataset.action || '', action) }
 if (target === element.value) { const box = target.getBoundingClientRect(); if (event.clientX<box.left || event.clientX>box.right || event.clientY<box.top || event.clientY>box.bottom) close() }
}
function navigate(view: View, tab?: MapTab) { close(); emit('navigate', view, tab) }
onBeforeUnmount(() => { element.value?.close() })
</script>
<template><dialog id="dialog" ref="element" aria-labelledby="dialog-title" @cancel.prevent="close" @close="close" @click="click"><button class="dialog-close" aria-label="关闭弹窗" @click="close">×</button><h2 id="dialog-title">{{title}}</h2><template v-if="store.dialog"><div v-html="store.dialog.html"/><div v-if="store.dialog.actions" class="dialog-actions" v-html="store.dialog.actions"/></template><UnifiedImportDialog v-else-if="store.overlay==='upload'" @map="asset=>emit('platformMap',asset)" @open="(asset,flow)=>emit('openAsset',asset,flow)"/><CommandPalette v-else-if="store.overlay==='command'" @open="(hash,mode)=>{close();emit('openRoute',hash,mode)}"/><div v-else-if="store.overlay==='tools'" class="professional-tools-grid"><button @click="navigate('production')">遥感处理</button><button @click="navigate('area')">全市历史核算</button><button @click="navigate('vector')">矢量数据分析</button><button @click="navigate('data')">数据与服务配置</button><button @click="navigate('integrations')">系统集成</button><button @click="navigate('platform')">流程生产工作台</button></div><section v-else-if="store.overlay==='guide'" class="vue-guide"><p>通过左侧工作模式选择当前要做的事，项目选择始终在左下方。</p><ol v-if="workMode==='use'"><li>在一张图导入资料，核对字段与坐标后上图。</li><li>从应用中心选择已发布应用或行业专题。</li><li>调整应用允许的参数，确认运行后到我的成果查看、上图或下载。</li></ol><ol v-else-if="workMode==='produce'"><li>在数据资源中接入当前项目数据。</li><li>通过顶部需求或流程表单组织分析步骤，校验后试跑。</li><li>发布已试跑流程，配置应用供业务人员使用；定期任务在任务运行中设置。</li></ol><ol v-else><li>在Token与用量中核对模型回执与空间计算步骤。</li><li>配置月额度与告警阈值，待核回执不计作零用量。</li><li>管理成果使用范围、项目设置、审计及备份。</li></ol><p>公开年度分类用于历史参考，底图不参与光谱或面积计算。</p><button class="btn primary" @click="navigate('map','applications')">开始分析</button></section></dialog></template>
