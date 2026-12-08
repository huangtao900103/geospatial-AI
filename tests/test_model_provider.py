import io
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from backend.core.geo_services import GeoError
from backend.integrations.codex_gateway import CodexGateway, CodexGatewayError
from backend.integrations.model_provider import CompatibleModelGateway, NoRedirect, create_gateway, check_connection, connection_status
from backend.server import Workspace, local_model_config

SCHEMA = {'type':'object','additionalProperties':False,'properties':{'answer':{'type':'string'}},'required':['answer']}
def completion(output=None, usage=None, **choice):
    return {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(output or {'answer':'测试响应'})},**choice}],
            'usage':usage if usage is not None else {'prompt_tokens':100,'completion_tokens':20,'prompt_tokens_details':{'cached_tokens':40}}}

class Response:
    status=200
    def __init__(self, value): self.raw=value if isinstance(value,bytes) else json.dumps(value).encode()
    def __enter__(self): return self
    def __exit__(self,*args): pass
    def read(self,size): return self.raw[:size]

class Opener:
    def __init__(self,value): self.value=value;self.requests=[]
    def open(self,request,timeout=None):
        self.requests.append(request)
        if isinstance(self.value,Exception): raise self.value
        return Response(self.value)

class ProviderTests(unittest.TestCase):
    def gateway(self, value=None, **kw):
        gateway=CompatibleModelGateway(enabled=True,model='test-model',base_url='https://model.example.test/v1',api_key_env='GEOAI_TEST_MODEL_KEY',**kw)
        gateway._opener=Opener(value if value is not None else completion())
        self.addCleanup(gateway.close)
        return gateway

    @patch.dict(os.environ,{'GEOAI_TEST_MODEL_KEY':'test-secret-not-a-real-key'})
    def test_structured_output_true_usage_and_secret_does_not_reach_status(self):
        g=self.gateway();state=g.status();self.assertTrue(state['available']);self.assertFalse(state['inference_verified']);self.assertFalse(state['authenticated'])
        result=g.complete({'question':'测试'},SCHEMA)
        self.assertEqual(result['output'],{'answer':'测试响应'})
        self.assertEqual(result['metadata']['provider'],'openai_compatible')
        self.assertEqual(result['metadata']['usage']['total_tokens'],120)
        self.assertEqual(result['metadata']['usage']['uncached_input_tokens'],60)
        self.assertTrue(g.status()['inference_verified'])
        request=g._opener.requests[0]
        self.assertEqual(request.full_url,'https://model.example.test/v1/chat/completions')
        self.assertEqual(request.headers['Authorization'],'Bearer test-secret-not-a-real-key')
        payload=json.loads(request.data)
        self.assertEqual(payload['response_format']['type'],'json_schema')
        self.assertNotIn('tools',payload)
        self.assertNotIn('test-secret-not-a-real-key',json.dumps(result))
        for hidden in ['model.example.test','GEOAI_TEST_MODEL_KEY','test-secret-not-a-real-key']:
            self.assertNotIn(hidden,json.dumps(g.status()))

    @patch.dict(os.environ,{'GEOAI_TEST_MODEL_KEY':'test-key'})
    def test_explicit_json_object_mode_still_enforces_schema_without_retry(self):
        g=self.gateway(response_format='json_object');g.complete({},SCHEMA)
        payload=json.loads(g._opener.requests[0].data)
        self.assertEqual(payload['response_format'],{'type':'json_object'})
        self.assertIn('additionalProperties',payload['messages'][0]['content'])
        g=self.gateway(completion(output={'unexpected':'field'}),response_format='json_object')
        with self.assertRaises(CodexGatewayError):g.complete({},SCHEMA)
        self.assertEqual(len(g._opener.requests),1)

    @patch.dict(os.environ,{'GEOAI_TEST_MODEL_KEY':'test-key'})
    def test_missing_token_fields_remain_unknown(self):
        r=self.gateway(completion(usage={'prompt_tokens':10,'completion_tokens':5})).complete({},SCHEMA)
        usage=r['metadata']['usage'];self.assertEqual(usage['total_tokens'],15);self.assertIsNone(usage['cached_input_tokens']);self.assertEqual(usage['receipt_status'],'partial')
        r=self.gateway(completion(usage={})).complete({},SCHEMA)
        self.assertIsNone(r['metadata']['usage']['total_tokens'])

    @patch.dict(os.environ,{'GEOAI_TEST_MODEL_KEY':'test-key'})
    def test_rejects_invalid_cached_count_and_model_tool_request(self):
        r=self.gateway(completion(usage={'prompt_tokens':10,'completion_tokens':5,'prompt_tokens_details':{'cached_tokens':12}})).complete({},SCHEMA)
        self.assertIsNone(r['metadata']['usage']['cached_input_tokens'])
        for value in [completion(finish_reason='length'),completion(message={'content':'{}','tool_calls':[{'id':'untrusted'}]}),completion(output={'answer':'ok','command':'rm'}),completion(message={'content':'not JSON'})]:
            with self.assertRaises(CodexGatewayError) as e:self.gateway(value).complete({},SCHEMA)
            self.assertEqual(e.exception.code,'MODEL_INVALID_OUTPUT');self.assertTrue(e.exception.metadata['request_sent'])
            self.assertEqual(e.exception.metadata['usage']['total_tokens'],120)

    @patch.dict(os.environ,{},clear=True)
    def test_missing_credential_does_not_send(self):
        g=self.gateway()
        with self.assertRaises(CodexGatewayError) as error:g.complete({},SCHEMA)
        self.assertEqual(error.exception.code,'MODEL_CREDENTIAL_MISSING')
        self.assertFalse(error.exception.metadata['request_sent']);self.assertEqual(g._opener.requests,[])

    @patch.dict(os.environ,{'GEOAI_TEST_MODEL_KEY':'test-key'})
    def test_no_redirects_and_error_messages_are_sanitized(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,302,'test',{},'https://foreign.test'))
        for status in [302,401,429,500]:
            e=HTTPError('https://model.example.test?secret=test-key',status,'test-key',{},io.BytesIO(b'test-key'))
            g=self.gateway(e)
            with self.assertRaises(CodexGatewayError) as caught:g.complete({},SCHEMA)
            self.assertNotIn('test-key',str(caught.exception));self.assertTrue(caught.exception.metadata['request_sent'])
            self.assertEqual(len(g._opener.requests),1)

    @patch.dict(os.environ,{'GEOAI_TEST_MODEL_KEY':'test-key'})
    def test_precancel_and_invalid_input_do_not_send(self):
        g=self.gateway();cancel=threading.Event();cancel.set()
        for payload,schema,token in [({},SCHEMA,cancel),({'invalid':float('nan')},SCHEMA,None),({}, {'type':'array'},None)]:
            with self.assertRaises(CodexGatewayError) as e:g.complete(payload,schema,token)
            self.assertFalse(e.exception.metadata['request_sent'])
        self.assertEqual(g._opener.requests,[])

    @patch.dict(os.environ,{'GEOAI_TEST_MODEL_KEY':'test-key'})
    def test_cancel_returns_promptly_and_guard_stays_until_transport_ends(self):
        started,release,cancel=threading.Event(),threading.Event(),threading.Event()
        class SlowOpener:
            def open(self,*args,**kw):started.set();release.wait(3);return Response(completion())
        g=self.gateway();g._opener=SlowOpener();errors=[]
        def invoke():
            try:g.complete({},SCHEMA,cancel)
            except Exception as e:errors.append(e)
        t=threading.Thread(target=invoke);t.start();self.assertTrue(started.wait(1));cancel.set();t.join(1)
        try:
            self.assertFalse(t.is_alive());self.assertEqual(errors[0].code,'CODEX_CANCELLED');self.assertTrue(errors[0].metadata['request_sent'])
            with self.assertRaises(CodexGatewayError) as e:g.complete({},SCHEMA)
            self.assertEqual(e.exception.code,'MODEL_BUSY');self.assertFalse(e.exception.metadata['request_sent'])
        finally:release.set()

    def test_url_and_credential_configuration_restrictions(self):
        bad=['http://remote.example/v1','https://user:password@example.test/v1','https://example.test/v1?q=secret','https://example.test/v1#key','https://example.test/\nsecret','file:///tmp/model']
        for base in bad:
            with self.assertRaises(ValueError):CompatibleModelGateway(enabled=True,model='test',base_url=base)
        with self.assertRaises(ValueError):CompatibleModelGateway(enabled=True,model='test',base_url='https://example.test/v1',api_key_env=None)
        local=CompatibleModelGateway(enabled=True,model='local-model',base_url='http://127.0.0.1:11434/v1',api_key_env=None)
        self.assertTrue(local.status()['available']);local.close()

    def test_config_backward_compatibility_and_secret_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            file=Path(tmp)/'model.json'
            self.assertEqual(local_model_config(file),{'enabled':False,'timeout':180})
            self.assertIsInstance(create_gateway(local_model_config(file)),CodexGateway)
            config={'provider':'openai_compatible','enabled':False,'model':'test','base_url':'https://model.example.test/v1','api_key_env':'GEOAI_TEST_MODEL_KEY'}
            file.write_text(json.dumps(config));g=create_gateway(local_model_config(file));self.assertIsInstance(g,CompatibleModelGateway);self.assertFalse(g.enabled);g.close()
            for extra in [{'api_key':'secret'},{'binary':'/tmp/program'},{'headers':{'Authorization':'secret'}}]:
                file.write_text(json.dumps({**config,**extra}))
                with self.assertRaises(ValueError):local_model_config(file)

    def test_explicit_check_uses_project_metering_and_no_browser_endpoint_override(self):
        class Fixture:
            enabled=True;model='fixture';provider='test-fixture'
            def status(self,refresh=False):return {'provider':self.provider,'enabled':True,'available':True,'inference_verified':True,'model':self.model}
            def complete(self,*args,**kw):return {'output':{'status':'ok'},'metadata':{'provider':self.provider,'model':self.model,'usage':{'input_tokens':4,'cached_input_tokens':0,'output_tokens':2}}}
        with tempfile.TemporaryDirectory() as tmp:
            w=Workspace(Path(tmp)/'work.db',node_delay=0)
            try:
                with patch.object(w,'model_gateway',Fixture()):
                    with self.assertRaises(GeoError):check_connection(w,'local',{'request_id':'test-one'})
                    with self.assertRaises(GeoError):check_connection(w,'local',{'request_id':'test-one','confirm_model_call':True,'base_url':'https://evil.invalid'})
                    r=check_connection(w,'local',{'request_id':'test-one','confirm_model_call':True})
                    self.assertTrue(r['ok']);self.assertEqual(r['metadata']['usage']['total_tokens'],6)
                    events=w.platform.metering.report('local')['events'];self.assertEqual(len(events),1);self.assertEqual(events[0]['operation'],'model_connection_check')
                    self.assertEqual(events[0]['project_id'],'local')
                    check_connection(w,'local',{'request_id':'test-one','confirm_model_call':True})
                    self.assertEqual(len(w.platform.metering.report('local')['events']),1)
            finally:w.close()


if __name__=='__main__':unittest.main()
