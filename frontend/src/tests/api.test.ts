import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApiClient, ApiError } from '../services/api'
describe('typed API boundary', () => {
 it('preserves zero and null and submits same-origin JSON', async () => {
  const transport=vi.fn().mockResolvedValue(new Response(JSON.stringify({area:0,unknown:null})))
  const result=await createApiClient(transport)('/metrics',{method:'POST',body:{dataset_id:'d'}})
  expect(result).toEqual({area:0,unknown:null});expect(transport).toHaveBeenCalledWith('/api/metrics',expect.objectContaining({method:'POST',body:'{"dataset_id":"d"}'}))
 })
 it('retains server failure code without creating a substitute result', async () => {
  const client=createApiClient(vi.fn().mockResolvedValue(new Response(JSON.stringify({error:{code:'VERSION_CHANGED',message:'版本变化'}}),{status:409})))
  await expect(client('/analysis/a')).rejects.toMatchObject({code:'VERSION_CHANGED',status:409,message:'版本变化'})
 })
 it('rejects external and double-prefixed paths before network access', async () => {
  const transport=vi.fn(),client=createApiClient(transport)
  for(const path of ['https://example.test','//example.test','/api/analysis'])await expect(client(path)).rejects.toBeInstanceOf(ApiError)
  expect(transport).not.toHaveBeenCalled()
 })
 it('reports malformed responses as errors',async()=>{
  await expect(createApiClient(vi.fn().mockResolvedValue(new Response('not json')))('/health')).rejects.toMatchObject({code:'INVALID_RESPONSE'})
 })
 it('propagates caller cancellation',async()=>{
  const controller=new AbortController();controller.abort()
  const transport=vi.fn((_url,init)=>Promise.reject(init.signal.aborted?new DOMException('aborted','AbortError'):Error('bad')))
  await expect(createApiClient(transport)('/health',{signal:controller.signal})).rejects.toMatchObject({code:'CANCELLED'})
 })
})
describe('API timeout boundaries', () => {
 beforeEach(() => vi.useFakeTimers())
 afterEach(() => { vi.clearAllTimers(); vi.useRealTimers() })
 function pendingTransport() {
  let signal: AbortSignal
  const transport = vi.fn<typeof fetch>((_url, init) => {
   signal = init!.signal!
   return new Promise<Response>((_resolve, reject) => {
    signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true })
   })
  })
  return { transport, signal: () => signal }
 }
 it('allows POST planning beyond 12 seconds and cancels exactly at 310 seconds', async () => {
  const mock = pendingTransport()
  const result = createApiClient(mock.transport)('/assistant/plans', { method: 'POST', body: { prompt: '分析范围' } }).catch(error => error)
  await vi.advanceTimersByTimeAsync(12001)
  expect(mock.signal().aborted).toBe(false)
  await vi.advanceTimersByTimeAsync(297998)
  expect(mock.signal().aborted).toBe(false)
  await vi.advanceTimersByTimeAsync(1)
  expect(mock.signal().aborted).toBe(true)
  expect(await result).toBeInstanceOf(ApiError)
  expect(await result).toMatchObject({ code: 'TIMEOUT', status: 0, message: '请求超时，请稍后重试；未生成替代数据' })
  expect(vi.getTimerCount()).toBe(0)
 })
 it.each([
  { path: '/health', options: {} },
  { path: '/assistant/plans', options: { method: 'GET' as const } },
  { path: '/assistant/plans/plan-a', options: {} },
  { path: '/assistant/plans/plan-a/execute', options: { method: 'POST' as const } }
 ])('keeps the 12-second boundary for $path', async ({ path, options }) => {
  const mock = pendingTransport()
  const result = createApiClient(mock.transport)(path, options).catch(error => error)
  await vi.advanceTimersByTimeAsync(11999)
  expect(mock.signal().aborted).toBe(false)
  await vi.advanceTimersByTimeAsync(1)
  expect(mock.signal().aborted).toBe(true)
  expect(await result).toMatchObject({ code: 'TIMEOUT', status: 0, message: '请求超时，请稍后重试；未生成替代数据' })
  expect(vi.getTimerCount()).toBe(0)
 })
})
