// @vitest-environment vue-host
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createRenderer,nextTick,type App} from 'vue'
import PlatformWorkspace from '../components/PlatformWorkspace.vue'
import TokenMetering from '../components/TokenMetering.vue'
import {workMode,canLeaveWorkspace,pendingWorkspaceIntent} from '../services/experience'
import {platformApi,platformContext} from '../services/platform'
vi.mock('../services/experience',async()=>{const {ref}=await import('vue');const guards=new Set<()=>boolean>();return {workMode:ref('produce'),setWorkMode:vi.fn(),approveNavigation:vi.fn(),pendingWorkspaceIntent:ref(null),registerNavigationGuard:(fn:()=>boolean)=>{guards.add(fn);return()=>guards.delete(fn)},canLeaveWorkspace:()=>[...guards].every(fn=>fn())}})
vi.mock('../services/platform',async()=>{const {ref}=await import('vue');return {platformApi:vi.fn(),platformContext:ref({}),platformProject:ref('local'),setPlatformProject:vi.fn(),pendingProposal:ref(null),requestId:()=> 'test-request',platformFile:()=>'',label:(v:string)=>v,when:(v:string)=>v}})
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
const renderer = createRenderer<HostNode, HostNode>({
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

let app:App<HostNode>|undefined
const mock=vi.mocked(platformApi)
async function flush(){for(let i=0;i<12;i++){await Promise.resolve();await nextTick()}}
function mount(component:any=PlatformWorkspace){const root=new HostNode('root');app=renderer.createApp(component);const errors:unknown[]=[];app.config.errorHandler=e=>errors.push(e);app.mount(root);return {root,errors}}
function click(root:HostNode,label:string){const button=find(root,n=>n.tag==='button'&&text(n)===label);expect(button).toBeDefined();(button!.props.onClick as ()=>void)()}
let listeners:Record<string,Set<()=>void>>={}
function route(key:string){location.hash='#/platform/'+key;for(const fn of listeners.hashchange||[])fn()}
beforeEach(()=>{listeners={};workMode.value='produce';pendingWorkspaceIntent.value=null;vi.stubGlobal('window',{confirm:vi.fn(()=>true),addEventListener:vi.fn((name:string,fn:()=>void)=>(listeners[name]??=new Set()).add(fn)),removeEventListener:vi.fn((name:string,fn:()=>void)=>listeners[name]?.delete(fn))});vi.stubGlobal('location',{hash:'#/platform/overview'});vi.stubGlobal('Document',class{});vi.stubGlobal('ShadowRoot',class{});mock.mockReset();mock.mockImplementation(async path=>path==='/bootstrap'?{project:{},projects:[],counts:{},capabilities:[],limitations:[]}:[])})
afterEach(()=>{app?.unmount();vi.unstubAllGlobals()})
describe('workbench module transitions',()=>{
 it('does not render application rows as task rows while the new list is loading',async()=>{
  let release:(v:any)=>void=()=>{};const delayed=new Promise(r=>release=r)
  mock.mockImplementation(async path=>path==='/bootstrap'?{project:{},projects:[],counts:{},capabilities:[],limitations:[]}:path==='/apps'?[{id:'app-1',name:'Existing app',kind:'fixed',status:'draft',revision:1}]:path==='/tasks'?await delayed:[])
  const v=mount();await flush();route('apps');await flush();expect(text(v.root)).toContain('Existing app')
  route('tasks');await flush();expect(v.errors).toEqual([]);expect(text(v.root)).not.toContain('Existing app')
  release([{id:'task-1',name:'Actual task',status:'succeeded',nodes:[],actual_units:0}]);await flush();expect(text(v.root)).toContain('Actual task');expect(v.errors).toEqual([])
 })
 it('ignores a previous module list that arrives after the next module is active',async()=>{
  let release:(v:any)=>void=()=>{};const delayed=new Promise(r=>release=r)
  mock.mockImplementation(async path=>path==='/bootstrap'?{project:{},projects:[],counts:{},capabilities:[],limitations:[]}:path==='/apps'?await delayed:path==='/tasks'?[{id:'task-1',name:'Current task',status:'succeeded',nodes:[],actual_units:0}]:[])
  const v=mount();await flush();route('apps');await flush();route('tasks');await flush();release([{id:'old-app',name:'Stale app',kind:'fixed',status:'draft'}]);await flush();expect(text(v.root)).toContain('Current task');expect(text(v.root)).not.toContain('Stale app');expect(v.errors).toEqual([])
 })
})


describe('focused work modes',()=>{
 it('keeps an imported analysis input ready for AI without an automatic unsaved flow',async()=>{
  location.hash='#/platform/scenes';mock.mockImplementation(async path=>path==='/bootstrap'?{project:{id:'local'},projects:[],counts:{},capabilities:[],limitations:[]}:path==='/assets'?[{id:'a',name:'Imported raster',type:'raster'}]:[])
  const v=mount();await flush();pendingWorkspaceIntent.value={action:'flow',asset_id:'a'};await flush()
  expect(text(v.root)).toContain('已选为分析输入');expect(text(v.root)).not.toContain('有未保存修改');expect(platformContext.value.asset_id).toBe('a');expect(platformContext.value.asset_name).toBe('Imported raster');expect(platformContext.value.scene_dirty).not.toBe(true);expect(v.errors).toEqual([])
 })
 it('shows only published metadata and no editing actions in application use',async()=>{
  workMode.value='use';location.hash='#/platform/apps'
  mock.mockImplementation(async path=>path==='/bootstrap'?{project:{id:'local'},projects:[],counts:{},capabilities:[],limitations:[]}:path==='/apps'?[{id:'a',name:'Unpublished title',status:'published',available:true,revision:3,published_summary:{name:'Live title',revision:1,kind:'fixed',layout:'map'}},{id:'b',name:'Hidden draft',status:'draft',available:false}]:[])
  const v=mount();await flush();expect(text(v.root)).toContain('Live title');expect(text(v.root)).not.toContain('Unpublished title');expect(text(v.root)).not.toContain('Hidden draft');expect(text(v.root)).not.toContain('编辑配置');expect(text(v.root)).not.toContain('新建应用');expect(text(v.root)).toContain('行业专题');expect(v.errors).toEqual([])
 })
 it('keeps a new flow when leaving is cancelled and clears it after confirmed leave',async()=>{
  location.hash='#/platform/scenes';const v=mount();await flush();click(v.root,'新建流程');await flush();vi.mocked(window.confirm).mockReturnValue(false)
  expect(canLeaveWorkspace()).toBe(false);await flush();expect(text(v.root)).toContain('有未保存修改');vi.mocked(window.confirm).mockReturnValue(true);expect(canLeaveWorkspace()).toBe(true);await flush();expect(text(v.root)).not.toContain('有未保存修改');expect(v.errors).toEqual([])
 })
 it('opens an imported asset in the current route when an explicit intent arrives',async()=>{
  location.hash='#/platform/assets';mock.mockImplementation(async path=>path==='/bootstrap'?{project:{id:'local'},projects:[],counts:{},capabilities:[],limitations:[]}:path==='/assets/a'?{id:'a',name:'Imported asset detail',type:'vector',source:'Test'}:[])
  const v=mount();await flush();pendingWorkspaceIntent.value={action:'asset',asset_id:'a'};await flush();expect(mock).toHaveBeenCalledWith('/assets/a');expect(text(v.root)).toContain('Imported asset detail');expect(pendingWorkspaceIntent.value).toBe(null);expect(v.errors).toEqual([])
 })
})
const emptyMeter=()=>({settings:{revision:1,monthly_token_budget:null,reservation_tokens:16000,alert_percent:80,block_on_limit:true},summary:{confirmed_calls:0,unknown_calls:1,known_total_tokens:0,input_tokens:null,output_tokens:null,cached_input_tokens:null,reserved_tokens:0,unresolved_tokens:16000,remaining_tokens:null,reference_costs:[],unpriced_calls:1},events:[{id:'call1',request_id:'req1',model:'test-model',operation:'proposal',status:'failed',usage_status:'missing',input_tokens:null,output_tokens:null,total_tokens:null,cached_input_tokens:null,unresolved_tokens:16000}],models:['test-model'],prices:[]})
describe('token metering controls',()=>{
 it('queries the selected month on first load and preserves unknown receipts',async()=>{
  mock.mockResolvedValue(emptyMeter());const v=mount(TokenMetering);await flush();const path=mock.mock.calls[0][0];expect(path).toMatch(/^\/metering\?period=\d{4}-\d{2}$/);expect(text(v.root)).toContain('暂无回执');expect(text(v.root)).toContain('回执待核');expect(text(v.root)).toContain('16,000');expect(v.errors).toEqual([])
 })
 it('keeps export on the applied query until the edited filter has been loaded',async()=>{
  mock.mockResolvedValue(emptyMeter());const v=mount(TokenMetering);await flush();const month=find(v.root,n=>n.tag==='input'&&n.props.type==='month')!;const before=find(v.root,n=>n.tag==='a'&&text(n)==='导出用量明细')!.props.href;(month.props['onUpdate:modelValue'] as (v:string)=>void)('2025-03');await flush();expect(find(v.root,n=>n.tag==='a'&&text(n)==='导出用量明细')!.props.href).toBe(before);click(v.root,'查询');await flush();expect(mock.mock.calls.at(-1)![0]).toBe('/metering?period=2025-03');expect(find(v.root,n=>n.tag==='a'&&text(n)==='导出用量明细')!.props.href).toContain('period=2025-03');expect(v.errors).toEqual([])
 })
 it('protects unsaved price configuration when navigation is cancelled',async()=>{
  mock.mockResolvedValue(emptyMeter());const v=mount(TokenMetering);await flush();click(v.root,'价格版本');await flush();const model=find(v.root,n=>n.tag==='input'&&n.props.placeholder==='填写回执中的准确模型标识')!;(model.props['onUpdate:modelValue'] as (v:string)=>void)('model-x');await flush();vi.mocked(window.confirm).mockReturnValue(false);expect(canLeaveWorkspace()).toBe(false);expect(text(v.root)).toContain('保存新价格版本');expect(v.errors).toEqual([])
 })
})


describe('project settings protection',()=>{
 it('protects both current project changes and a new project name',async()=>{
  workMode.value='manage';location.hash='#/platform/settings';mock.mockImplementation(async path=>path==='/bootstrap'?{project:{id:'local',name:'Original project',node_quota:10000,concurrency:3,valid_until:''},projects:[],counts:{},capabilities:[],limitations:[]}:[])
  const v=mount();await flush();const current=find(v.root,n=>n.tag==='input'&&n.value==='Original project')!;expect(current).toBeDefined();(current.props['onUpdate:modelValue'] as (v:string)=>void)('Changed project');await flush();vi.mocked(window.confirm).mockReturnValue(false);expect(canLeaveWorkspace()).toBe(false);click(v.root,'刷新');await flush();expect(current.value).toBe('Changed project')
  vi.mocked(window.confirm).mockReturnValue(true);expect(canLeaveWorkspace()).toBe(true);await flush();const create=find(v.root,n=>n.tag==='input'&&n.props.placeholder==='如：某地市水利专题')!;(create.props['onUpdate:modelValue'] as (v:string)=>void)('Unsaved new project');await flush();vi.mocked(window.confirm).mockReturnValue(false);expect(canLeaveWorkspace()).toBe(false);expect(v.errors).toEqual([])
 })
 it('does not duplicate the metering query with a page-header refresh',async()=>{
  workMode.value='manage';location.hash='#/platform/usage';mock.mockImplementation(async path=>path==='/bootstrap'?{project:{id:'local'},projects:[],counts:{},capabilities:[],limitations:[]}:path==='/usage-summary'?{events:[]}:path.startsWith('/metering?')?emptyMeter():[])
  const v=mount();await flush();expect(find(v.root,n=>n.tag==='button'&&text(n)==='刷新')).toBeUndefined();expect(find(v.root,n=>n.tag==='button'&&text(n)==='查询')).toBeDefined();expect(v.errors).toEqual([])
 })
})
