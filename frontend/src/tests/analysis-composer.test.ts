// @vitest-environment vue-host
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { createRenderer, nextTick, type App } from 'vue'
import AnalysisComposer from '../components/AnalysisComposer.vue'
import type { WorkspaceRuntime } from '../adapters/runtime'
import { useWorkspaceStore } from '../stores/workspace'
import type { BBox } from '../types/api'
import {platformApi,platformContext,platformProject,pendingProposal} from '../services/platform'
import {workMode} from '../services/experience'
vi.mock('../services/platform',async()=>{const {ref}=await import('vue');return {platformApi:vi.fn(),platformContext:ref({}),platformProject:ref('local'),pendingProposal:ref(null),requestId:()=> 'request-test'}})

// Mount the actual compiled Vue component without adding a DOM/browser dependency.
// The host only stores rendered nodes/props; all scope computation and watchers
// run in AnalysisComposer and Pinia, rather than being repeated in this test.
class HostNode {
 children: HostNode[] = []
 parent: HostNode | null = null
 props: Record<string, unknown> = {}
 text = ''
 value: unknown = ''
 selectedIndex = -1
 multiple = false
 constructor(public tag: string) {}
 get tagName() { return this.tag.toUpperCase() }
 get parentNode() { return this.parent }
 get options() { return this.children.filter(child => child.tag === 'option') }
 addEventListener() {}
 removeEventListener() {}
 getRootNode() { return this }
 focus() {}
}
function detach(node: HostNode) { if (node.parent) { const index = node.parent.children.indexOf(node); if (index >= 0) node.parent.children.splice(index, 1); node.parent = null } }
function insert(node: HostNode, parent: HostNode, anchor: HostNode | null = null) { detach(node); node.parent = parent; const index = anchor ? parent.children.indexOf(anchor) : -1; if (index < 0) parent.children.push(node); else parent.children.splice(index, 0, node) }
const portal = new HostNode('body')
const renderer = createRenderer<HostNode, HostNode>({
 querySelector: () => portal,
 createElement: tag => new HostNode(tag),
 createText: text => Object.assign(new HostNode('#text'), { text }),
 createComment: text => Object.assign(new HostNode('#comment'), { text }),
 insert, remove: detach,
 setText: (node, text) => { node.text = text },
 setElementText: (node, text) => { node.children = []; node.text = text },
 parentNode: node => node.parent,
 nextSibling: node => node.parent?.children[node.parent.children.indexOf(node) + 1] || null,
 patchProp: (node, key, _previous, value) => { node.props[key] = value; if (key === 'value') node.value = value },
 insertStaticContent: (html, parent, anchor) => { const node = Object.assign(new HostNode('#static'), { text: html }); insert(node, parent, anchor); return [node, node] }
})
function find(node: HostNode, predicate: (node: HostNode) => boolean): HostNode | undefined { if (predicate(node)) return node; for (const child of node.children) { const match = find(child, predicate); if (match) return match } }
function text(node: HostNode): string { return node.text + node.children.filter(n => n.tag !== '#comment').map(text).join('') }
const boxA: BBox = [113, 30, 113.01, 30.01]
const boxB: BBox = [114, 31, 114.01, 31.01]
const boxPlan: BBox = [115, 32, 115.02, 32.02]
let app: App<HostNode> | undefined
let pinia: ReturnType<typeof createPinia>
beforeEach(() => {
 vi.mocked(platformApi).mockReset();vi.mocked(platformApi).mockResolvedValue([]);platformContext.value={};platformProject.value='local';pendingProposal.value=null;workMode.value='use'
 portal.children=[]
 vi.stubGlobal('location',{hash:'#/map/map'});vi.stubGlobal('window',{confirm:vi.fn(()=>true),addEventListener:vi.fn(),removeEventListener:vi.fn()})
 const values = new Map<string, string>()
 vi.stubGlobal('localStorage', { getItem: (key: string) => values.get(key) || null, setItem: (key: string, value: string) => values.set(key, value) })
 vi.stubGlobal('Document', class {})
 vi.stubGlobal('ShadowRoot', class {})
 pinia = createPinia()
 setActivePinia(pinia)
})
afterEach(() => { app?.unmount(); app = undefined; vi.unstubAllGlobals() })
function mount() {
 const root = new HostNode('root'), runtime = { invalidateAnalysisPlan: vi.fn(), prepareAnalysis: vi.fn().mockResolvedValue(undefined) }
 app = renderer.createApp(AnalysisComposer, { runtime: runtime as unknown as WorkspaceRuntime })
 app.use(pinia)
 app.mount(root)
 return { root, runtime, scope: () => find(root, node => node.props.class === 'analysis-area')! }
}
describe('AnalysisComposer scope binding', () => {
 it('replaces a previous explicit bbox when the map selection changes', async () => {
  const store = useWorkspaceStore()
  store.setArea({ name: '原选区 A', bbox: boxA })
  store.promptContext = { bbox: [...boxA], dataset_id: 'dataset-1', custom_parameter: 'retain' }
  const view = mount()
  expect(text(view.scope())).toBe('范围：原选区 A')
  store.setArea({ name: '新选区 B', bbox: boxB })
  await nextTick()
  expect(store.promptContext).toEqual({ bbox: boxB, dataset_id: 'dataset-1', custom_parameter: 'retain' })
  expect(store.promptContext.bbox).not.toBe(store.area?.bbox)
  expect(text(view.scope())).toBe('范围：新选区 B')
  expect(view.runtime.invalidateAnalysisPlan).toHaveBeenCalledTimes(1)
 })
 it('removes bbox when selection is cleared instead of silently retaining old scope', async () => {
  const store = useWorkspaceStore()
  store.setArea({ name: '原选区 A', bbox: boxA })
  store.promptContext = { bbox: [...boxA], dataset_id: 'dataset-1' }
  const view = mount()
  store.setArea(null)
  await nextTick()
  expect(store.promptContext).toEqual({ dataset_id: 'dataset-1' })
  expect('bbox' in store.promptContext).toBe(false)
  expect(text(view.scope())).toBe('范围：未指定范围')
  expect(view.runtime.invalidateAnalysisPlan).toHaveBeenCalledTimes(1)
 })
 it('shows and submits explicit plan scope rather than the older map selection', async () => {
  const store = useWorkspaceStore()
  store.setArea({ name: '旧地图范围 A', bbox: boxA })
  store.promptDraft = '先生成方案，不运行'
  store.promptContext = { bbox: [...boxPlan], dataset_id: 'dataset-1' }
  const view = mount()
  const shownScope = '115.000, 32.000, 115.020, 32.020'
  expect(text(view.scope())).toBe('范围：' + shownScope)
  expect(view.scope().props.title).toBe(shownScope)
  expect(text(view.scope())).not.toContain('旧地图范围 A')
  const button = find(view.root, node => node.props.class === 'analysis-prepare')!
  await (button.props.onClick as () => Promise<void>)()
  await nextTick()
  expect(platformApi).toHaveBeenCalledWith('/assistant/messages',expect.objectContaining({question:'先生成方案，不运行',context:{bbox:boxPlan,dataset_id:'dataset-1'}}),expect.any(AbortSignal),'local')
  expect(view.runtime.prepareAnalysis).not.toHaveBeenCalled()
  expect(view.runtime.invalidateAnalysisPlan).not.toHaveBeenCalled()
 })
})

describe('AnalysisComposer project and context isolation',()=>{
 it('routes another project through the project-aware planner and preserves explicit scope',async()=>{
  platformProject.value='project-two';platformContext.value={asset_id:'project-asset',asset_name:'本项目数据'}
  const store=useWorkspaceStore();store.view='map';store.promptDraft='统计所选数据对象数量';store.promptContext={bbox:boxA}
  const plan={id:'proposal-two',draft:{nodes:[]},gaps:[]}
  vi.mocked(platformApi).mockImplementation(async path=>path==='/assistant/messages'?{id:'turn-two',conversation_id:'conversation-two',project_id:'project-two',proposal:plan,question:'统计所选数据对象数量',answer:'已生成草案',status:'awaiting_confirmation'}:[] as any)
  const view=mount();const button=find(view.root,n=>n.props.class==='analysis-prepare')!
  await (button.props.onClick as ()=>Promise<void>)();await nextTick()
  expect(view.runtime.prepareAnalysis).not.toHaveBeenCalled()
  expect(platformApi).toHaveBeenCalledWith('/assistant/messages',expect.objectContaining({context:expect.objectContaining({asset_id:'project-asset',bbox:boxA})}),expect.any(AbortSignal),'project-two')
  expect(pendingProposal.value).toBeNull();expect(workMode.value).toBe('use');expect(text(portal)).toContain('打开流程草案')
 })
 it('preserves selected observation dates and algorithm context for professional routing',async()=>{
  const store=useWorkspaceStore();store.promptDraft='分析选定时段的NDVI变化';store.promptContext={period:{start:'2026-09-01',end:'2026-09-30'},periods:[{start:'2026-08-01',end:'2026-08-31'},{start:'2026-09-01',end:'2026-09-30'}],index_id:'ndvi',source_id:'landsat',observation_id:'observation-a',bbox:boxA}
  const view=mount(),button=find(view.root,n=>n.props.class==='analysis-prepare')!
  await (button.props.onClick as ()=>Promise<void>)();await nextTick()
  expect(platformApi).toHaveBeenCalledWith('/assistant/messages',expect.objectContaining({context:store.promptContext}),expect.any(AbortSignal),'local')
 })
 it('disables a returned plan after the current asset changes',async()=>{
  const store=useWorkspaceStore();store.promptDraft='缓冲500米';platformContext.value={asset_id:'asset-a'}
  vi.mocked(platformApi).mockImplementation(async path=>path==='/assistant/messages'?{id:'turn-a',conversation_id:'c1',project_id:'local',question:'缓冲500米',answer:'草案已生成',proposal:{id:'proposal-a',draft:{nodes:[]}}}:[] as any)
  const view=mount(),button=find(view.root,n=>n.props.class==='analysis-prepare')!
  await (button.props.onClick as ()=>Promise<void>)();await nextTick()
  let open=find(portal,n=>n.tag==='button'&&text(n).includes('打开流程草案'))!;expect(open.props.disabled).toBe(false)
  platformContext.value={asset_id:'asset-b'};await nextTick();await nextTick()
  open=find(portal,n=>n.tag==='button'&&text(n).includes('打开流程草案'))!;expect(open.props.disabled).toBe(true);expect(text(portal)).toContain('分析条件已变化')
 })
 it('rejects a late plan after the selected input changes',async()=>{
  let release:(v:any)=>void=()=>{};const delayed=new Promise(r=>release=r)
  vi.mocked(platformApi).mockImplementation(async path=>path==='/assistant/messages'?await delayed as any:[] as any)
  const store=useWorkspaceStore();store.view='platform';store.promptDraft='统计所选数据数量';platformContext.value={asset_id:'a'}
  const view=mount(),button=find(view.root,n=>n.props.class==='analysis-prepare')!
  const pending=(button.props.onClick as ()=>Promise<void>)();platformContext.value={asset_id:'b'};release({id:'late-plan',proposal:{id:'proposal-late',draft:{nodes:[]}}})
  await pending;await nextTick();expect(pendingProposal.value).toBeNull();expect(text(portal)).toContain('分析条件已变化')
 })
})
