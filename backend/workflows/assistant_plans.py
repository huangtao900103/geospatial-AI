"""Preview registered operations without launching work; execute the approved snapshot.

The public API accepts business inputs, never executable code or a client-built
tool plan. Changing an input requires a new preview and a new confirmation hash.
"""
import copy
import re
import threading

from backend.core.geo_services import GeoError
from backend.workflows.execution_services import TOOLS, digest, now, uid

KIND = 'assistant_plan'
VERSION = '1.0'
SPECIAL_TOOLS = {
    'assistant_answer_reference': {'name': '读取原分析来源与下载', 'version': VERSION,
        'actual_operation': '校验原问题快照，读取已完成分析的来源或下载链接，不重新计算。'},
    'platform_capabilities': {'name': '查看平台能力说明', 'version': VERSION,
        'actual_operation': '读取平台登记能力及实际归档入口，不提交计算任务。'},
    'agri_series_trend': {'name': '归档时序趋势诊断', 'version': VERSION,
        'actual_operation': '对固定版本的归档时序执行登记的稳健趋势诊断，不下载新影像。'},
    'model_reply': {'name': '业务说明', 'version': VERSION,
        'actual_operation': '保存预览中已生成的业务说明；不提交分析或重新调用模型。'},
}
CONTROL = re.compile(
    r'(?:请)?(?:先|暂时|暂|现在|本次)?(?:不要|不必|不需要|不用|无需|别|不)(?:立即|直接|实际|自动)?(?:运行|执行|计算|启动|提交任务)'
    r'|(?:仅|只)(?:需要|要)?(?:生成|给出|提供|预览|设计|出)(?:一个|一份)?(?:分析|执行)?(?:方案|计划)'
    r'|先(?:生成|给出|提供|设计)(?:一个|一份)?(?:分析|执行)?(?:方案|计划)'
    r'|(?:先|仅|只)(?:预览|看)(?:一下)?(?:方案|计划)'
    r'|(?:待|等)(?:我|用户)?确认(?:后)?(?:再|才)(?:运行|执行|计算)'
    r'|(?:do\s+not|don[’\']t)\s+(?:run|execute)|(?:plan|preview)\s+only', re.I)


def planning_only(question):
    return bool(CONTROL.search(question))


def execution_text(question):
    # Remove only execution-control wording. Keep dates, scope and analytical
    # requirements intact; unsupported requirements must stay unsupported.
    text = CONTROL.sub('', question).strip(' ，,。；;\n')
    text = re.sub(r'(?:请)?(?:帮我)?(?:生成|给出|提供|设计)(?:一个|一份)?', '', text)
    text = re.sub(r'(?:的)?(?:分析方案|分析计划|执行方案|执行计划)(?=[，,。；;]|$)', '', text)
    return text.strip(' ，,。；;\n') or question


def _version_value(store, kind, ident):
    if kind == 'dataset':
        record = store.get_dataset(ident)
        return {key: record.get(key) for key in ('id', 'sha256', 'version', 'source_type', 'geojson')}
    if kind == 'observation':
        record = store.observations.get(ident)
        return {key: record.get(key) for key in ('id', 'metadata_sha256', 'source_id', 'assets', 'bbox')}
    if kind == 'tool':
        return TOOLS.get(ident)
    if kind == 'assistant_tool':
        if ident == 'agri_series_trend':
            from backend.agriculture.agri_trend_services import VERSION as trend_version
            return {**SPECIAL_TOOLS[ident], 'version': trend_version}
        return SPECIAL_TOOLS.get(ident)
    if kind in ('agri_research', 'agri_research_series'):
        return store.agri_research.get(ident)
    if kind == 'question':
        record = store.get('assistant_question', ident)
        if record['status'] == 'answered':
            record['answer'] = copy.deepcopy(record.get('answer_snapshot', record.get('answer')))
        return record
    if kind == 'execution':
        return store.get('execution', ident)
    if kind == 'crop_boundary':
        return store.crop_reference.administrative_boundary(ident, allow_network=False)
    if kind == 'reference_boundary':
        from backend.analysis.landcover_services import load_boundary
        return load_boundary()
    services = {'execution': 'executions', 'production': 'production', 'landcover': 'landcover',
                'cropland': 'cropland', 'agriculture': 'agriculture',
                'raster_processing': 'raster_processing', 'agriculture_atlas': 'agriculture_atlas',
                'agri_trend': 'agri_trend'}
    if kind not in services:
        raise GeoError('PLAN_SOURCE_UNSUPPORTED', '所选来源没有可校验的版本，请重新选择已导入的数据。', 422)
    return getattr(store, services[kind]).get(ident)


def validate_input_versions(store, versions):
    for item in versions:
        try:
            if item['kind'] == 'tool_inputs':
                service = getattr(store, {'raster_processing': 'raster_processing', 'agriculture_analysis': 'agriculture'}[item['id']])
                actual = service.prepare(item['inputs'])['input_fingerprint']
            else:
                actual = digest(_version_value(store, item['kind'], item['id']))
        except Exception as error:
            if isinstance(error, GeoError) or getattr(error, 'status', None) == 404 or isinstance(error, KeyError):
                raise GeoError('PLAN_INPUT_CHANGED', '计划引用的数据已不可用，请重新生成计划。', 409) from error
            raise
        if actual != item['sha256']:
            raise GeoError('PLAN_INPUT_CHANGED', '计划引用的数据或工具版本已变化，请重新生成计划后确认。', 409)


class AssistantPlanServices:
    def __init__(self, store):
        self.store = store
        self.assignment_lock = threading.RLock()

    def _raw(self, ident):
        return self.store.get(KIND, ident)

    def get(self, ident):
        return {key: copy.deepcopy(value) for key, value in self._raw(ident).items() if not key.startswith('_')}

    def list(self):
        return [self.get(item['id']) for item in self.store.list(KIND)]

    def _versions(self, context, tool):
        refs = []
        for field, kind in (('dataset_id', 'dataset'), ('observation_id', 'observation'),
                            ('reference_execution_id', 'execution'), ('reference_question_id', 'question')):
            if context.get(field):
                refs.append((kind, context[field]))
        if context.get('source_task_id'):
            refs.append((context.get('source_type', 'production'), context['source_task_id']))
        if tool and tool.get('id') in TOOLS:
            refs.append(('tool', tool['id']))
            inputs = tool.get('inputs') or {}
            if tool['id'] == 'crop_reference_analysis' and inputs.get('scope') == 'administrative':
                refs.append(('crop_boundary', inputs['region']))
            if tool['id'] == 'landcover_area' or (tool['id'] == 'crop_reference_analysis'
                                                   and inputs.get('scope') == 'xiantao_city'):
                refs.append(('reference_boundary', 'xiantao_city'))
        elif tool and tool.get('id') in SPECIAL_TOOLS:
            refs.append(('assistant_tool', tool['id']))
            if tool['id'] == 'agri_series_trend':
                refs.append(('agri_research', tool['inputs']['series_id']))
        versions = [{'kind': kind, 'id': ident, 'sha256': digest(_version_value(self.store, kind, ident))}
                    for kind, ident in dict.fromkeys(refs)]
        if tool and tool['id'] in ('raster_processing', 'agriculture_analysis'):
            service = getattr(self.store, {'raster_processing': 'raster_processing', 'agriculture_analysis': 'agriculture'}[tool['id']])
            versions.append({'kind': 'tool_inputs', 'id': tool['id'], 'inputs': copy.deepcopy(tool['inputs']),
                             'sha256': service.prepare(tool['inputs'])['input_fingerprint']})
        return versions

    def create(self, body, cancel=None):
        def stopped():
            return self.store.assistant.stopping or (bool(cancel.is_set()) if hasattr(cancel, "is_set") else bool(cancel()) if callable(cancel) else False)
        if stopped(): raise GeoError("PLANNING_CANCELLED", "已停止专业流程规划", 409)
        text, hint, context, request_id = self.store.assistant.validate_request(body)
        request_hash = digest({'question': text, 'capability_id': hint, 'context': context})
        # Model inference may take time. Serialize previews without holding the
        # workspace lock needed by data imports, cancellation and running jobs.
        with self.assignment_lock:
            if stopped(): raise GeoError("PLANNING_CANCELLED", "已停止专业流程规划", 409)
            if request_id:
                old = next((p for p in self.store.list(KIND) if p.get('request_id') == request_id), None)
                if old:
                    if old['_request_hash'] != request_hash:
                        raise GeoError('IDEMPOTENCY_CONFLICT', '同一请求标识不能改变计划输入。', 409)
                    return self.get(old['id'])
            execution_question = execution_text(text)
            execution_context = copy.deepcopy(context)
            missing, gaps, versions = [], [], []
            frozen, workflow, special, model_decision = None, None, None, None
            application_ref = None
            try:
                from backend.workflows.assistant_services import route
                intent = route(execution_question, hint)[0]
                reference = context.get('reference_question_id')
                if reference:
                    original = self.store.assistant.get(reference)
                    ref = (original.get('execution_ref') or {}).get('id')
                    if intent in ('source_quality', 'download_results') and (
                            original.get('workflow_ref') or (original.get('answer') or {}).get('trend_diagnostics')):
                        _, problem = self.store.assistant.prepare_reference_answer(
                            {'question': execution_question, 'context': context, 'capability_id': intent}, original)
                        if problem:
                            raise GeoError('PLAN_REFERENCE_CONFLICT', problem, 422)
                        special = {'kind': 'reference'}
                        frozen = {'executable': True, 'status': 'ready', 'intent': intent,
                                  'tool': {'id': 'assistant_answer_reference', 'version': VERSION,
                                           'inputs': {'question_id': reference, 'operation': intent}}}
                    elif not ref and (original.get('answer') or {}).get('provenance', {}).get('planner_mode') == 'codex_cli' and not original.get('binding'):
                        pass  # General conversational history is not a data binding.
                    elif not ref:
                        raise GeoError('PLAN_REFERENCE_REQUIRED', '该历史问题没有可校验的执行记录，请选择实际成果。', 422)
                    elif context.get('reference_execution_id') not in (None, ref):
                        raise GeoError('PLAN_REFERENCE_CONFLICT', '问题引用与执行记录不一致，请重新选择。', 422)
                    else:
                        execution_context['reference_execution_id'] = ref
                if not special:
                    execution_context.pop('reference_question_id', None)
                execution_context.pop('clarification_of', None)
                from backend.workflows.workflow_intents import prepare_workflow_question
                from backend.agriculture.agri_trend_services import prepare_trend_question
                workflow = None if special else prepare_workflow_question(self.store, execution_question, execution_context)
                trend = None if special or workflow else prepare_trend_question(self.store, execution_question, execution_context)
                if workflow is not None:
                    frozen = {'executable': workflow['executable'], 'status': workflow.get('status', 'needs_data'),
                              'intent': workflow.get('intent'), 'missing_fields': [],
                              'blocking_gaps': [] if workflow['executable'] else [workflow.get('message') or '请补充流程输入。'],
                              'tool': None}
                elif trend is not None:
                    frozen = trend
                    if trend['executable']:
                        special = {'kind': 'trend', 'inputs': copy.deepcopy(trend['inputs'])}
                elif intent == 'platform_capabilities' and not special:
                    special = {'kind': 'platform'}
                    frozen = {'executable': True, 'status': 'ready', 'intent': intent,
                              'tool': {'id': 'platform_capabilities', 'version': VERSION, 'inputs': {}}}
                elif not special:
                    gateway = getattr(self.store, 'model_gateway', None)
                    planner = getattr(self.store, 'model_planner', None)
                    if gateway and gateway.enabled and planner and intent not in ('source_quality', 'download_results'):
                        from backend.integrations.codex_gateway import CodexGatewayError
                        try:
                            model_decision = planner.plan({'question': execution_question,
                                'context': copy.deepcopy(context), 'capability_id': intent,
                                'parent_question_id': context.get('reference_question_id') or context.get('clarification_of'),
                                '_preview_only': True}, cancel=stopped)
                        except CodexGatewayError as error:
                            frozen = {'executable': False, 'status': 'needs_data', 'tool': None,
                                      'blocking_gaps': [error.message], 'model_error': error.code}
                        if model_decision:
                            kind = model_decision.get('kind')
                            if kind == 'reply':
                                audit = copy.deepcopy(model_decision.get('provenance') or {})
                                audit.update(kind='reply', planner_mode='codex_cli', answer_created_at=now())
                                answer = {'title': model_decision.get('title') or '业务说明',
                                    'summary': model_decision['message'], 'metrics': [], 'warnings': [],
                                    'chart': None, 'map_effect': 'none', 'result_ref': None,
                                    'downloads': [], 'provenance': audit}
                                special = {'kind': 'model_reply', 'answer': answer}
                                if context.get('reference_question_id'):
                                    execution_context['reference_question_id'] = context['reference_question_id']
                                frozen = {'executable': True, 'status': 'ready', 'intent': 'model_reply',
                                          'tool': {'id': 'model_reply', 'version': VERSION, 'inputs': {}}}
                            elif kind == 'clarify':
                                clarification = model_decision.get('clarification') or {}
                                frozen = {'executable': False, 'status': 'needs_data', 'tool': None,
                                    'missing_fields': clarification.get('missing_fields') or [],
                                    'blocking_gaps': [model_decision['message']]}
                            elif kind == 'execute':
                                candidate = {'question': model_decision['execution_question'],
                                             'context': model_decision['execution_context']}
                                checked_question, _, checked_context, _ = self.store.assistant.validate_request(candidate)
                                for key in ('bbox', 'dataset_id', 'observation_id', 'source_type', 'source_task_id',
                                            'reference_execution_id', 'atlas_product_sha256'):
                                    if key in execution_context and checked_context.get(key) != execution_context[key]:
                                        raise GeoError('MODEL_SCOPE_CONFLICT', '模型识别的范围或数据与当前选择不一致，请重新生成计划。', 422)
                                execution_question, execution_context = checked_question, checked_context
                                application_ref = copy.deepcopy(model_decision.get('application_ref'))
                    if frozen is None:
                        if re.match(r'^\s*(?:请)?(?:什么是|介绍|解释|科普|讲解|如何理解|如何计算|怎么计算)', execution_question):
                            frozen = {'executable': False, 'status': 'unsupported', 'tool': None,
                                'blocking_gaps': ['当前未取得经校验的业务说明；可启用已有模型服务后重试，不会转成地图计算。']}
                        else:
                            frozen = self.store.executions.prepare(execution_question, execution_context, allow_network=False)
                # A total/count-by-geometry operator cannot fulfil spatial joins
                # or grouped administrative counts. Never label it as that plan.
                if (frozen.get('tool') or {}).get('id') == 'vector_analysis' and re.search(
                        r'按(?:区域|行政区|乡镇|街道|字段)|分(?:区域|行政区|乡镇)|分组|空间连接|相交|缓冲', text + ' ' + execution_question):
                    frozen.update(executable=False, status='unsupported', blocking_gaps=[
                        '当前矢量工具支持整体空间统计、最近邻及属性指数；按区域分组、空间连接和缓冲分析尚未接入，不能用总数代替。'])
                missing = list(frozen.get('missing_fields') or [])
                gaps = list(frozen.get('blocking_gaps') or [])
                versions = self._versions({**context, **execution_context}, frozen.get('tool'))
            except Exception as error:
                if not isinstance(error, GeoError) and getattr(error, 'status', None) != 404:
                    raise
                gaps.append(getattr(error, 'message', str(error)))
                frozen = {'executable': False, 'status': 'needs_data', 'tool': None}
            executable = bool(frozen.get('executable')) and not missing and not gaps
            tool = copy.deepcopy(frozen.get('tool'))
            meta = {**TOOLS, **SPECIAL_TOOLS}.get((tool or {}).get('id'), {})
            if tool:
                tool['name'] = meta.get('name', tool['id'])
            title = '光谱指数与自动阈值分区' if workflow and executable else meta.get('name', '分析条件待补充')
            read_only = bool(special and special.get('kind') in ('reference', 'platform', 'model_reply'))
            if special and special.get('kind') == 'model_reply':
                title = special['answer']['title']
            if workflow and executable:
                steps = [{'id': node['id'], 'name': node.get('name', node['id']),
                          'description': node.get('description', '调用已登记流程节点，保留输入版本及来源。')}
                         for node in workflow['plan']['nodes']]
            elif executable:
                steps = [{'id': 'validate', 'name': '核对输入', 'description': '确认时复核数据版本、范围和参数。'},
                         {'id': 'tool', 'name': meta.get('name', '执行登记工具'), 'description': meta.get('actual_operation', '')},
                         {'id': 'collect', 'name': '返回成果与来源', 'description': '呈现实际结果、质量限制及可用下载。'}]
            else:
                steps = []
            plan = {'id': uid('assistantplan'), 'schema_version': VERSION,
                    'status': 'ready' if executable else ('unsupported' if frozen.get('status') == 'unsupported' else 'needs_data'),
                    'question': text, 'execution_question': execution_question, 'capability_id': hint,
                    'context': copy.deepcopy({**context, **execution_context}), 'original_context': copy.deepcopy(context),
                    'executable': executable, 'title': title, 'read_only': read_only,
                    'summary': (special['answer']['summary'] if special and special.get('kind') == 'model_reply' else
                                '方案已生成，确认后才会运行。' if executable else '；'.join(gaps) or '请补充：' + '、'.join(missing)),
                    'missing_fields': missing, 'blocking_gaps': gaps, 'steps': steps, 'tool': tool,
                    'input_versions': versions, 'limitations': list(meta.get('limitations', [])) + [
                        '预览只校验已登记工具和已有数据，不下载影像或边界，不生成分析结果。',
                        '未接入的算法不能自动编写或执行；公开服务可用性及质量以实际执行结果为准。'],
                    'planner': 'codex_cli' if model_decision and model_decision.get('kind') != 'fallback' else 'registered_tools',
                    'model_plan': copy.deepcopy(model_decision), 'created_at': now(), 'question_id': None,
                    'not_executed': True, 'request_id': request_id,
                    '_request_hash': request_hash, '_execution_context': execution_context,
                    '_frozen_plan': copy.deepcopy(frozen), '_workflow': copy.deepcopy(workflow),
                    '_special': copy.deepcopy(special), '_application_ref': application_ref}
            plan['plan_hash'] = digest({key: plan[key] for key in (
                'schema_version', 'question', 'execution_question', 'context', 'input_versions',
                '_execution_context', '_frozen_plan', '_workflow', '_special', '_application_ref')})
            if stopped(): raise GeoError('PLANNING_CANCELLED', '已停止专业流程规划，未保存方案', 409)
            self.store.save(KIND, plan)
            return self.get(plan['id'])

    def execute(self, ident, body):
        if not isinstance(body, dict) or set(body) != {'confirmed', 'plan_hash'} or body.get('confirmed') is not True:
            raise GeoError('PLAN_CONFIRMATION_REQUIRED', '必须明确确认所展示的计划，才能开始执行。', 400)
        with self.store.lock:
            plan = self._raw(ident)
            if body.get('plan_hash') != plan['plan_hash']:
                raise GeoError('PLAN_VERSION_CONFLICT', '确认的计划版本不一致，请重新查看计划。', 409)
            # Return the original question even if its source later changes. A
            # second click must never create a second execution.
            if plan.get('question_id'):
                return self.store.assistant.get(plan['question_id'])
            if not plan['executable']:
                raise GeoError('PLAN_NOT_EXECUTABLE', '计划仍有缺项或未接入能力，请补充后重新生成。', 409)
            request_id = 'plan:' + ident
            # Recover a crash after the question was committed but before its
            # link was saved here. Do not reinterpret or rerun that submission.
            existing = next((q for q in self.store.list('assistant_question')
                             if q.get('request_id') == request_id and q.get('approved_plan_id') == ident), None)
            if existing:
                plan.update(status='submitted', question_id=existing['id'], not_executed=False,
                            submitted_at=existing['created_at'])
                self.store.save(KIND, plan)
                return self.store.assistant.get(existing['id'])
            validate_input_versions(self.store, plan['input_versions'])
            question_body = {'question': plan['execution_question'], 'capability_id': plan['capability_id'],
                             'context': plan['_execution_context'], 'request_id': request_id}
            workflow_ref = None
            frozen = copy.deepcopy(plan['_frozen_plan'])
            if plan.get('_workflow'):
                service = self.store.analysis_workflows
                if service.stopping or self.store.assistant.stopping:
                    raise GeoError('SERVICE_STOPPING', '服务正在关闭，请稍后确认。', 503)
                old = next((job for job in service.list() if job.get('request_id') == request_id), None)
                job = old or service._create(plan['_workflow']['plan'], request_id, digest(plan['_workflow']['body']))
                workflow_ref = {'id': job['id'], 'url': '/api/analysis-workflows/' + job['id']}
                frozen = None
            elif plan.get('_special'):
                frozen = None
            else:
                frozen['approved_input_versions'] = copy.deepcopy(plan['input_versions'])
            question = self.store.assistant.create(question_body, workflow_ref=workflow_ref,
                                                   frozen_plan=frozen, approved_plan_id=ident,
                                                   approved_special=plan.get('_special'),
                                                   application_ref=plan.get('_application_ref'))
            plan.update(status='submitted', question_id=question['id'], not_executed=False, submitted_at=now())
            self.store.save(KIND, plan)
            return question
