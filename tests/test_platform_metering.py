import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from backend.server import Workspace
from backend.core.geo_services import GeoError
from backend.integrations.codex_gateway import CodexGatewayError,normalize_usage,read_usage_receipt
from backend.workflows.platform_metering import month
from backend.workflows.platform_backup import export_project,restore_project
from backend.integrations.codex_planner import CodexPlanner

SCHEMA={'type':'object','properties':{'answer':{'type':'string'}},'required':['answer'],'additionalProperties':False}
class ReceiptGateway:
    enabled=True
    model='test-model'
    def __init__(self,usage=None,error=None):self.usage=usage;self.error=error;self.calls=0
    def complete(self,payload,schema,cancel=None):
        self.calls+=1
        if self.error:
            self.error.metadata={'usage':self.usage,'model':self.model,'request_sent':True};raise self.error
        return {'output':{'answer':'合成测试回执，非真实账单'},'metadata':{'provider':'fixture','model':self.model,'usage':self.usage}}

class MeteringTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=Workspace(self.root/'state.db',node_delay=0);self.p=self.store.platform;self.m=self.p.metering
    def tearDown(self):self.store.close();self.tmp.cleanup()
    def post(self,path,body,project='local'):return self.p.route('POST',path.split('/'),{},body,project)
    def get(self,query=None,project='local'):return self.p.route('GET',['metering'],query or {},{},project)
    def invoke(self,g,ident='one',project='local',payload=None):return self.m.complete(project,payload or {'question':'合成测试'},SCHEMA,request_id=ident,gateway=g)
    def settings(self,**kw):
        s=self.get()['settings'];return self.post('metering/settings',{'base_revision':s['revision'],**s,**kw})
    def price(self,**kw):return self.post('metering/prices',{'model':'test-model','currency':'CNY','input_per_million':2,'cached_input_per_million':1,'output_per_million':4,**kw})
    def test_exact_receipt_cache_not_double_counted_and_versioned_price(self):
        self.price();g=ReceiptGateway({'input_tokens':100,'cached_input_tokens':40,'output_tokens':20});r=self.invoke(g)
        e=self.get()['events'][0];self.assertEqual((e['uncached_input_tokens'],e['cached_input_tokens'],e['output_tokens'],e['total_tokens']),(60,40,20,120))
        self.assertAlmostEqual(e['reference_cost']['amount'],.00024);self.assertEqual(e['reference_cost']['price_version'],1)
        self.price(input_per_million=9);self.assertEqual(self.get()['events'][0]['reference_cost']['price_version'],1)
        self.assertEqual(r['metadata']['metering_event_id'],e['id']);self.assertNotIn('_meter_response',e)
    def test_missing_is_null_zero_is_real_zero_and_partial_is_not_priced(self):
        self.price();self.invoke(ReceiptGateway(),ident='missing');self.invoke(ReceiptGateway({'input_tokens':0,'cached_input_tokens':0,'output_tokens':0}),ident='zero')
        report=self.get();self.assertIsNone(report['summary']['total_tokens']);self.assertEqual(report['summary']['known_total_tokens'],0);self.assertEqual(report['summary']['unknown_calls'],1)
        missing=next(e for e in report['events'] if e['request_id']=='missing');self.assertIsNone(missing['input_tokens']);self.assertEqual(missing['unresolved_tokens'],16000)
        zero=next(e for e in report['events'] if e['request_id']=='zero');self.assertEqual(zero['total_tokens'],0);self.assertEqual(zero['reference_cost']['amount'],0)
        self.invoke(ReceiptGateway({'input_tokens':100,'output_tokens':10}),ident='partial');partial=self.get()['events'][0];self.assertEqual(partial['total_tokens'],110);self.assertIsNone(partial['cached_input_tokens']);self.assertIsNone(partial['reference_cost'])
    def test_budget_atomic_reservation_and_receipt_can_exceed_reservation(self):
        self.settings(monthly_token_budget=100,reservation_tokens=70);entered=threading.Event();release=threading.Event()
        class Delayed(ReceiptGateway):
            def complete(self,payload,schema,cancel=None):entered.set();release.wait(3);return super().complete(payload,schema,cancel)
        g=Delayed({'input_tokens':100,'cached_input_tokens':0,'output_tokens':40});errors=[]
        def run():
            try:self.invoke(g)
            except Exception as e:errors.append(e)
        worker=threading.Thread(target=run);worker.start();self.assertTrue(entered.wait(2))
        self.assertEqual(self.get()['summary']['reserved_tokens'],70)
        try:
            with self.assertRaises(CodexGatewayError) as e:self.invoke(ReceiptGateway(),ident='two')
            self.assertEqual(e.exception.code,'TOKEN_BUDGET_EXCEEDED')
        finally:release.set();worker.join(3)
        self.assertEqual(errors,[]);s=self.get()['summary'];self.assertEqual(s['project_consumed_tokens'],140);self.assertEqual(s['reserved_tokens'],0);self.assertEqual(s['over_budget_tokens'],40)
    def test_failure_cancel_preserve_receipt_and_uncertain_hold_reconciliation(self):
        error=CodexGatewayError('CODEX_CANCELLED','cancelled');g=ReceiptGateway({'input_tokens':12,'cached_input_tokens':2,'output_tokens':3},error)
        with self.assertRaises(CodexGatewayError):self.invoke(g)
        e=self.get()['events'][0];self.assertEqual(e['status'],'cancelled');self.assertEqual(e['total_tokens'],15);self.assertEqual(e['unresolved_tokens'],0)
        with self.assertRaises(CodexGatewayError):self.invoke(ReceiptGateway(error=CodexGatewayError('CODEX_EXECUTION_FAILED','failed')),ident='unknown')
        e=self.get()['events'][0]
        with self.assertRaises(GeoError):self.post('metering/events/'+e['id']+'/reconcile',{'release_reservation':True,'note':''})
        self.post('metering/events/'+e['id']+'/reconcile',{'release_reservation':True,'note':'人工已核对提供商记录，无需继续预占'})
        updated=self.get()['events'][0];self.assertIsNone(updated['total_tokens']);self.assertEqual(updated['unresolved_tokens'],0);self.assertIn('reconciliation',updated)
    def test_idempotency_and_cross_project(self):
        g=ReceiptGateway({'input_tokens':3,'cached_input_tokens':0,'output_tokens':1});a=self.invoke(g);b=self.invoke(g);self.assertEqual(g.calls,1);self.assertEqual(a,b)
        with self.assertRaises(GeoError):self.invoke(g,payload={'question':'changed'})
        other=self.post('projects',{'name':'隔离计量测试'})['id'];self.assertEqual(self.get(project=other)['events'],[])
        with self.assertRaises(GeoError):self.post('metering/events/'+a['metadata']['metering_event_id']+'/reconcile',{'release_reservation':True,'note':'跨项目拒绝'},other)
        self.invoke(g,project=other);self.assertEqual(g.calls,2)
    def test_filter_does_not_change_project_budget_and_csv_matches_filters(self):
        self.settings(monthly_token_budget=10000,reservation_tokens=100);self.invoke(ReceiptGateway({'input_tokens':10,'cached_input_tokens':0,'output_tokens':5}))
        g=ReceiptGateway({'input_tokens':20,'cached_input_tokens':0,'output_tokens':5});g.model='model-b';self.invoke(g,ident='two')
        report=self.get({'model':['test-model']});self.assertEqual(report['summary']['known_total_tokens'],15);self.assertEqual(report['summary']['project_consumed_tokens'],40);self.assertEqual(len(report['events']),1)
        file=self.p.file_output('local','projects','local','metering-csv',metering_filters={'period':[month()],'model':['model-b']});csv=file.read_text();self.assertIn('model-b',csv);self.assertNotIn('test-model',csv);self.assertNotIn('_meter_response',csv)
        with self.assertRaises(GeoError):self.get({'period':['2026-99']})
    def test_no_price_no_money_and_currency_not_added_together(self):
        self.invoke(ReceiptGateway({'input_tokens':3,'cached_input_tokens':0,'output_tokens':1}));s=self.get()['summary'];self.assertEqual(s['reference_costs'],[]);self.assertEqual(s['unpriced_calls'],1)
        self.price();self.invoke(ReceiptGateway({'input_tokens':100,'cached_input_tokens':0,'output_tokens':1}),ident='cny')
        self.price(currency='USD');self.invoke(ReceiptGateway({'input_tokens':100,'cached_input_tokens':0,'output_tokens':1}),ident='usd')
        self.assertEqual(len(self.get()['summary']['reference_costs']),2)
    def test_backup_includes_metering_and_recovery_preserves_unknown(self):
        self.settings(monthly_token_budget=99999);self.price();self.invoke(ReceiptGateway())
        backup=export_project(self.p,'local');db=restore_project(backup,self.root/'restored');other=Workspace(db,node_delay=0)
        try:
            report=other.platform.metering.report('local');self.assertEqual(report['settings']['monthly_token_budget'],99999);self.assertEqual(len(report['prices']),1);self.assertIsNone(report['events'][0]['total_tokens']);self.assertEqual(report['summary']['unresolved_tokens'],16000)
        finally:other.close()
    def test_legacy_unknowns_are_visible_and_invalid_receipts_are_not_fabricated(self):
        self.p.put('planning_usage',{'id':'old','project_id':'local','created_at':self.get()['period']+'-02T00:00:00+00:00','quantity':1})
        report=self.get();self.assertEqual(report['summary']['legacy_unmetered_calls'],1);self.assertEqual(report['summary']['unknown_calls'],1);self.assertIsNone(report['summary']['total_tokens'])
        r=normalize_usage({'input_tokens':5,'cached_input_tokens':6,'output_tokens':False});self.assertIsNone(r['cached_input_tokens']);self.assertIsNone(r['output_tokens']);self.assertIsNone(r['total_tokens'])
        file=self.root/'events.jsonl';file.write_text('\n'.join(json.dumps(x) for x in [{'type':'turn.completed','turn_id':'t','usage':{'input_tokens':10,'cached_input_tokens':4,'output_tokens':2}},{'type':'turn.completed','turn_id':'t','usage':{'input_tokens':10,'cached_input_tokens':4,'output_tokens':2}}]));self.assertEqual(read_usage_receipt(file)['total_tokens'],12)
    def test_not_sent_does_not_hold_unknown_tokens(self):
        g=ReceiptGateway(error=CodexGatewayError('CODEX_BUSY','busy'))
        with self.assertRaises(CodexGatewayError):self.invoke(g)
        e=self.get()['events'][0];self.assertEqual(e['status'],'not_sent');self.assertEqual(e['unresolved_tokens'],0);self.assertIsNone(e['total_tokens'])

    def test_legacy_map_planner_uses_local_project_receipt(self):
        class Reply(ReceiptGateway):
            def complete(self,payload,schema,cancel=None):
                answer=super().complete(payload,schema,cancel)
                answer['output']={'decision':'reply','title':'合成验证','message':'空间分析使用位置和属性进行分析。','application_id':'','parameters_json':'','context_json':'','product_id':''};return answer
        gateway=Reply({'input_tokens':20,'cached_input_tokens':5,'output_tokens':8})
        response=CodexPlanner(self.store,gateway).plan({'id':'legacy-map-test','question':'什么是空间分析？','context':{}})
        self.assertEqual(response['kind'],'reply');event=self.get()['events'][0]
        self.assertEqual((event['operation'],event['project_id'],event['total_tokens']),('map_assistant','local',28))

    def test_scene_proposal_creates_one_meter_event_and_no_duplicate_legacy_count(self):
        asset=self.post('tables',{'name':'计量合成资料','document':{'headers':['id'],'rows':[{'values':['one']}]},'request_id':'metering-table-test'})
        class Draft(ReceiptGateway):
            def complete(self,payload,schema,cancel=None):
                answer=super().complete(payload,schema,cancel)
                answer['output']={'name':'合成场景','message':'测试','nodes_json':json.dumps([{'id':'read','atom':'A01','inputs':[],'params':{'asset_id':asset['id']}},{'id':'out','atom':'A12','inputs':['read'],'params':{}}])};return answer
        gateway=Draft({'input_tokens':8,'cached_input_tokens':0,'output_tokens':4})
        with patch.object(self.store,'model_gateway',gateway):
            proposal=self.post('proposals',{'question':'统计数据并保存场景','request_id':'scene-meter-test','context':{'asset_id':asset['id']}})
        self.assertEqual(proposal['provider'],'model');report=self.get();self.assertEqual(report['summary']['calls'],1);self.assertEqual(report['summary']['legacy_unmetered_calls'],0);self.assertEqual(report['summary']['total_tokens'],12)

if __name__=='__main__':unittest.main()
