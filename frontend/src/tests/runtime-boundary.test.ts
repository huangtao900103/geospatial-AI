import {beforeEach,describe,expect,it,vi} from 'vitest'
import {createPinia,setActivePinia} from 'pinia'
import {WorkspaceRuntime} from '../adapters/runtime'
import {platformProject} from '../services/platform'
import {api} from '../services/api'
vi.mock('../services/api',()=>({api:vi.fn()}))
beforeEach(()=>{setActivePinia(createPinia());platformProject.value='local';vi.mocked(api).mockReset()})
describe('legacy runtime project boundary',()=>{
 it('opens a real raster result using the project-scoped reprojected image',async()=>{
  const navigate=vi.fn(),runtime=new WorkspaceRuntime(navigate)
  vi.spyOn(runtime,'syncMap').mockResolvedValue()
  await runtime.showPlatformResult({id:'r1',project_id:'local',name:'NDVI',data:{raster:{index:'NDVI',map_bounds:[113,30,114,31]}}})
  const state=(runtime as any).contextState
  expect(state.externalGeoJSON.features).toEqual([])
  expect(state.externalMeta.production_result.image.url).toBe('/api/platform/files/results/r1/map-preview?project=local')
  expect(state.externalMeta.production_result.image.bounds).toEqual([113,30,114,31])
  expect(navigate).toHaveBeenCalledWith('map','map')
 })
 it('rejects a foreign project raster and missing map coordinates',async()=>{
  const runtime=new WorkspaceRuntime(()=>{})
  await expect(runtime.showPlatformResult({id:'r',project_id:'foreign',data:{raster:{index:'NDVI',map_bounds:[113,30,114,31]}}})).rejects.toThrow('当前项目')
  await expect(runtime.showPlatformResult({id:'r',data:{raster:{index:'NDVI',map_unavailable:'跨日期线'}}})).rejects.toThrow('跨日期线')
 })
 it('rejects a legacy assistant request from another project before sending it',async()=>{
  platformProject.value='other';const runtime=new WorkspaceRuntime(()=>{})
  await expect((runtime as any).request('/assistant/plans',{method:'POST'})).rejects.toThrow('本地参考项目')
  expect(api).not.toHaveBeenCalled()
 })
 it('discards an old project response that arrives after project switching',async()=>{
  let release:(value:any)=>void=()=>{};vi.mocked(api).mockReturnValue(new Promise(r=>release=r))
  const runtime=new WorkspaceRuntime(()=>{}),result=(runtime as any).request('/assistant/plans',{method:'POST'})
  platformProject.value='other';release({id:'old-plan'})
  await expect(result).rejects.toThrow('旧请求返回内容已忽略')
 })
 it('permits shared basemap configuration without exposing legacy project records',async()=>{
  platformProject.value='other';vi.mocked(api).mockResolvedValue({basemaps:[]})
  const runtime=new WorkspaceRuntime(()=>{})
  await expect((runtime as any).request('/map/config')).resolves.toEqual({basemaps:[]})
 })
 it('does not open a professional result in another project',async()=>{
  platformProject.value='other';const runtime=new WorkspaceRuntime(()=>{})
  await expect(runtime.showAssistantResult({id:'q',answer:{result_ref:{type:'analysis',task_id:'a'}}})).rejects.toThrow('本地参考项目')
  expect(api).not.toHaveBeenCalled()
 })
 it('discards a professional result if the active project changes during loading',async()=>{
  let release:(value:any)=>void=()=>{};vi.mocked(api).mockReturnValue(new Promise(r=>release=r))
  const navigate=vi.fn(),runtime=new WorkspaceRuntime(navigate)
  const result=runtime.showAssistantResult({id:'q',answer:{result_ref:{type:'analysis',task_id:'a'}}})
  platformProject.value='other';release({id:'a',algorithm_id:'test',geojson:{type:'FeatureCollection',features:[]}})
  await expect(result).rejects.toThrow('旧成果已忽略');expect(navigate).not.toHaveBeenCalled()
 })
})
