import { beforeEach, describe, expect, it, vi } from 'vitest'
import { MapCopilot } from '../workspaces/map-copilot.js'

const preview = (overrides: Record<string, unknown> = {}) => ({
 id:'plan-a',schema_version:'1.0',status:'ready',question:'统计当前图层对象数，先不要运行',
 execution_question:'统计当前图层对象数',context:{dataset_id:'data-a'},plan_hash:'f'.repeat(64),
 executable:true,title:'对象数量汇总',summary:'核对输入后运行',missing_fields:[],blocking_gaps:[],
 steps:[{id:'count',name:'统计数量',description:'按已选择的上传数据统计'}],
 tool:{id:'layer_summary',name:'图层统计',version:'1',inputs:{dataset_id:'data-a'}},
 input_versions:[{kind:'dataset',id:'data-a',sha256:'a'.repeat(64)}],limitations:[],
 created_at:'2026-11-30T08:00:00Z',question_id:null,not_executed:true,...overrides,
})
function harness() {
 const c:any=Object.create(MapCopilot.prototype)
 Object.assign(c,{api:vi.fn(),render:vi.fn(),refreshBody:vi.fn(),toast:vi.fn(),onTab:vi.fn(),onEditPrompt:vi.fn(),
  notify:vi.fn(),fetchExecution:vi.fn(),applyMap:vi.fn(),startPolling:vi.fn(),revealAnswer:vi.fn(),
  ready:true,busy:false,selected:null,tab:'chat',draft:'',questions:[],area:null,applicationDrafts:{},applications:[],
  userDatasets:[{id:'data-a',name:'客户台账',feature_count:2}],pendingRequest:null,pendingExecution:null,
  previewPlan:null,previewBody:null,planRevision:0,planError:'',planStale:false,submissionError:'',
  element:{querySelector:vi.fn(()=>null)},querySource:vi.fn(()=>null),currentAtlasProduct:vi.fn(()=>null)})
 return c
}
beforeEach(()=>{
 const values=new Map<string,string>()
 vi.stubGlobal('localStorage',{getItem:(key:string)=>values.get(key)||null,setItem:(key:string,value:string)=>values.set(key,value)})
})

describe('assistant planning before execution',()=>{
 it('a natural language planning-only request creates a preview and no task',async()=>{
  const c=harness();c.area={name:'范围',bbox:[113,30,113.01,30.01]};c.api.mockResolvedValue(preview({context:{dataset_id:'data-a',bbox:c.area.bbox}}))
  await c.ask('统计当前图层对象数，先不要运行',undefined,{fresh:true,context:{dataset_id:'data-a'}})
  expect(c.api).toHaveBeenCalledTimes(1)
  expect(c.api.mock.calls[0][0]).toBe('/assistant/plans')
  expect(c.api.mock.calls[0][1].body).toMatchObject({question:'统计当前图层对象数，先不要运行',context:{dataset_id:'data-a',bbox:[113,30,113.01,30.01]}})
  expect(c.questions).toEqual([]);expect(c.previewPlan.not_executed).toBe(true)
  expect(c.onEditPrompt).toHaveBeenCalledWith('统计当前图层对象数，先不要运行',{dataset_id:'data-a',bbox:[113,30,113.01,30.01]})
 })
 it('explicit confirmation submits exactly the reviewed plan hash and follows its receipt',async()=>{
  const c=harness();c.acceptPlan(preview(),{question:'统计数量',context:{dataset_id:'data-a'}})
  c.api.mockResolvedValue({id:'question-a',status:'processing',question:'统计数量',context:{dataset_id:'data-a'}})
  await c.executePlan()
  expect(c.api).toHaveBeenCalledWith('/assistant/plans/plan-a/execute',{method:'POST',body:{confirmed:true,plan_hash:'f'.repeat(64)}})
  expect(c.selected.id).toBe('question-a');expect(c.previewPlan).toBeNull();expect(c.startPolling).toHaveBeenCalled()
 })
 it('missing inputs and stale conditions prevent confirmation requests',async()=>{
  const c=harness();c.acceptPlan(preview({status:'needs_data',executable:false,missing_fields:['dataset_id']}),{})
  await c.executePlan();expect(c.api).not.toHaveBeenCalled()
  c.acceptPlan(preview(),{});c.markPlanContextChanged();await c.executePlan();expect(c.api).not.toHaveBeenCalled()
  expect(c.planView()).toContain('data-mc-action="plan-run" disabled')
 })
 it('confirmation retry preserves the same immutable plan instead of submitting a new question',async()=>{
  const c=harness();c.acceptPlan(preview(),{question:'统计数量'})
  c.api.mockRejectedValueOnce(Error('timeout')).mockResolvedValueOnce({id:'question-a',status:'processing',question:'统计数量',context:{}})
  await c.executePlan();expect(c.pendingExecution.id).toBe('plan-a')
  await c.act('retry-submission',{})
  expect(c.api.mock.calls.map((args:any[])=>args[0])).toEqual(['/assistant/plans/plan-a/execute','/assistant/plans/plan-a/execute'])
  expect(c.api.mock.calls[0][1].body).toEqual(c.api.mock.calls[1][1].body)
 })
 it('failed generation for a changed request cannot run the old visible plan',async()=>{
  const c=harness();c.acceptPlan(preview(),{question:'旧需求'})
  c.api.mockRejectedValue(Error('offline'));await c.ask('新需求，先不要运行',undefined,{fresh:true})
  expect(c.planStale).toBe(true);c.api.mockClear();await c.executePlan();expect(c.api).not.toHaveBeenCalled()
 })
 it('a natural language retry returns to planning and does not call the legacy run endpoint',async()=>{
  const c=harness();c.selected={id:'old',status:'failed',question:'统计当前图层数量',capability_id:'user_vector_analysis',context:{dataset_id:'data-a'}}
  c.api.mockResolvedValue(preview());await c.act('retry',{})
  expect(c.api.mock.calls[0][0]).toBe('/assistant/plans')
  expect(c.api.mock.calls[0][1].body.context.dataset_id).toBe('data-a')
 })
 it('escapes user and service strings throughout preview markup',()=>{
  const c=harness();c.acceptPlan(preview({question:'<img src=x onerror=alert(1)>',title:'<script>x</script>',steps:[{name:'<svg>',description:'<img>'}],blocking_gaps:['<img>']}),{})
  const html=c.planView();expect(html).not.toContain('<img');expect(html).not.toContain('<script>');expect(html).toContain('&lt;img')
 })
 it('read-only replies show the frozen explanation and require confirmation without claiming computation',()=>{
  const c=harness();c.acceptPlan(preview({read_only:true,tool:{id:'model_reply',name:'业务说明',inputs:{}},summary:'已有能力说明\n可导入数据生成方案。'}),{})
  const html=c.planView();expect(html).toContain('业务说明 · 待确认');expect(html).toContain('未启动计算');expect(html).toContain('已有能力说明<br>可导入数据生成方案。')
  expect(html).toContain('保存答复');expect(html).not.toContain('确认并运行');expect(c.api).not.toHaveBeenCalled()
  c.previewPlan.tool.id='source_quality';expect(c.planView()).toContain('确认查看')
 })
 it('a late preview cannot replace a subsequently selected historical task',async()=>{
  const c=harness();let resolve!:(value:unknown)=>void;c.api.mockReturnValueOnce(new Promise(r=>{resolve=r}))
  const pending=c.ask('统计当前图层数量',undefined,{fresh:true,context:{dataset_id:'data-a'}})
  await c.selectQuestion({id:'historical',status:'answered',question:'历史任务',context:{}},{fit:false})
  resolve(preview());await pending;expect(c.selected.id).toBe('historical');expect(c.previewPlan).toBeNull()
 })
 it('a condition change during generation discards the late preview',async()=>{
  const c=harness();let resolve!:(value:unknown)=>void;c.api.mockReturnValueOnce(new Promise(r=>{resolve=r}))
  const pending=c.ask('统计当前图层数量',undefined,{fresh:true,context:{dataset_id:'data-a'}})
  c.markPlanContextChanged('已切换输入数据');resolve(preview());await pending
  expect(c.previewPlan).toBeNull();expect(c.planError).toBe('已切换输入数据');expect(c.onEditPrompt).not.toHaveBeenCalled()
 })
 it('the first prompt waits for a single shared initialization before planning',async()=>{
  const c=harness();c.ready=false;let finish!:()=>void
  c.loadWorkspace=vi.fn(()=>new Promise<void>(resolve=>{finish=()=>{c.ready=true;resolve()}}))
  c.api.mockResolvedValue(preview())
  const load=c.load(),ask=c.ask('统计当前图层数量',undefined,{fresh:true,context:{dataset_id:'data-a'}})
  expect(c.loadWorkspace).toHaveBeenCalledTimes(1);expect(c.api).not.toHaveBeenCalled()
  finish();await Promise.all([load,ask]);expect(c.api).toHaveBeenCalledTimes(1);expect(c.previewPlan.id).toBe('plan-a')
 })
 it('opening an industry scenario waits for initialization and resolves the correct industry',async()=>{
  const c=harness();c.ready=false;c.applicationId='old-tool';c.sceneSelection=[]
  c.sceneWorkflow={prepare:vi.fn(),errors:{}};c.agricultureAtlas={selectedId:'old-atlas',act:vi.fn()}
  c.load=vi.fn(async()=>{c.ready=true})
  await c.openIndustryScenario('farmland')
  expect(c.load).toHaveBeenCalledTimes(1);expect(c.sceneWorkflow.prepare).toHaveBeenCalledWith('farmland')
  expect(c.agricultureAtlas.act).toHaveBeenCalledWith('atlas-back')
  expect(c.sceneModule).toBe('agriculture');expect(c.sceneId).toBe('farmland');expect(c.tab).toBe('applications')
  expect(c.applicationId).toBeNull();expect(c.sceneSelection).toContain('farmland')
  expect(JSON.parse(localStorage.getItem('geoai-scene-module')!)).toBe('agriculture')
 })
 it('scenario preparation errors stay attached to their scenario and unknown entries are rejected',async()=>{
  const c=harness();c.sceneWorkflow={prepare:vi.fn().mockRejectedValue(Error('数据服务未连接')),errors:{}}
  await c.openIndustryScenario('farmland');expect(c.sceneWorkflow.errors.farmland).toBe('数据服务未连接')
  await expect(c.openIndustryScenario('does-not-exist')).rejects.toThrow('该行业场景不存在')
  expect(c.sceneWorkflow.prepare).toHaveBeenCalledTimes(1)
 })
 it('crop research uses its existing research workspace instead of ledger preparation',async()=>{
  const c=harness();c.sceneWorkflow={prepare:vi.fn(),errors:{}};c.agriResearch={load:vi.fn()}
  await c.openIndustryScenario('crop_research')
  expect(c.agriResearch.load).toHaveBeenCalledTimes(1);expect(c.sceneWorkflow.prepare).not.toHaveBeenCalled()
 })
 it('reusing a reference template preserves its source and only generates a plan',async()=>{
  const c=harness();c.shortcuts=[{id:'template-a',question:'这个结果的来源',capability_id:'source_quality',context:{dataset_id:'data-a'},source_question_id:'original-answer'}]
  c.api.mockResolvedValue(preview({context:{dataset_id:'data-a',reference_question_id:'original-answer'}}))
  await c.reuseShortcut('template-a')
  expect(c.api).toHaveBeenCalledTimes(1);expect(c.api.mock.calls[0][0]).toBe('/assistant/plans')
  expect(c.api.mock.calls[0][1].body).toMatchObject({capability_id:'source_quality',context:{dataset_id:'data-a',reference_question_id:'original-answer'}})
  expect(c.shortcuts[0].context).toEqual({dataset_id:'data-a'})
 })
 it('a template opened before initialization loads its saved definition before previewing',async()=>{
  const c=harness();c.ready=false;c.load=vi.fn(async()=>{c.ready=true});c.ask=vi.fn()
  const template={id:'template-a',question:'统计当前图层数量',capability_id:'user_vector_analysis',context:{dataset_id:'data-a'},source_question_id:'original-answer'}
  c.api.mockResolvedValue([template]);await c.reuseShortcut('template-a')
  expect(c.load).toHaveBeenCalledTimes(1);expect(c.api).toHaveBeenCalledWith('/assistant/shortcuts')
  expect(c.ask).toHaveBeenCalledWith(template.question,template.capability_id,{fresh:true,context:{dataset_id:'data-a'}})
  expect(c.ask.mock.calls[0][2].context).not.toBe(template.context)
 })
 it('top composer source followups retain the selected answer when explicit context is present',async()=>{
  const c=harness();c.area={name:'新范围',bbox:[113,30,113.01,30.01]}
  c.selected={id:'original-answer',status:'answered',question:'统计数量',binding:{task_id:'task-original'},context:{dataset_id:'data-a'}}
  c.api.mockResolvedValue(preview({context:{reference_question_id:'original-answer'}}))
  await c.ask('这个结果的来源',undefined,{context:{}})
  expect(c.api.mock.calls[0][1].body.context).toEqual({reference_question_id:'original-answer'})
  expect(c.api.mock.calls[0][0]).toBe('/assistant/plans')
 })
})
