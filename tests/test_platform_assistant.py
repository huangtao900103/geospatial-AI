"""Unified assistant tests use isolated projects and explicit synthetic model receipts."""
import base64
import copy
import json
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from backend.server import Workspace
from backend.core.geo_services import GeoError
from backend.integrations.codex_gateway import CodexGatewayError
from backend.workflows.platform_assistant import route_question


class ChatGateway:
    enabled = True
    model = 'synthetic-test-model'
    provider = 'synthetic-fixture'
    def __init__(self): self.calls = []; self.error = None
    def complete(self, payload, schema, cancel=None):
        self.calls.append(copy.deepcopy(payload))
        if self.error: raise self.error
        return {'output': {'answer': '合成测试回复：光谱指数用于描述波段关系，不是作物权属认定。'},
                'metadata': {'provider': self.provider, 'model': self.model,
                             'usage': {'input_tokens': 80, 'cached_input_tokens': 10, 'output_tokens': 20}}}
    def status(self, refresh=False): return {'provider': self.provider, 'enabled': True, 'available': True, 'model': self.model, 'inference_verified': False}
    def close(self): pass


class AssistantRoutingTests(unittest.TestCase):
    def test_explanation_never_becomes_remote_execution(self):
        for question in ('NDVI是什么？', '解释如何计算NDVI', '怎么理解遥感', 'NDWI和NDVI有什么区别'):
            self.assertEqual(route_question(question), 'general')
        self.assertEqual(route_question('对所选影像计算NDVI'), 'remote_sensing')
        self.assertEqual(route_question('统计所选数据数量'), 'workflow')
        self.assertEqual(route_question('分析一下'), 'workflow')
        self.assertEqual(route_question('查看我的任务进度'), 'platform')
        self.assertEqual(route_question('查看本项目剩余Token预算'), 'platform')
        self.assertEqual(route_question('运行遥感任务', 'general'), 'general')


class PlatformAssistantTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.store = Workspace(self.root / 'workspace.db', node_delay=0); self.p = self.store.platform
        self.gateway = ChatGateway(); self.store.model_gateway.close(); self.store.model_gateway = self.gateway
    def tearDown(self): self.store.close(); self.temp.cleanup()
    def post(self, path, body, project='local'): return self.p.route('POST', path.split('/'), {}, body, project)
    def get(self, path, project='local'): return self.p.route('GET', path.split('/'), {}, {}, project)
    def send(self, question, project='local', **values):
        return self.post('assistant/messages', {'question': question, 'request_id': uuid.uuid4().hex, **values}, project)
    def vector(self, project='local'):
        asset = {'id': 'asset_'+uuid.uuid4().hex, 'project_id': project, 'name': '合成乡镇地块', 'type': 'vector', 'version': 1,
                 'geojson': {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'id': '1', 'geometry': {'type': 'Point', 'coordinates': [113, 30]}, 'properties': {'乡镇': '测试镇', '面积': 7}}]}}
        self.p.put('asset', asset); return asset
    def test_general_calls_metered_model_and_preserves_conversation(self):
        a = self.send('NDVI是什么', mode='general')
        self.assertEqual(a['status'], 'answered'); self.assertEqual(a['route'], 'general')
        self.assertEqual(a['usage']['total_tokens'], 100); self.assertEqual(len(self.gateway.calls), 1)
        self.assertEqual(self.p.all('task'), []); self.assertEqual(self.p.all('proposal'), [])
        b = self.send('再简短一点', conversation_id=a['conversation_id'], mode='general')
        self.assertEqual(self.gateway.calls[-1]['history'][0]['question'], 'NDVI是什么')
        conversation = self.get('assistant/conversations/'+a['conversation_id'])
        self.assertEqual(len(conversation['turns']), 2); self.assertEqual(conversation['turn_count'], 2)
        self.assertNotIn('_request_hash', json.dumps(conversation))
        self.assertEqual(len(self.get('assistant/conversations')), 1)
    def test_disabled_general_is_honest_and_does_not_fabricate_usage(self):
        self.gateway.enabled = False
        a = self.send('NDVI是什么', mode='general')
        self.assertEqual(a['status'], 'failed'); self.assertEqual(a['error_code'], 'CODEX_DISABLED')
        self.assertIn('尚未启用', a['answer']); self.assertEqual(self.gateway.calls, [])
        self.assertNotIn('usage', a); self.assertEqual(self.p.metering.report('local')['events'], [])
    def test_model_failure_finishes_pending_step(self):
        self.gateway.error = CodexGatewayError('CODEX_EXECUTION_FAILED', '模型进程未完成')
        a = self.send('解释光谱指数')
        self.assertEqual(a['status'], 'failed'); self.assertFalse(any(s['status']=='pending' for s in a['steps']))
        self.assertEqual(self.p.metering.report('local')['events'][0]['usage_status'], 'missing')
    def test_real_project_query_works_without_model(self):
        self.gateway.enabled = False; self.vector()
        a = self.send('查看本项目已导入数据')
        self.assertEqual(a['route'], 'platform'); self.assertEqual(a['status'], 'answered')
        self.assertIn('1份', a['answer']); self.assertIn('合成乡镇地块', a['answer'])
        self.assertEqual(self.gateway.calls, []); self.assertEqual(a['actions'][0]['hash'], '#/platform/assets')
    def test_project_scope_blocks_foreign_conversation_and_assets(self):
        other = self.post('projects', {'name': '隔离测试项目'})['id']; asset = self.vector(); a = self.send('解释NDVI')
        with self.assertRaises(GeoError): self.get('assistant/conversations/'+a['conversation_id'], other)
        with self.assertRaises(GeoError): self.send('继续', project=other, conversation_id=a['conversation_id'])
        with self.assertRaises(GeoError): self.send('统计数量', project=other, context={'asset_id': asset['id']})
        self.assertEqual(self.get('assistant/conversations', other), [])
    def test_request_idempotency_does_not_call_model_twice(self):
        body = {'question': '解释NDVI', 'request_id': 'synthetic-request-one'}
        a = self.post('assistant/messages', body); b = self.post('assistant/messages', body)
        self.assertEqual(a, b); self.assertEqual(len(self.gateway.calls), 1)
        with self.assertRaises(GeoError): self.post('assistant/messages', {**body, 'question': '改成NDWI'})
    def test_vague_analysis_requests_clarification_without_guessing(self):
        a = self.send('分析一下'); self.assertEqual(a['status'], 'needs_input'); self.assertIn('分析目标', a['missing_fields'])
        self.assertEqual(self.gateway.calls, []); self.assertEqual(self.p.all('task'), [])
    def test_workflow_draft_does_not_execute(self):
        self.gateway.enabled = False; asset = self.vector()
        a = self.send('对所选数据缓冲500米后统计数量', context={'asset_id': asset['id']})
        self.assertEqual(a['route'], 'workflow'); self.assertEqual(a['status'], 'awaiting_confirmation')
        self.assertEqual([n['atom'] for n in a['proposal']['draft']['nodes']], ['A01', 'A05', 'A08', 'A12'])
        self.assertEqual(self.p.all('task'), [])
    def test_selected_agricultural_table_routes_to_real_field_statistics(self):
        self.gateway.enabled = False; asset = self.vector()
        a = self.send('按乡镇统计农田面积，单位为亩', context={'asset_id': asset['id']})
        self.assertEqual(a['route'], 'workflow'); self.assertEqual(a['status'], 'awaiting_confirmation')
        stats = next(n for n in a['proposal']['draft']['nodes'] if n['atom']=='A08')
        self.assertEqual(stats['params']['group_by'], '乡镇'); self.assertEqual(stats['params']['value_field'], '面积')
        self.assertEqual(stats['params']['unit'], '亩'); self.assertEqual(stats['params']['aggregation'], 'sum')
    def test_area_request_without_unit_is_not_replaced_by_object_count(self):
        self.gateway.enabled = False; asset = self.vector()
        a = self.send('按乡镇统计农田面积', context={'asset_id': asset['id']})
        self.assertEqual(a['status'], 'needs_input'); self.assertTrue(any('unit' in x for x in a['proposal']['gaps']))
    def test_cancel_stops_actual_model_and_does_not_save_pending_proposal(self):
        started = threading.Event()
        class Slow(ChatGateway):
            def complete(self, payload, schema, cancel=None):
                started.set(); cancel.wait(3)
                raise CodexGatewayError('CODEX_CANCELLED', '已停止')
        self.store.model_gateway = Slow(); result = []
        worker = threading.Thread(target=lambda: result.append(self.post('assistant/messages', {'question':'解释NDVI','request_id':'cancel-request-one'})))
        worker.start(); self.assertTrue(started.wait(2))
        self.assertTrue(self.post('assistant/requests/cancel-request-one/cancel', {})['cancel_requested'])
        worker.join(4); self.assertFalse(worker.is_alive()); self.assertEqual(result[0]['status'], 'cancelled')
        self.assertFalse(any(s['status']=='pending' for s in result[0]['steps']))
    def test_professional_plan_is_scoped_and_persists_task_for_resume(self):
        self.gateway.enabled=False
        plan={'id':'assistantplan_fixture','plan_hash':'frozen-test-hash','title':'合成遥感方案','summary':'等待确认','executable':True,'status':'ready','steps':[]}
        task={'id':'question_fixture','status':'processing','progress':0,'message':'合成任务，仅接口测试'}
        with patch.object(self.store.assistant_plans,'create',return_value=plan), patch.object(self.store.assistant_plans,'execute',return_value=task) as execute:
            a=self.send('对所选范围计算NDVI',context={'bbox':[113,30,113.01,30.01]})
            self.assertEqual(a['status'],'awaiting_confirmation'); self.assertEqual(self.p.all('task'),[])
            with self.assertRaises(GeoError):self.post('assistant/plans/'+plan['id']+'/execute',{'confirmed':True,'plan_hash':'wrong'})
            with self.assertRaises(Exception):self.post('assistant/plans/not-bound/execute',{'confirmed':True,'plan_hash':'anything'})
            self.post('assistant/plans/'+plan['id']+'/execute',{'confirmed':True,'plan_hash':plan['plan_hash']})
            self.assertEqual(execute.call_count,1)
        with patch.object(self.store.assistant,'get',return_value={**task,'status':'answered','answer':{'summary':'合成完成'}}):
            conv=self.get('assistant/conversations/'+a['conversation_id']); self.assertEqual(conv['turns'][0]['professional_task']['status'],'answered')
        other=self.post('projects',{'name':'另一项目'})['id']
        with self.assertRaises(GeoError):self.get('assistant/tasks/'+task['id'],other)
    def raster_asset(self,project='local'):
        asset={'id':'asset_'+uuid.uuid4().hex,'project_id':project,'name':'合成多波段影像','type':'raster','version':1,'raster':{'bands':4,'crs':'EPSG:4326'}}
        self.p.put('asset',asset);return asset
    def test_spectral_missing_bands_then_conversation_clarification(self):
        self.gateway.enabled=False;asset=self.raster_asset()
        a=self.send('对所选影像计算NDVI',context={'asset_id':asset['id']})
        self.assertEqual(a['route'],'remote_sensing');self.assertEqual(a['status'],'needs_input')
        self.assertTrue(any('red_band' in x for x in a['proposal']['gaps']))
        b=self.send('红光第3波段，近红外第4波段',conversation_id=a['conversation_id'],context={'asset_id':asset['id']})
        self.assertEqual(b['status'],'awaiting_confirmation');self.assertEqual(b['route'],'remote_sensing')
        self.assertEqual([n['atom'] for n in b['proposal']['draft']['nodes']],['A01','A13','A12'])
        params=b['proposal']['draft']['nodes'][1]['params']
        self.assertEqual(params,{'index':'NDVI','red_band':3,'nir_band':4});self.assertEqual(self.p.all('task'),[])
    def test_spectral_is_project_scoped_and_preserves_selected_bbox(self):
        self.gateway.enabled=False;other=self.post('projects',{'name':'独立遥感项目'})['id'];asset=self.raster_asset(other)
        bbox=[113,30,113.01,30.01]
        a=self.send('计算NDVI，红光波段3，近红外波段4',project=other,context={'asset_id':asset['id'],'bbox':bbox})
        self.assertEqual(a['status'],'awaiting_confirmation')
        nodes=a['proposal']['draft']['nodes'];self.assertEqual([n['atom'] for n in nodes],['A01','A04','A13','A12'])
        self.assertEqual(nodes[1]['params']['bbox'],bbox);self.assertEqual(nodes[2]['inputs'],[nodes[1]['id']])
    def test_spectral_invalid_band_binding_stays_needs_input(self):
        self.gateway.enabled=False;asset=self.raster_asset()
        a=self.send('计算NDVI，红光第3波段，近红外第3波段',context={'asset_id':asset['id']})
        self.assertEqual(a['status'],'needs_input');self.assertTrue(any('同一波段' in x for x in a['proposal']['gaps']))
        b=self.send('计算NDVI，红光第3波段，近红外第9波段',context={'asset_id':asset['id']})
        self.assertEqual(b['status'],'needs_input');self.assertTrue(any('超出' in x for x in b['proposal']['gaps']))
    def test_spectral_index_is_not_a_crop_classifier_or_yield_model(self):
        self.gateway.enabled=False;asset=self.raster_asset()
        a=self.send('用NDVI识别水稻面积，红光第3波段，近红外第4波段',context={'asset_id':asset['id']})
        self.assertEqual(a['status'],'needs_input');self.assertNotIn('proposal',a)
        self.assertIn('不能直接认定',a['answer']);self.assertEqual(self.p.all('task'),[])
    def test_multiple_indices_are_not_silently_dropped(self):
        self.gateway.enabled=False;asset=self.raster_asset()
        a=self.send('同时计算NDVI与NDWI，红光第3波段，近红外第4波段',context={'asset_id':asset['id']})
        self.assertEqual(a['status'],'failed');self.assertEqual(a['error_code'],'SPECTRAL_INDEX_REQUIRED')

    def test_local_professional_creation_honors_pre_cancel(self):
        event=threading.Event();event.set()
        with self.assertRaises(GeoError) as error:self.store.assistant_plans.create({'question':'计算NDVI'},cancel=event)
        self.assertEqual(error.exception.code,'PLANNING_CANCELLED');self.assertEqual(self.store.assistant_plans.list(),[])

if __name__ == '__main__': unittest.main()
