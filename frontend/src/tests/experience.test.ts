import {describe,it,expect,vi} from 'vitest'
import {workEntries,activeEntry,modeForRoute,registerNavigationGuard,canLeaveWorkspace} from '../services/experience'
describe('focused workspace navigation',()=>{
 it('keeps everyday work in three entrances and preserves production and operation destinations',()=>{
  expect(workEntries.use.map(i=>i.key)).toEqual(['map','apps','results'])
  for(const hash of ['#/platform/scenes','#/platform/capabilities','#/platform/assets','#/platform/schedules'])expect(modeForRoute(hash,'use')).toBe('produce')
  for(const hash of ['#/platform/usage','#/platform/reviews','#/platform/settings','#/integrations'])expect(modeForRoute(hash,'use')).toBe('manage')
  expect(modeForRoute('#/platform/apps','produce')).toBe('produce')
  expect(modeForRoute('#/platform/apps','use')).toBe('use')
 })
 it('maps legacy deep links back to the corresponding unified entrance',()=>{
  expect(activeEntry('#/map/operations','use')).toBe('apps')
  expect(activeEntry('#/map/applications','use')).toBe('apps')
  expect(activeEntry('#/map/history','use')).toBe('results')
  expect(activeEntry('#/platform/tasks','use')).toBe('results')
  expect(activeEntry('#/data','produce')).toBe('assets')
  expect(activeEntry('#/platform/capabilities','produce')).toBe('scenes')
  expect(activeEntry('#/platform/schedules','produce')).toBe('tasks')
 })
 it('honors a cancelled unsaved-work guard and unregisters it on component exit',()=>{
  const guard=vi.fn().mockReturnValue(false),remove=registerNavigationGuard(guard)
  expect(canLeaveWorkspace()).toBe(false);expect(guard).toHaveBeenCalledOnce()
  guard.mockReturnValue(true);expect(canLeaveWorkspace()).toBe(true)
  remove();guard.mockReturnValue(false);expect(canLeaveWorkspace()).toBe(true)
 })
})
