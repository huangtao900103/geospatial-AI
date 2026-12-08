import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest'
import {createAssistantSession,permittedAssistantRoute,safeAssistantLink,taskRunning} from '../services/assistant'
import {platformApi,platformProject} from '../services/platform'
vi.mock('../services/platform',async()=>{const {ref}=await import('vue');let id=0;return {platformProject:ref('local'),platformApi:vi.fn(),requestId:()=>`request-${++id}`}})
const api=vi.mocked(platformApi)
beforeEach(()=>{api.mockReset();platformProject.value='local';api.mockResolvedValue([])})
afterEach(()=>vi.restoreAllMocks())
const deferred=()=>{let resolve:(v:any)=>void=()=>{};return {promise:new Promise<any>(r=>resolve=r),resolve:(v:any)=>resolve(v)}}
const turn={id:'turn-1',conversation_id:'conversation-1',project_id:'local',question:'解释NDVI',answer:'模型返回的解释',route:'general',provider:'test',status:'answered',steps:[],actions:[]}
describe('project-aware assistant conversation',()=>{
 it('sends the selected mode and captured project, then shows the real response',async()=>{
  api.mockImplementation(async path=>path==='/assistant/messages'?turn:[] as any)
  const session=createAssistantSession();session.mode.value='general';await session.send('解释NDVI',{bbox:[113,30,114,31]})
  expect(api).toHaveBeenCalledWith('/assistant/messages',expect.objectContaining({mode:'general',question:'解释NDVI',context:{bbox:[113,30,114,31]}}),expect.any(AbortSignal),'local')
  expect(session.turns.value[0].answer).toBe('模型返回的解释');expect(session.conversationId.value).toBe('conversation-1');expect(session.busy.value).toBe(false)
 })
 it('rejects a late response after switching projects and cancels the original project request',async()=>{
  const pending=deferred();api.mockImplementation(async path=>path==='/assistant/messages'?await pending.promise:[] as any)
  const session=createAssistantSession(),sending=session.send('解释NDVI');platformProject.value='another';session.reset();pending.resolve(turn);await sending
  expect(session.turns.value).toEqual([]);expect(session.conversationId.value).toBe('');expect(api.mock.calls.some(([path,,,_project])=>String(path).includes('/cancel')&&_project==='local')).toBe(true)
 })
 it('keeps an actual failure visible without making a model answer up',async()=>{
  api.mockImplementation(async path=>{if(path==='/assistant/messages')throw Error('模型进程未能启动');return [] as any})
  const session=createAssistantSession();await session.send('解释NDVI');expect(session.turns.value[0]).toMatchObject({status:'failed',answer:'模型进程未能启动'});expect(session.busy.value).toBe(false)
 })
 it('marks a proposal stale when its captured scope changes before reply',async()=>{
  api.mockImplementation(async path=>path==='/assistant/messages'?{...turn,route:'workflow',proposal:{id:'p'}}:[] as any)
  const session=createAssistantSession();await session.send('缓冲500米',{},()=>false);expect(session.turns.value[0].context_changed).toBe(true)
 })
 it('does not accept a response from a different project even if the service returns it',async()=>{
  api.mockImplementation(async path=>path==='/assistant/messages'?{...turn,project_id:'other'}:[] as any)
  const session=createAssistantSession();await session.send('当前数据');expect(session.turns.value[0].status).toBe('failed');expect(session.turns.value[0].answer).toContain('项目不一致')
 })
 it('keeps a cancelled response out of the current conversation when it arrives late',async()=>{
  const pending=deferred();api.mockImplementation(async path=>path==='/assistant/messages'?await pending.promise:{} as any)
  const session=createAssistantSession(),sending=session.send('解释NDVI');await session.stop();pending.resolve(turn);await sending
  expect(session.turns.value).toHaveLength(1);expect(session.turns.value[0].status).toBe('cancelled');expect(session.busy.value).toBe(false)
 })
 it('restores a historical production task and polls processing to answered',async()=>{
  api.mockImplementation(async path=>path==='/assistant/conversations/c1'?{id:'c1',turns:[{...turn,professional_task:{id:'q1',status:'processing'}}]}:path==='/assistant/tasks/q1'?{id:'q1',status:'answered',answer:{summary:'实际结果已完成'}}:[] as any)
  const session=createAssistantSession();await session.selectConversation('c1');for(let i=0;i<5;i++)await Promise.resolve()
  expect(taskRunning({status:'processing'})).toBe(true);expect(api).toHaveBeenCalledWith('/assistant/tasks/q1',undefined,undefined,'local');expect(session.taskStates.value['turn-1'].status).toBe('answered')
 })
 it('executes only the confirmed plan hash and rejects stale plans',async()=>{
  const session=createAssistantSession();const proposal={...turn,professional_plan:{id:'p1',executable:true,plan_hash:'frozen'}}
  api.mockResolvedValue({id:'q1',status:'processing'});await session.executeProfessional({...proposal,context_changed:true});expect(api).not.toHaveBeenCalled()
  await session.executeProfessional(proposal);expect(api).toHaveBeenCalledWith('/assistant/plans/p1/execute',{confirmed:true,plan_hash:'frozen'},undefined,'local');expect(session.taskStates.value['turn-1'].id).toBe('q1')
 })
 it('does not send into the old conversation while a different history conversation loads',async()=>{
  const selection=deferred();api.mockImplementation(async path=>path==='/assistant/conversations/new'?await selection.promise:[] as any)
  const session=createAssistantSession();session.conversationId.value='old';session.turns.value=[turn]
  const loading=session.selectConversation('new');await session.send('新的追问')
  expect(api.mock.calls.some(([path])=>path==='/assistant/messages')).toBe(false);expect(session.switchingConversation.value).toBe(true)
  selection.resolve({id:'new',turns:[]});await loading;expect(session.conversationId.value).toBe('new');expect(session.switchingConversation.value).toBe(false)
 })
 it('keeps a conversation switch alive when the history list is refreshed',async()=>{
  const selection=deferred();api.mockImplementation(async path=>path==='/assistant/conversations/new'?await selection.promise:[] as any)
  const session=createAssistantSession(),loading=session.selectConversation('new');await session.refreshHistory();selection.resolve({id:'new',turns:[turn]});await loading
  expect(session.conversationId.value).toBe('new');expect(session.switchingConversation.value).toBe(false)
 })
 it('discards a slow history response when a newer conversation is selected',async()=>{
  const first=deferred();api.mockImplementation(async path=>path==='/assistant/conversations/old'?await first.promise:{id:'new',turns:[turn]} as any)
  const session=createAssistantSession(),older=session.selectConversation('old');await session.selectConversation('new');first.resolve({id:'old',turns:[]});await older;expect(session.conversationId.value).toBe('new');expect(session.turns.value).toHaveLength(1)
 })
})
describe('assistant actions stay within registered interfaces',()=>{
 it('accepts registered routes and rejects URL or script injection',()=>{expect(permittedAssistantRoute('#/platform/assets')).toBe(true);expect(permittedAssistantRoute('javascript:alert(1)')).toBe(false);expect(permittedAssistantRoute('#/platform/not-real')).toBe(false);expect(permittedAssistantRoute('https://outside.test')).toBe(false)})
 it('offers only same-origin API download links',()=>{expect(safeAssistantLink('/api/production/tasks/123/files/result.tif')).toBe('/api/production/tasks/123/files/result.tif');expect(safeAssistantLink('//outside.test/a')).toBeUndefined();expect(safeAssistantLink('/api/\\outside.test/a')).toBeUndefined();expect(safeAssistantLink('javascript:alert(1)')).toBeUndefined()})
})
