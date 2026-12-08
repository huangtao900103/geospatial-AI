"""Receipt-based model metering; reservations are admission controls, never billed tokens."""
import copy
import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo
from backend.core.geo_services import GeoError
from backend.integrations.codex_gateway import CodexGatewayError, normalize_usage

ZONE = ZoneInfo('Asia/Shanghai')
NOT_SENT = {'CODEX_DISABLED','CODEX_BUSY','CODEX_INVALID_INPUT','CODEX_INVALID_SCHEMA','CODEX_UNAVAILABLE','CODEX_NOT_LOGGED_IN'}
TOKEN_KEYS = ('input_tokens','cached_input_tokens','uncached_input_tokens','output_tokens','total_tokens')

def stamp(): return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def month(): return datetime.now(ZONE).strftime('%Y-%m')
def fail(message, code='METERING_VALIDATION', status=422): raise GeoError(code,message,status)
def integer(value, name, low=0, high=10**12):
    if isinstance(value,bool) or not isinstance(value,int) or not low <= value <= high: fail(name+'须为允许范围内的整数')
    return value

def safe_event(event): return {k:copy.deepcopy(v) for k,v in event.items() if not k.startswith('_')}

def query_value(query,key,default=''):
    value=query.get(key,default)
    if isinstance(value,list):value=value[0] if value else default
    return value

class PlatformMetering:
    def __init__(self, platform):
        self.p=platform
        # Restarted calls have no trustworthy completion receipt. Preserve their
        # reserved budget as unresolved risk instead of treating it as zero use.
        for row in self.p.all('meter_event'):
            if row.get('status')=='reserved':
                row.update(status='failed',usage_status='missing',error_code='SERVICE_RESTARTED',finished_at=stamp(),unresolved_tokens=row.get('reserved_tokens',0),reserved_tokens=0)
                self.p.put('meter_event',row)

    def settings(self,project):
        rows=self.p.all('meter_setting',project)
        return rows[0] if rows else {'id':project+'__metering','project_id':project,'revision':1,'monthly_token_budget':None,'reservation_tokens':16000,'alert_percent':80,'block_on_limit':True}

    def save_settings(self,project,body):
        old=self.settings(project)
        if body.get('base_revision')!=old['revision']:fail('计量配置已变更，请刷新后重试','REVISION_CONFLICT',409)
        budget=body.get('monthly_token_budget')
        if budget is not None:integer(budget,'月Token预算')
        reservation=integer(body.get('reservation_tokens',old['reservation_tokens']),'单次风险预占',1,2000000)
        alert=integer(body.get('alert_percent',old['alert_percent']),'提醒比例',1,100)
        block=body.get('block_on_limit',old['block_on_limit'])
        if not isinstance(block,bool):fail('超预算拦截须为布尔值')
        value={**old,'revision':old['revision']+1,'monthly_token_budget':budget,'reservation_tokens':reservation,'alert_percent':alert,'block_on_limit':block,'updated_at':stamp()}
        self.p.put('meter_setting',value);self.p.audit(project,'更新Token准入预算',value['id'],json.dumps({'revision':value['revision'],'monthly_token_budget':budget,'reservation_tokens':reservation,'alert_percent':alert,'block_on_limit':block},ensure_ascii=False));return value

    def prices(self,project):return sorted(self.p.all('meter_price',project),key=lambda r:r['created_at'],reverse=True)

    def save_price(self,project,body):
        model=str(body.get('model') or '').strip()
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}',model):fail('请填写模型的准确标识')
        currency=body.get('currency')
        if currency not in ('CNY','USD'):fail('币种须为CNY或USD')
        rates={}
        for key in ('input_per_million','cached_input_per_million','output_per_million'):
            try:
                if isinstance(body.get(key),bool):raise ValueError()
                value=Decimal(str(body.get(key)))
                if not value.is_finite() or not 0<=value<=1000000:raise ValueError()
            except (InvalidOperation,ValueError):fail('三项单价须为0至1000000的有限数值')
            rates[key]=str(value)
        versions=[p['version'] for p in self.prices(project) if p['model']==model]
        record={'id':'price_'+uuid.uuid4().hex[:16],'project_id':project,'created_at':stamp(),'model':model,'currency':currency,'version':max(versions,default=0)+1,**rates,'source':'项目管理员配置，仅供参考测算'}
        self.p.put('meter_price',record);self.p.audit(project,'新增Token参考价目版本',record['id'],model);return record

    def rows(self,project,period):
        rows=[r for r in self.p.all('meter_event',project) if r['period']==period]
        # Old call logs have no receipt or risk reservation. Expose the gap,
        # without manufacturing consumption or retrospectively charging it.
        for old in self.p.all('planning_usage',project):
            if old.get('metering_event_id'):continue
            try:old_month=datetime.fromisoformat(old['created_at']).astimezone(ZONE).strftime('%Y-%m')
            except (KeyError,ValueError):continue
            if old_month!=period:continue
            rows.append({'id':'legacy_'+old['id'],'project_id':project,'period':period,'created_at':old['created_at'],'finished_at':old['created_at'],'request_id':old.get('request_id'),'operation':'legacy_planning','model':old.get('model') or '未记录模型','provider':old.get('provider') or '未记录','status':'succeeded' if old.get('quantity')==1 else 'failed','usage_status':'missing','source':'legacy_log','reserved_tokens':0,'unresolved_tokens':0,'reference_cost':None,**{k:None for k in TOKEN_KEYS}})
        return sorted(rows,key=lambda r:r['created_at'],reverse=True)

    def budget(self,project,period):
        settings=self.settings(project);rows=self.rows(project,period)
        used=sum(r.get('total_tokens') or 0 for r in rows)
        reserved=sum(r.get('reserved_tokens',0) for r in rows);unresolved=sum(r.get('unresolved_tokens',0) for r in rows)
        limit=settings['monthly_token_budget'];committed=used+reserved+unresolved
        percent=round(committed/limit*100,2) if limit else (100 if limit==0 else None)
        return {'project_consumed_tokens':used,'reserved_tokens':reserved,'unresolved_tokens':unresolved,'remaining_tokens':None if limit is None else max(0,limit-committed),'over_budget_tokens':0 if limit is None else max(0,committed-limit),'budget_percent':percent,'alert':limit is not None and (limit==0 or committed>=limit*settings['alert_percent']/100),'monthly_token_budget':limit}

    def summarize(self,rows):
        metered=[r for r in rows if r['status']!='not_sent']
        result={'calls':len(rows),'confirmed_calls':sum(r.get('total_tokens') is not None for r in rows),'unknown_calls':sum(r.get('total_tokens') is None and r['status'] not in ('reserved','not_sent') for r in rows),'not_sent_calls':sum(r['status']=='not_sent' for r in rows),'legacy_unmetered_calls':sum(r.get('source')=='legacy_log' for r in rows),'known_total_tokens':sum(r.get('total_tokens') or 0 for r in rows),'reference_costs':[],'unpriced_calls':sum(r.get('total_tokens') is not None and r.get('reference_cost') is None for r in rows)}
        for key in TOKEN_KEYS:
            result[key]=sum(r[key] for r in metered) if metered and all(r.get(key) is not None for r in metered) else None
        costs={}
        for row in rows:
            cost=row.get('reference_cost')
            if cost:costs[cost['currency']]=costs.get(cost['currency'],Decimal(0))+Decimal(str(cost['amount']))
        result['reference_costs']=[{'currency':k,'amount':float(v)} for k,v in sorted(costs.items())]
        return result

    def report(self,project,query=None):
        with self.p.lock:return self._report(project,query)

    def _report(self,project,query=None):
        query=query or {};period=str(query_value(query,'period',month()));model=str(query_value(query,'model',''))
        if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',period):fail('月份格式应为YYYY-MM')
        rows=self.rows(project,period);models=sorted({r['model'] for r in rows}|{p['model'] for p in self.prices(project)})
        filtered=[r for r in rows if not model or r['model']==model]
        return {'period':period,'project_id':project,'settings':self.settings(project),'summary':{**self.summarize(filtered),**self.budget(project,period)},'models':models,'by_model':[{'model':m,**self.summarize([r for r in rows if r['model']==m])} for m in models],'events':[safe_event(r) for r in filtered],'prices':self.prices(project),'limit_note':'按调用发起时间（北京时间）归月；预算为项目整月所有模型的调用准入控制。每次按管理员设置的风险预占值检查，非Token实测或提供商硬限额；回执超过预占仍如实记录。无回执保留预占等待核对；历史无回执记录无法追溯消耗。参考费用按调用时价目版本计算，不作为应收账单。'}

    def reconcile(self,project,ident,body):
        row=self.p.get('meter_event',ident,project)
        note=str(body.get('note') or '').strip()
        if body.get('release_reservation') is not True or len(note)<3 or len(note)>1000:fail('请明确释放风险预占，并填写3至1000字核对说明')
        if row['status']=='reserved':fail('在途调用不能释放风险预占','METERING_BUSY',409)
        if not row.get('unresolved_tokens'):fail('此记录没有待核对的风险预占')
        row['reconciliation']={'note':note,'at':stamp(),'actor':'本机所有者','released_tokens':row['unresolved_tokens']};row['unresolved_tokens']=0
        self.p.put('meter_event',row);self.p.audit(project,'核对并释放Token风险预占',ident,note);return safe_event(row)

    def _cost(self,row):
        price=row.get('price_snapshot');usage=row
        if not price or row['model']!=price['model'] or any(usage.get(k) is None for k in ('uncached_input_tokens','cached_input_tokens','output_tokens')):return None
        amount=sum(Decimal(usage[k])*Decimal(price[rate]) for k,rate in [('uncached_input_tokens','input_per_million'),('cached_input_tokens','cached_input_per_million'),('output_tokens','output_per_million')])/Decimal(1000000)
        return {'currency':price['currency'],'amount':float(amount.quantize(Decimal('0.00000001'))),'price_version':price['version'],'price_id':price['id']}

    def complete(self,project,payload,schema,cancel=None,request_id=None,operation='platform_scene',gateway=None):
        gateway=gateway or self.p.store.model_gateway
        request_id=str(request_id or uuid.uuid4().hex)
        fingerprint=hashlib.sha256(json.dumps({'payload':payload,'schema':schema},sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        ident='meter_'+hashlib.sha256((project+'|'+operation+'|'+request_id).encode()).hexdigest()[:24]
        with self.p.lock:
            self.p.project(project)
            previous=next((r for r in self.p.all('meter_event',project) if r['id']==ident),None)
            if previous:
                if previous['_request_hash']!=fingerprint:fail('同一模型请求标识的内容已变化','IDEMPOTENCY_CONFLICT',409)
                if previous.get('_meter_response'):return copy.deepcopy(previous['_meter_response'])
                fail('该模型请求已受理，请查看调用记录；重试须使用新请求标识','MODEL_REQUEST_EXISTS',409)
            setting=self.settings(project);budget=self.budget(project,month());reserve=setting['reservation_tokens']
            if setting['block_on_limit'] and budget['remaining_tokens'] is not None and budget['remaining_tokens']<reserve:
                self.p.audit(project,'Token预算阻止模型调用',request_id,'当前可用预算不足以覆盖单次风险预占')
                raise CodexGatewayError('TOKEN_BUDGET_EXCEEDED','项目Token预算不足以覆盖本次风险预占，请调整预算或核对未回执调用。')
            model=getattr(gateway,'model',None) or 'codex-default';price=next((p for p in self.prices(project) if p['model']==model),None)
            row={'id':ident,'project_id':project,'period':month(),'created_at':stamp(),'request_id':request_id,'operation':operation,'provider':getattr(gateway,'provider','codex_cli'),'model':model,'status':'reserved','usage_status':'missing','reserved_tokens':reserve,'unresolved_tokens':0,'reservation_basis':'项目配置固定风险预占，不是实测Token','budget_snapshot':copy.deepcopy(setting),'price_snapshot':copy.deepcopy(price),'reference_cost':None,'_request_hash':fingerprint,**{k:None for k in TOKEN_KEYS}}
            self.p.put('meter_event',row)
        start=time.monotonic();answer=None;error=None
        try:
            answer=gateway.complete(payload,schema,cancel=cancel)
            return answer
        except Exception as exc:
            error=exc;raise
        finally:
            with self.p.lock:
                metadata=(answer.get('metadata') or {}) if answer else getattr(error,'metadata',{}) or {}
                usage=normalize_usage(metadata.get('usage'))
                code=str(getattr(error,'code','MODEL_FAILED')) if error else None
                not_sent=bool(error and (code in NOT_SENT or metadata.get('request_sent') is False))
                row.update(**{k:usage.get(k) for k in TOKEN_KEYS},usage_status='not_sent' if not_sent else usage['receipt_status'],status='not_sent' if not_sent else 'cancelled' if code in ('CODEX_CANCELLED','MODEL_CANCELLED') else 'failed' if error else 'succeeded',error_code=code,finished_at=stamp(),duration_ms=round((time.monotonic()-start)*1000),reserved_tokens=0,unresolved_tokens=reserve if usage.get('total_tokens') is None and not not_sent else 0)
                if metadata.get('provider'):row['provider']=str(metadata['provider'])[:64]
                if metadata.get('model'):row['model']=str(metadata['model'])[:96]
                row['reference_cost']=self._cost(row)
                if answer is not None:
                    answer.setdefault('metadata',{}).update(metering_event_id=ident,project_id=project,usage=usage)
                    row['_meter_response']=copy.deepcopy(answer)
                self.p.put('meter_event',row)
                self.p.audit(project,'模型调用'+row['status'],ident,'实测Token='+str(row['total_tokens'])+'；回执='+row['usage_status'])
