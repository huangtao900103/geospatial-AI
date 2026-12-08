"""Actual local execution over explicitly synthetic fixtures; no original database or network."""
import base64
import copy
import io
import json
import struct
import tempfile
import time
import unittest
import uuid
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from openpyxl import Workbook
from backend.server import Workspace
from backend.core.geo_services import GeoError
from backend.workflows.platform_imports import decode_file,map_table
from backend.workflows.platform_services import public,ZONE
from backend.workflows.platform_engine import execute,bundle


def fixture():
    return {'type':'FeatureCollection','features':[{'type':'Feature','id':str(i),'geometry':{'type':'Point','coordinates':[113.0+i*.002,30.0]},'properties':{'name':'测试点'+str(i),'class':'A' if i<2 else 'B','value':i*10}} for i in range(3)]}

class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=Workspace(self.root/'state.db',node_delay=0);self.p=self.store.platform
    def tearDown(self):self.store.close();self.tmp.cleanup()
    def post(self,path,body,project='local'):return self.p.route('POST',path.split('/'),{},body,project)
    def get(self,path,project='local'):return self.p.route('GET',path.split('/'),{},{},project)
    def imported(self,name,raw,**options):
        j=self.post('imports',dict(filename=name,content=base64.b64encode(raw).decode(),request_id=uuid.uuid4().hex,**options))
        b={'base_revision':j['revision'],'source':'合成测试数据，非业务事实','period':'不适用','license':'仅功能测试','confirm_crs':True,'mapping':{}}
        return j,self.post('imports/'+j['id']+'/confirm',b)
    def asset(self):return self.imported('synthetic.geojson',json.dumps(fixture()).encode())[1]
    def scene(self,asset,extra=None):
        nodes=[{'id':'read','atom':'A01','inputs':[],'params':{'asset_id':asset['id']}}]
        for atom,params in extra or [('A05',{'distance_m':500}),('A06',{}),('A08',{})]:nodes.append({'id':'n'+str(len(nodes)),'atom':atom,'inputs':[nodes[-1]['id']],'params':params})
        nodes.append({'id':'output','atom':'A12','inputs':[nodes[-1]['id']],'params':{}})
        return self.post('scenes',{'name':'明确标注的合成验证场景','nodes':nodes})
    def run_scene(self,s,request_id=None):return self.post('scenes/'+s['id']+'/trial',{'base_revision':s['revision'],'request_id':request_id or uuid.uuid4().hex})
    def wait(self,t,states=('succeeded','failed','cancelled','waiting_review')):
        end=time.monotonic()+10
        while time.monotonic()<end:
            x=self.get('tasks/'+t['id'])
            if x['status'] in states:return x
            time.sleep(.02)
        self.fail('task did not settle')
    def publish(self,s):
        t=self.wait(self.run_scene(s));self.assertEqual(t['status'],'succeeded',t.get('error'))
        return self.post('scenes/'+s['id']+'/publish',{'base_revision':s['revision']}),t
    def test_import_requires_metadata_and_confirmation_is_bound(self):
        j,a=self.imported('synthetic.geojson',json.dumps(fixture()).encode())
        self.assertEqual(a['feature_count'],3);self.assertEqual(self.get('assets/'+a['id'])['id'],a['id'])
        with self.assertRaises(GeoError):self.post('imports/'+j['id']+'/confirm',{'base_revision':1,'source':'changed'})
        self.assertNotIn('_file',public(a));self.assertNotIn('_file',public(bundle(a)))
    def test_csv_mixed_coordinates_full_table_and_projection(self):
        raw='id,lon,lat,value\na,113,30,0\nb,,,5\nc,200,30,8\n'.encode();j=self.post('imports',{'filename':'mixed.csv','content':base64.b64encode(raw).decode(),'request_id':uuid.uuid4().hex})
        mapping={'id':'id','longitude':'lon','latitude':'lat'};p=self.post('imports/'+j['id']+'/preview',{'mapping':mapping})
        self.assertEqual((p['valid_count'],len(p['issues'])),(1,2))
        body={'base_revision':1,'mapping':mapping,'confirm_crs':True,'source':'合成','period':'不适用','license':'测试'}
        with self.assertRaises(GeoError):self.post('imports/'+j['id']+'/confirm',body)
        a=self.post('imports/'+j['id']+'/confirm',{**body,'exclude_invalid':True});self.assertEqual(len(a['document']['rows']),3)
        geo,issues=map_table({'headers':['x','y'],'rows':[{'row':2,'values':['12579102.459639914','3503549.8435043753']}]},{'longitude':'x','latitude':'y'},'EPSG:3857')
        self.assertEqual(issues,[]);self.assertAlmostEqual(geo['features'][0]['geometry']['coordinates'][0],113)
    def test_excel_real_workbook_and_formula_preservation(self):
        book=Workbook();ws=book.active;ws.title='指标';ws.append(['id','value']);ws.append(['zero',0]);ws.append(['formula','=1+1']);b=io.BytesIO();book.save(b)
        d=decode_file('test.xlsx',b.getvalue(),{});self.assertEqual(d['document']['rows'][1]['values'][1],'=1+1');self.assertEqual(d['sheet'],'指标')
    def test_shapefile_point_fixture(self):
        from rasterio.crs import CRS
        db=bytearray(65+11+1);db[0]=3;struct.pack_into('<IHH',db,4,1,65,11);db[32:34]=b'id';db[43]=ord('C');db[48]=10;db[64]=13;db[65:76]=b' a         ';db[-1]=26
        shp=bytearray(100);struct.pack_into('>i',shp,0,9994);struct.pack_into('>i',shp,24,64);struct.pack_into('<ii',shp,28,1000,1);shp+=struct.pack('>ii',1,10)+struct.pack('<idd',1,113,30)
        out=io.BytesIO()
        with zipfile.ZipFile(out,'w') as z:
            for ext,data in [('shp',shp),('shx',b'index'),('dbf',db),('prj',CRS.from_epsg(4326).to_wkt().encode())]:z.writestr('points.'+ext,data)
        d=decode_file('points.zip',out.getvalue(),{});self.assertEqual(d['geojson']['features'][0]['geometry']['coordinates'],(113.0,30.0))
    def test_raster_stats_and_actual_preview(self):
        with MemoryFile() as f:
            with f.open(driver='GTiff',width=3,height=2,count=1,dtype='float32',crs='EPSG:4326',transform=from_origin(113,30,.001,.001),nodata=-9999) as ds:ds.write(np.array([[0,1,2],[3,4,-9999]],dtype='float32'),1)
            raw=f.read()
        _,a=self.imported('test.tif',raw);s=self.scene(a,[('A08',{'unit':'测试值'})]);t=self.wait(self.run_scene(s));self.assertEqual(t['status'],'succeeded',t.get('error'))
        r=self.get('results/'+t['result_id']);self.assertEqual(r['data']['rows'][0]['valid_count'],5);self.assertEqual(r['data']['rows'][0]['mean'],2)
        png=self.p.file_output('local','assets',a['id'],'preview');self.assertEqual(png.read_bytes()[:8],b'\x89PNG\r\n\x1a\n')
    def test_durable_table_and_scope(self):
        b={'name':'无坐标台账','document':{'headers':['name','value'],'rows':[{'values':['one','0']}]},'request_id':'table-save-123'}
        a=self.post('tables',b);self.assertEqual(a['scope'],'server');self.assertEqual(self.post('tables',b)['id'],a['id']);self.assertEqual(self.get('assets/'+a['id'])['type'],'table')
        with self.assertRaises(GeoError):self.post('tables',{**b,'name':'changed'})
        other=self.post('projects',{'name':'隔离项目'})
        with self.assertRaises(GeoError):self.get('assets/'+a['id'],other['id'])
        self.assertEqual(self.get('tables',other['id']),[])
        self.post('tables/'+a['id']+'/archive',{'archived':True});self.assertTrue(self.get('assets/'+a['id'])['archived'])
    def test_graph_cycles_and_missing_secondary(self):
        with self.assertRaises(GeoError):self.post('scenes',{'name':'cycle','nodes':[{'id':'a','atom':'A08','inputs':['b']},{'id':'b','atom':'A08','inputs':['a']}]})
        s=self.scene(self.asset(),[('A07',{})]);self.assertFalse(s['validation']['valid'])
        with self.assertRaises(GeoError):self.run_scene(s)
    def test_real_spatial_chain_publish_idempotency_and_exports(self):
        s=self.scene(self.asset());t=self.run_scene(s,'spatial-run-123');same=self.run_scene(s,'spatial-run-123');self.assertEqual(t['id'],same['id'])
        t=self.wait(t);self.assertEqual(t['status'],'succeeded',t.get('error'));r=self.get('results/'+t['result_id']);self.assertEqual(r['data']['metrics']['record_count'],1)
        pub=self.post('scenes/'+s['id']+'/publish',{'base_revision':s['revision']});self.assertEqual(len(pub['published_versions']),1)
        self.assertEqual(len(self.get('usage')),5);self.assertEqual(self.get('usage-summary')['reserved'],0)
        for fmt in ('csv','geojson','json','docx'):self.assertGreater(self.p.file_output('local','results',r['id'],fmt).stat().st_size,20)
    def test_pending_review_cancel_and_retry(self):
        s=self.scene(self.asset(),[('review',{})]);t=self.wait(self.run_scene(s));self.assertEqual(t['status'],'waiting_review')
        with self.assertRaises(GeoError):self.post('tasks/'+t['id']+'/approve',{'approved':True})
        t=self.post('tasks/'+t['id']+'/cancel',{});self.assertEqual(t['status'],'cancelled')
        t=self.wait(self.post('tasks/'+t['id']+'/retry',{'request_id':uuid.uuid4().hex}));self.assertEqual(t['status'],'waiting_review')
        t=self.post('tasks/'+t['id']+'/approve',{'approved':True,'note':'已核查合成输入'});self.assertEqual(self.wait(t)['status'],'succeeded')
    def test_revision_and_failed_trial_cannot_publish(self):
        s=self.scene(self.asset(),[('A05',{'distance_m':-10})]);t=self.wait(self.run_scene(s));self.assertEqual(t['status'],'failed');self.assertEqual(t['actual_units'],1)
        with self.assertRaises(GeoError):self.post('scenes/'+s['id']+'/publish',{'base_revision':1})
        with self.assertRaises(GeoError):self.post('scenes/'+s['id']+'/save',{**s,'base_revision':99})
    def test_app_fixed_versions_parameter_bounds_and_rollback(self):
        s,t=self.publish(self.scene(self.asset()));app=self.post('apps',{'name':'合成验证应用','kind':'analysis','layout':'map','scene_id':s['id'],'scene_revision':1,'components':['map','metrics','chart','table','form','chat']})
        app=self.post('apps/'+app['id']+'/publish',{'base_revision':1});rt=self.get('apps/'+app['id']+'/runtime');self.assertEqual(rt['parameters'][0]['value'],500)
        t=self.post('apps/'+app['id']+'/run',{'request_id':'app-run-123','parameters':{'n1.distance_m':800}});self.assertEqual(self.wait(t)['status'],'succeeded')
        self.assertEqual(self.get('scenes/'+s['id'])['nodes'][1]['params']['distance_m'],500)
        with self.assertRaises(GeoError):self.post('apps/'+app['id']+'/run',{'request_id':uuid.uuid4().hex,'parameters':{'n1.distance_m':1e9}})
        app=self.post('apps/'+app['id']+'/save',{**app,'base_revision':1,'kind':'fixed','result_id':t['result_id'] if t.get('result_id') else self.wait(t)['result_id']})
        app=self.post('apps/'+app['id']+'/publish',{'base_revision':2});app=self.post('apps/'+app['id']+'/rollback',{'base_revision':2,'target_revision':1})
        self.assertEqual(self.get('apps/'+app['id']+'/runtime')['configuration']['kind'],'analysis')
        t=self.post('apps/'+app['id']+'/run',{'request_id':uuid.uuid4().hex});self.assertIn('nodes',t)
    def test_schedule_month_end_frozen_revision_and_no_replay(self):
        s,t=self.publish(self.scene(self.asset()));times=self.p.next_times({'frequency':'monthly','time':'08:00','monthday':31,'missing_day':'last'},datetime(2027,1,31,9,tzinfo=ZONE));self.assertTrue(times[0].startswith('2027-02-28'))
        sc=self.post('schedules',{'name':'合成周期验证','scene_id':s['id'],'scene_revision':1,'config':{'frequency':'daily','time':'08:00'},'run_limit':2,'step_limit':24})
        sc=self.post('schedules/'+sc['id']+'/enable',{'base_revision':1});self.assertEqual(sc['snapshot']['revision'],1)
        due=datetime.now(ZONE).replace(microsecond=0).isoformat();sc['next_at']=due;self.p.put('schedule',sc);self.p.tick(datetime.fromisoformat(due));self.assertEqual(self.get('schedules/'+sc['id'])['run_count'],1);self.p.tick(datetime.fromisoformat(due));self.assertEqual(self.get('schedules/'+sc['id'])['run_count'],1)

    def test_application_draft_does_not_replace_current_published_version(self):
        result=self.post('results/import',{'asset_id':self.asset()['id']})
        app=self.post('apps',{'name':'已发布名称','kind':'fixed','layout':'map','result_id':result['id'],'components':['map','table']})
        app=self.post('apps/'+app['id']+'/publish',{'base_revision':1})
        app=self.post('apps/'+app['id']+'/save',{**app,'base_revision':1,'name':'新版草稿名称','layout':'list'})
        self.assertTrue(app['available']);self.assertTrue(app['has_unpublished_changes']);self.assertEqual(app['published_summary']['name'],'已发布名称')
        runtime=self.get('apps/'+app['id']+'/runtime');self.assertEqual(runtime['configuration']['revision'],1);self.assertEqual(runtime['configuration']['layout'],'map')
        self.assertEqual(self.get('apps')[0]['published_summary']['revision'],1)
        app=self.post('apps/'+app['id']+'/publish',{'base_revision':2})
        runtime=self.get('apps/'+app['id']+'/runtime');self.assertEqual(runtime['configuration']['revision'],2);self.assertEqual(runtime['configuration']['name'],'新版草稿名称');self.assertFalse(app['has_unpublished_changes'])
        app=self.post('apps/'+app['id']+'/disable',{'base_revision':2})
        app=self.post('apps/'+app['id']+'/save',{**app,'base_revision':2,'name':'停用后的草稿'})
        self.assertFalse(app['available']);self.assertEqual(app['status'],'disabled')
        with self.assertRaises(GeoError):self.get('apps/'+app['id']+'/runtime')
        app=self.post('apps/'+app['id']+'/rollback',{'base_revision':3,'target_revision':1})
        self.assertTrue(app['available']);self.assertEqual(self.get('apps/'+app['id']+'/runtime')['configuration']['revision'],1)
    def test_quota_readable_and_enforced(self):
        p=self.get('bootstrap')['project'];self.post('project-settings',{**p,'base_revision':1,'node_quota':1})
        with self.assertRaises(GeoError):self.run_scene(self.scene(self.asset()))
        self.assertEqual(self.get('usage-summary')['quota'],1)
        p=self.get('bootstrap')['project'];self.post('project-settings',{**p,'base_revision':p['revision'],'valid_until':'2020-01-01'})
        self.assertEqual(self.get('usage-summary')['used'],0)
    def test_result_review_and_revoke(self):
        r=self.post('results/import',{'asset_id':self.asset()['id']});rev=self.post('results/'+r['id']+'/request-publication',{'base_revision':1,'purpose':'合成验证','valid_until':'2099-01-01'})
        with self.assertRaises(GeoError):self.post('reviews/'+rev['id']+'/decide',{'approved':True})
        self.post('reviews/'+rev['id']+'/decide',{'approved':True,'note':'仅测试资料'});r=self.get('results/'+r['id']);self.assertEqual(r['status'],'approved')
        self.post('results/'+r['id']+'/revoke',{'base_revision':r['revision']});self.assertEqual(self.get('results/'+r['id'])['status'],'internal')
    def test_natural_language_draft_does_not_execute(self):
        a=self.asset();p=self.post('proposals',{'question':'缓冲500米后合并统计，保存场景','context':{'asset_id':a['id']}});self.assertEqual(p['provider'],'rule');self.assertEqual(len(self.get('tasks')),0)
        out=self.post('proposals/'+p['id']+'/apply',{'base_revision':1});s=self.get('scenes/'+out['id']);self.assertEqual(s['nodes'][1]['params']['distance_m'],500)
        p=self.post('proposals',{'question':'将缓冲距离调整为800米','context':{'scene_id':s['id']}});self.assertEqual(p['draft']['nodes'][1]['params']['distance_m'],800);self.assertEqual(len(p['draft']['nodes']),len(s['nodes']))
        self.assertEqual(self.get('scenes/'+s['id'])['nodes'][1]['params']['distance_m'],500)

    def test_explicit_bbox_is_clipped_before_statistics_and_cannot_silently_change(self):
        a=self.asset();bbox=[112.999,29.999,113.001,30.001]
        proposal=self.post('proposals',{'question':'统计对象数量并保存场景','context':{'asset_id':a['id'],'bbox':bbox}})
        nodes=proposal['draft']['nodes'];self.assertEqual(nodes[1]['atom'],'A04');self.assertEqual(nodes[1]['params']['bbox'],bbox);self.assertEqual(nodes[2]['inputs'],[nodes[1]['id']])
        applied=self.post('proposals/'+proposal['id']+'/apply',{'base_revision':1});scene=self.get('scenes/'+applied['id']);task=self.wait(self.run_scene(scene))
        self.assertEqual(task['status'],'succeeded');result=self.get('results/'+task['result_id']);self.assertEqual(result['data']['metrics']['record_count'],1)
        with self.assertRaises(GeoError) as error:self.post('proposals',{'question':'修改统计场景','context':{'scene_id':scene['id'],'bbox':[113,30,114,31]}})
        self.assertEqual(error.exception.code,'SCOPE_NOT_BOUND');self.assertEqual(self.p.planning,{})
        for invalid in ([180,20,181,21],[113,91,114,92],[True,20,114,21],[114,30,113,31]):
            with self.assertRaises(GeoError):self.post('proposals',{'question':'统计对象','context':{'asset_id':a['id'],'bbox':invalid}})

    def test_model_cannot_drop_explicit_scope(self):
        a=self.asset();bbox=[112.999,29.999,113.001,30.001]
        class UnsafeScopeModel:
            enabled=True;model='synthetic-scope-test'
            def complete(self,payload,schema,cancel=None):
                self.payload=payload
                return {'output':{'name':'错误范围模型草案','message':'测试','nodes_json':json.dumps([{'id':'read','atom':'A01','inputs':[],'params':{'asset_id':a['id']}},{'id':'out','atom':'A12','inputs':['read'],'params':{}}])},'metadata':{}}
        gateway=self.store.model_gateway;fake=UnsafeScopeModel();self.store.model_gateway=fake
        try:proposal=self.post('proposals',{'question':'统计对象数量并保存场景','context':{'asset_id':a['id'],'bbox':bbox}})
        finally:self.store.model_gateway=gateway
        self.assertEqual(fake.payload['selected_bbox'],bbox);self.assertEqual(proposal['provider'],'rule');self.assertIn('SCOPE_NOT_BOUND',proposal['message']);self.assertEqual(proposal['draft']['nodes'][1]['params']['bbox'],bbox)
    def test_coverage_same_budget_zero_cost_real_geometry_and_overlap(self):
        from shapely.geometry import box,mapping
        original={'id':'existing','version':1,'geojson':{'type':'FeatureCollection','features':[]}}
        candidates={'id':'candidates','version':1,'geojson':{'type':'FeatureCollection','features':[{'type':'Feature','id':'free','geometry':{'type':'Point','coordinates':[113.03,30]},'properties':{'cost':0}},{'type':'Feature','id':'paid','geometry':{'type':'Point','coordinates':[113.05,30]},'properties':{'cost':100}}]}}
        grids={'id':'grids','version':1,'geojson':{'type':'FeatureCollection','features':[{'type':'Feature','id':'g1','geometry':mapping(box(113.029,29.999,113.031,30.001)),'properties':{'population':100}},{'type':'Feature','id':'g2','geometry':mapping(box(113.049,29.999,113.051,30.001)),'properties':{'population':100}}]}}
        assets={'candidates':candidates,'grids':grids};params={'candidates_asset_id':'candidates','population_asset_id':'grids','distance_m':500,'budget':0}
        r=execute('A11',[bundle(original)],params,assets.__getitem__)
        self.assertEqual([x['cost'] for x in r['rows']],[0,0]);self.assertTrue(all(x['selected_ids']=='free' for x in r['rows']));self.assertTrue(all(abs(x['added_population']-100)<.01 for x in r['rows']))
        self.assertEqual(len(r['geojson']['features']),2)
        grids['geojson']['features'].append(copy.deepcopy(grids['geojson']['features'][0]))
        with self.assertRaises(GeoError):execute('A11',[bundle(original)],params,assets.__getitem__)
    def test_filtered_export_uses_all_matching_rows(self):
        a=self.post('tables',{'name':'合成筛选测试','document':{'headers':['id','group'],'rows':[{'values':[str(i),'A' if i%2 else 'B']} for i in range(50)]},'request_id':uuid.uuid4().hex})
        r=self.post('results/import',{'asset_id':a['id']});file=self.p.file_output('local','results',r['id'],'csv','"A"')
        import csv
        rows=list(csv.reader(io.StringIO(file.read_text(encoding='utf-8-sig'))));self.assertEqual(len(rows),26)

    def test_backup_restore_roundtrip_new_directory_and_pause(self):
        from backend.workflows.platform_backup import restore_project
        s,t=self.publish(self.scene(self.asset()))
        sc=self.post('schedules',{'name':'合成备份验证','scene_id':s['id'],'scene_revision':1,'config':{'frequency':'daily','time':'08:00'}})
        self.post('schedules/'+sc['id']+'/enable',{'base_revision':1})
        z=self.p.file_output('local','projects','local','backup');db=restore_project(z,self.root/'restored')
        restored=Workspace(db,node_delay=0)
        try:
            self.assertEqual(restored.platform.get('scene',s['id'],'local')['revision'],1)
            self.assertEqual(restored.platform.get('schedule',sc['id'],'local')['status'],'paused')
            asset=restored.platform.all('asset','local')[0];self.assertTrue(Path(asset['_file']).is_file())
            self.assertIn(str(self.root/'restored'),asset['_file'])
        finally:restored.close()
        with self.assertRaises(ValueError):restore_project(z,self.root/'restored')
    def test_disabled_capability_blocks_only_its_references(self):
        a=self.asset();self.post('capabilities/A05/configure',{'enabled':False});blocked=self.scene(a);self.assertFalse(blocked['validation']['valid'])
        simple=self.scene(a,[('A08',{})]);self.assertEqual(self.wait(self.run_scene(simple))['status'],'succeeded')
        self.post('capabilities/A05/configure',{'enabled':True});self.assertEqual(self.wait(self.run_scene(blocked))['status'],'succeeded')

    def test_skipped_output_is_not_reported_as_success(self):
        s=self.scene(self.asset(),[('A08',{})]);s['nodes'][-1]['when']={'node':s['nodes'][-2]['id'],'field':'record_count','operator':'>','value':999}
        s=self.post('scenes/'+s['id']+'/save',{**s,'base_revision':s['revision']});t=self.wait(self.run_scene(s))
        self.assertEqual(t['status'],'failed');self.assertNotIn('result_id',t);self.assertIn('成果整理',t['error'])

    def test_zero_and_missing_are_distinct(self):
        src={'geojson':None,'rows':[{'id':'zero','value':0},{'id':'missing','value':''}],'lineage':[]}
        r=execute('A10',[src],{'field':'value','threshold':0,'operator':'>='},None);self.assertIs(r['rows'][0]['_rule_match'],True);self.assertIsNone(r['rows'][1]['_rule_match'])

if __name__=='__main__':unittest.main()
