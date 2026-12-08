"""Portable workbench backup. Restore always targets a new directory and pauses schedules."""
import copy
import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path
from backend.core.geo_services import GeoError


def export_project(service,project):
    with service.lock,service.store.connection() as conn:
        rows=[{'kind':r[0],'value':json.loads(r[1])} for r in conn.execute("SELECT kind,data FROM records WHERE kind LIKE 'platform_%'")]
        rows=[r for r in rows if r['value'].get('project_id')==project or r['kind']=='platform_project' and r['value']['id']==project]
        # Imported legacy map layers are included only in the local project.
        legacy=[service.asset(d['id'],project) for d in service.store.datasets()] if project=='local' else []
        files={};root=service.folder.resolve()
        def rewrite(value):
            if isinstance(value,dict):
                out={}
                for key,item in value.items():
                    if key=='_file' and item:
                        path=Path(item).resolve()
                        if root not in path.parents or not path.is_file():raise GeoError('BACKUP_SOURCE','有输入原文件无法读取，备份尚未生成',409)
                        raw=path.read_bytes();name=hashlib.sha256(raw).hexdigest()+path.suffix.lower();files[name]=raw;out[key]='files/'+name
                    else:out[key]=rewrite(item)
                return out
            if isinstance(value,list):return [rewrite(v) for v in value]
            return value
        manifest=rewrite({'format':'geoai-workbench-backup','version':1,'project_id':project,'records':rows,'legacy_datasets':legacy})
        manifest['files']={name:hashlib.sha256(raw).hexdigest() for name,raw in files.items()}
        output=io.BytesIO()
        with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as z:
            z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,allow_nan=False))
            for name,raw in files.items():z.writestr('files/'+name,raw)
        path=service.folder/(project+'-backup.zip');temporary=path.with_suffix('.zip.tmp');temporary.write_bytes(output.getvalue());temporary.replace(path)
        service.audit(project,'导出项目备份',project,'包括本项目数据、版本与记录；不含凭证或外部系统文件');return path


def restore_project(archive,destination):
    destination=Path(destination)
    if destination.exists():raise ValueError('恢复目录必须是尚不存在的新目录，不覆盖现有项目')
    with zipfile.ZipFile(archive) as z:
        if sum(i.file_size for i in z.infolist())>512*1024*1024:raise ValueError('备份展开超过512MiB，请人工核查')
        manifest=json.loads(z.read('manifest.json'))
        if manifest.get('format')!='geoai-workbench-backup' or manifest.get('version')!=1:raise ValueError('不支持的备份格式')
        files={}
        for name,sha in manifest['files'].items():
            if Path(name).name!=name:raise ValueError('备份文件名无效')
            raw=z.read('files/'+name)
            if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('备份文件校验失败')
            files[name]=raw
    allowed={'platform_project','platform_asset','platform_import','platform_table','platform_scene','platform_task','platform_app','platform_result','platform_schedule','platform_usage','platform_planning_usage','platform_audit','platform_review','platform_idempotency','platform_proposal','platform_notification','platform_capability_setting','platform_meter_event','platform_meter_setting','platform_meter_price'}
    allowed.update({'platform_ai_conversation','platform_ai_turn','platform_ai_plan_binding'})
    records=copy.deepcopy(manifest['records'])
    if any(r.get('kind') not in allowed for r in records):raise ValueError('备份包含未知记录类型')
    # Professional plans bind to the original observation/task store, which is
    # intentionally outside a project backup. Keep the conversation, not a live
    # authority to execute or read a task from the source workspace.
    records=[r for r in records if r['kind']!='platform_ai_plan_binding']
    def rewrite(value):
        if isinstance(value,dict):
            result={}
            for k,v in value.items():
                if k=='_file' and v:
                    if not isinstance(v,str) or not v.startswith('files/') or v[6:] not in files:raise ValueError('备份文件引用不完整')
                    result[k]=str((destination/'platform-files'/v[6:]).resolve())
                elif k=='project_id':result[k]='local'
                else:result[k]=rewrite(v)
            return result
        if isinstance(value,list):return [rewrite(v) for v in value]
        return value
    for r in records:
        r['value']=rewrite(r['value']);v=r['value']
        if r['kind']=='platform_project':v['id']='local'
        if r['kind']=='platform_capability_setting':v['id']='local_'+v['atom']
        if r['kind']=='platform_meter_setting':v['id']='local__metering'
        if r['kind']=='platform_ai_turn' and (v.get('professional_plan') or v.get('professional_task')):
            v.pop('professional_plan',None);v.pop('professional_task',None)
            v.update(status='needs_input',answer=str(v.get('answer',''))+'\n此对话已从备份恢复，专业任务需重新生成方案。')
        if r['kind']=='platform_meter_event' and v.get('status')=='reserved':
            v.update(status='failed',usage_status='missing',unresolved_tokens=v.get('reserved_tokens',0),reserved_tokens=0,error_code='BACKUP_RESTORED')
        if r['kind']=='platform_schedule':v['status']='paused'
        if r['kind']=='platform_task' and v['status'] not in ('succeeded','failed','cancelled'):
            v.update(status='failed',reserved_units=0,error='从备份恢复，未自动执行在途任务；请重新校验并重试。')
    destination.mkdir(parents=True);(destination/'platform-files').mkdir()
    for name,raw in files.items():(destination/'platform-files'/name).write_bytes(raw)
    database=destination/'workspace.sqlite3'
    with sqlite3.connect(database) as conn:
        conn.execute('CREATE TABLE records(kind TEXT NOT NULL,id TEXT NOT NULL,data TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(kind,id))')
        for r in records:
            v=r['value'];conn.execute('INSERT INTO records VALUES(?,?,?,?)',(r['kind'],v['id'],json.dumps(v,ensure_ascii=False,allow_nan=False),v.get('created_at','')))
        for v in manifest.get('legacy_datasets',[]):conn.execute('INSERT INTO records VALUES(?,?,?,?)',('dataset',v['id'],json.dumps(v,ensure_ascii=False),v.get('created_at','')))
    return database
