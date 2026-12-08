import copy
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.core.geo_services import GeoError
from backend.server import Workspace


class AssistantPlansTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.workspace = Workspace(Path(self.directory.name) / 'workspace.sqlite3', node_delay=0)
        self.dataset = self.workspace.create_dataset({'name': '实际导入的点位', 'geojson': {
            'type': 'FeatureCollection', 'features': [
                {'type': 'Feature', 'properties': {'name': name},
                 'geometry': {'type': 'Point', 'coordinates': coordinates}}
                for name, coordinates in [('A', [113.45, 30.35]), ('B', [113.46, 30.36])]]}})

    def tearDown(self):
        self.workspace.close()
        self.directory.cleanup()

    def preview(self, **extra):
        return self.workspace.assistant_plans.create({
            'question': '统计所选数据的要素数量和范围，先不要运行',
            'context': {'dataset_id': self.dataset['id']}, **extra})

    def confirm(self, plan):
        return self.workspace.assistant_plans.execute(plan['id'], {'confirmed': True, 'plan_hash': plan['plan_hash']})

    def settle(self, ident):
        for _ in range(300):
            question = self.workspace.assistant.get(ident)
            if question['status'] != 'processing':
                return question
            time.sleep(.01)
        self.fail('approved question did not settle')

    def test_preview_creates_no_questions_tasks_workers_or_network(self):
        with patch.object(self.workspace.assistant, 'launch') as assistant_worker, \
                patch.object(self.workspace.executions, 'launch') as execution_worker, \
                patch.object(self.workspace, 'create_analysis') as analysis, \
                patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('preview made network request')):
            plan = self.preview()
        self.assertEqual(plan['status'], 'ready')
        self.assertTrue(plan['not_executed'])
        self.assertIsNone(plan['question_id'])
        self.assertTrue(plan['input_versions'])
        self.assertNotIn('不要运行', plan['execution_question'])
        self.assertNotIn('_frozen_plan', plan)
        assistant_worker.assert_not_called()
        execution_worker.assert_not_called()
        analysis.assert_not_called()
        for kind in ('assistant_question', 'execution', 'analysis', 'analysis_workflow'):
            self.assertEqual(self.workspace.list(kind), [], kind)
        self.assertEqual(self.workspace.assistant_plans.get(plan['id']), plan)

    def test_confirmation_requires_exact_true_and_hash(self):
        plan = self.preview()
        for body in ({}, {'confirmed': False, 'plan_hash': plan['plan_hash']},
                     {'confirmed': 1, 'plan_hash': plan['plan_hash']},
                     {'confirmed': True, 'plan_hash': 'wrong'},
                     {'confirmed': True, 'plan_hash': plan['plan_hash'], 'context': {}}):
            with self.assertRaises(GeoError):
                self.workspace.assistant_plans.execute(plan['id'], body)
        self.assertEqual(self.workspace.assistant.list(), [])
        self.assertEqual(self.workspace.executions.list(), [])

    def test_confirm_runs_frozen_operation_and_returns_same_question(self):
        plan = self.preview()
        with patch.object(self.workspace.executions, 'prepare', side_effect=AssertionError('replanned after confirmation')), \
                patch.object(self.workspace.model_planner, 'plan', side_effect=AssertionError('model rerouted approved plan')):
            question = self.confirm(plan)
            result = self.settle(question['id'])
        self.assertEqual(result['status'], 'answered', result.get('message'))
        job = self.workspace.executions.get(result['execution_ref']['id'])
        self.assertEqual(job['status'], 'succeeded')
        self.assertEqual(job['plan_snapshot']['tool']['inputs']['dataset_id'], self.dataset['id'])
        self.assertEqual(len(self.workspace.executions.list()), 1)
        self.assertEqual(self.confirm(plan)['id'], question['id'])
        saved = self.workspace.assistant_plans.get(plan['id'])
        self.assertEqual(saved['status'], 'submitted')
        self.assertFalse(saved['not_executed'])

    def test_concurrent_confirmation_is_idempotent(self):
        plan = self.preview()
        results, failures = [], []
        def submit():
            try:
                results.append(self.confirm(plan)['id'])
            except Exception as error:
                failures.append(error)
        with patch.object(self.workspace.assistant, 'launch') as launch:
            threads = [threading.Thread(target=submit) for _ in range(5)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(3)
        self.assertEqual(failures, [])
        self.assertEqual(len(results), 5)
        self.assertEqual(len(set(results)), 1)
        launch.assert_called_once()

    def test_changed_data_is_rejected_even_if_declared_hash_was_not_updated(self):
        plan = self.preview()
        changed = copy.deepcopy(self.dataset)
        changed['geojson']['features'][0]['geometry']['coordinates'][0] = 114.0
        self.workspace.save('dataset', changed)
        with self.assertRaises(GeoError) as error:
            self.confirm(plan)
        self.assertEqual(error.exception.code, 'PLAN_INPUT_CHANGED')
        self.assertEqual(self.workspace.assistant.list(), [])

    def test_data_is_rechecked_before_worker_starts_tool(self):
        plan = self.preview()
        with patch.object(self.workspace.assistant, 'launch'):
            question = self.confirm(plan)
        changed = copy.deepcopy(self.dataset)
        changed['version'] += 1
        self.workspace.save('dataset', changed)
        with patch.object(self.workspace, 'create_analysis') as analysis:
            self.workspace.assistant.process(question['id'])
        result = self.workspace.assistant.get(question['id'])
        self.assertEqual(result['status'], 'failed')
        analysis.assert_not_called()

    def test_missing_data_or_unimplemented_grouping_cannot_execute(self):
        for body in (
                {'question': '统计所选数据的要素数量'},
                {'question': '按区域统计所选数据的对象数量', 'context': {'dataset_id': self.dataset['id']}},
                {'question': '统计所选数据的对象数量', 'context': {'dataset_id': 'not-in-this-workspace'}}):
            plan = self.workspace.assistant_plans.create(body)
            self.assertFalse(plan['executable'], plan)
            self.assertEqual(plan['steps'], [])
            with self.assertRaises(GeoError) as error:
                self.confirm(plan)
            self.assertEqual(error.exception.code, 'PLAN_NOT_EXECUTABLE')
        self.assertEqual(self.workspace.executions.list(), [])

    def test_direct_question_honors_explicit_no_execution(self):
        for question in ('统计所选数据，先不要运行', '仅生成方案，统计所选数据',
                         '统计所选数据，暂不执行', '统计所选数据，无需运行',
                         '统计所选数据，等我确认再执行', '只出方案，统计所选数据',
                         'Count imported data, do not run'):
            with self.assertRaises(GeoError) as error:
                self.workspace.assistant.create({'question': question, 'context': {'dataset_id': self.dataset['id']}})
            self.assertEqual(error.exception.code, 'PLAN_CONFIRMATION_REQUIRED')
        self.assertEqual(self.workspace.assistant.list(), [])

    def test_administrative_preview_does_not_fetch_uncached_boundary(self):
        with patch.object(self.workspace.tianditu, 'administrative', side_effect=AssertionError('downloaded boundary')) as fetch:
            plan = self.workspace.assistant_plans.create({'question': '统计武汉市2024年水稻参考面积，先不要运行'})
        self.assertFalse(plan['executable'])
        self.assertIn('边界', plan['summary'])
        fetch.assert_not_called()

    def test_input_changes_make_new_plan_and_idempotency_rejects_rebinding(self):
        plan = self.preview(request_id='preview-one')
        self.assertEqual(self.preview(request_id='preview-one')['id'], plan['id'])
        with self.assertRaises(GeoError):
            self.preview(question='计算所选数据的最近邻', request_id='preview-one')
        second = self.preview(question='计算所选数据的最近邻')
        self.assertNotEqual(second['plan_hash'], plan['plan_hash'])
        self.assertEqual(self.workspace.assistant_plans.get(plan['id']), plan)

    def test_context_must_be_finite_json(self):
        with self.assertRaises(GeoError):
            self.preview(context={'bbox': [113, 30, float('nan'), 31]})

    def test_crash_between_submission_and_plan_link_recovers_existing_question(self):
        plan = self.preview()
        with patch.object(self.workspace.assistant, 'launch'):
            question = self.confirm(plan)
        raw = self.workspace.get('assistant_plan', plan['id'])
        raw.update(status='ready', question_id=None, not_executed=True)
        self.workspace.save('assistant_plan', raw)
        changed = copy.deepcopy(self.dataset)
        changed['version'] += 1
        self.workspace.save('dataset', changed)
        self.assertEqual(self.confirm(plan)['id'], question['id'])
        self.assertEqual(len(self.workspace.assistant.list()), 1)

    def test_registered_workflow_is_frozen_before_confirmation(self):
        from scripts.verification.workflow_fixture import seed_spectral_fixture
        source = seed_spectral_fixture(self.workspace)
        with patch.object(self.workspace.analysis_workflows, 'launch') as launch:
            plan = self.workspace.assistant_plans.create({
                'question': '对所选成果计算NDVI并执行Otsu自动阈值分区，先不要运行',
                'context': {'source_type': 'production', 'source_task_id': source['id']}})
        self.assertTrue(plan['executable'], plan)
        launch.assert_not_called()
        self.assertEqual(self.workspace.analysis_workflows.list(), [])
        self.assertEqual(len(plan['steps']), 2)
        with patch.object(self.workspace.analysis_workflows, 'prepare', side_effect=AssertionError('replanned workflow')):
            question = self.confirm(plan)
            result = self.settle(question['id'])
        self.assertEqual(result['status'], 'answered', result.get('message'))
        self.assertEqual(len(self.workspace.analysis_workflows.list()), 1)
        self.assertEqual(self.confirm(plan)['id'], question['id'])
        for prompt in ('这些数据来自哪里', '下载这次分析结果'):
            follow = self.workspace.assistant_plans.create({'question': prompt,
                'context': {'reference_question_id': result['id']}})
            self.assertTrue(follow['executable'], follow)
            with patch.object(self.workspace.analysis_workflows, 'create', side_effect=AssertionError('recomputed source')):
                answer = self.settle(self.confirm(follow)['id'])
            self.assertEqual(answer['status'], 'answered', answer)
            self.assertEqual(answer['answer']['map_effect'], 'none')
            self.assertEqual(answer['answer']['downloads'], result['answer']['downloads'])
        self.assertEqual(len(self.workspace.analysis_workflows.list()), 1)

    def test_selected_current_layer_does_not_imply_current_year_landcover(self):
        for prompt in ('统计当前图层的对象数量，先生成方案', '统计所选图层的要素数量'):
            plan = self.preview(question=prompt)
            self.assertTrue(plan['executable'], plan)
            self.assertEqual(plan['tool']['inputs']['algorithm_id'], 'spatial_summary')
        for prompt in ('统计今年全市耕地面积', '统计当前图层中的2026年全市耕地面积'):
            plan = self.preview(question=prompt)
            self.assertFalse(plan['executable'], plan)

    def test_platform_description_is_read_only_and_general_explanation_is_explicit(self):
        plan = self.workspace.assistant_plans.create({'question': '这个平台可以做什么'})
        self.assertTrue(plan['executable'], plan)
        self.workspace.model_gateway.enabled = True
        with patch.object(self.workspace.model_planner, 'plan', side_effect=AssertionError('model ran')):
            question = self.settle(self.confirm(plan)['id'])
        self.assertEqual(question['status'], 'answered', question)
        self.assertEqual(self.workspace.executions.list(), [])
        self.workspace.model_gateway.enabled = False
        explanation = self.workspace.assistant_plans.create({'question': '解释一下NDVI的用途'})
        self.assertEqual(explanation['status'], 'unsupported')
        self.assertEqual(explanation['missing_fields'], [])

    def test_changed_raster_bytes_are_not_silently_rebound(self):
        from scripts.verification.workflow_fixture import seed_spectral_fixture
        source = seed_spectral_fixture(self.workspace)
        initial_questions = len(self.workspace.assistant.list())
        plan = self.workspace.assistant_plans.create({
            'question': '对所选指数成果执行Otsu自动阈值分区',
            'context': {'source_type': 'production', 'source_task_id': source['id']}})
        self.assertTrue(plan['executable'], plan)
        artifact = self.workspace.production.artifact(source['id'], 'analysis.tif')
        with artifact.open('ab') as target:
            target.write(b'changed-after-preview')
        with self.assertRaises(GeoError) as error:
            self.confirm(plan)
        self.assertEqual(error.exception.code, 'PLAN_INPUT_CHANGED')
        self.assertEqual(len(self.workspace.assistant.list()), initial_questions)

    def test_archive_trend_preserves_registered_route_and_read_only_followup(self):
        from tests.test_agri_trend import AgriTrendTest
        fixture = AgriTrendTest()
        fixture.setUp()
        try:
            self.workspace.agri_research = fixture.store.agri_research
            with patch.object(self.workspace.agri_trend, 'create', side_effect=AssertionError('computed during preview')):
                plan = self.workspace.assistant_plans.create({'question': '分析仙桃已有归档NDVI时序的稳健趋势'})
            self.assertTrue(plan['executable'], plan)
            self.assertEqual(plan['tool']['id'], 'agri_series_trend')
            with patch('backend.agriculture.agri_trend_services.prepare_trend_question', side_effect=AssertionError('rerouted trend')):
                answer = self.settle(self.confirm(plan)['id'])
            self.assertEqual(answer['status'], 'answered', answer)
            self.assertAlmostEqual(answer['answer']['trend_diagnostics']['slope_per_day'], .01)
            follow = self.workspace.assistant_plans.create({'question': '下载这次分析结果',
                'context': {'reference_question_id': answer['id']}})
            self.assertTrue(follow['executable'], follow)
            result = self.settle(self.confirm(follow)['id'])
            self.assertEqual(result['status'], 'answered', result)
            self.assertEqual(result['answer']['downloads'], answer['answer']['downloads'])
        finally:
            fixture.tearDown()

    def model_output(self, decision, **extra):
        output = {'decision': decision, 'title': '经校验的模型说明', 'message': '请补充明确的范围和时段。',
                  'application_id': '', 'parameters_json': '', 'context_json': '', 'product_id': ''}
        output.update(extra)
        return {'output': output, 'metadata': {'model': 'isolated-mock'}}

    def test_enabled_model_reply_is_frozen_and_confirmation_never_calls_model(self):
        self.workspace.model_gateway.enabled = True
        reply = self.model_output('reply', message='NDVI描述植被光谱特征，不直接认定作物或产量。')
        with patch.object(self.workspace.model_gateway, 'complete', return_value=reply) as inference, \
                patch.object(self.workspace.assistant, 'launch') as launch:
            plan = self.workspace.assistant_plans.create({'question': '解释一下NDVI的用途'})
        inference.assert_called_once()
        launch.assert_not_called()
        self.assertTrue(plan['read_only'])
        self.assertEqual(plan['planner'], 'codex_cli')
        self.assertEqual(plan['summary'], reply['output']['message'])
        with patch.object(self.workspace.model_gateway, 'complete', side_effect=AssertionError('model repeated')):
            question = self.settle(self.confirm(plan)['id'])
            self.assertEqual(self.confirm(plan)['id'], question['id'])
        self.assertEqual(question['answer']['summary'], plan['summary'])
        self.assertEqual(self.workspace.executions.list(), [])

    def test_enabled_model_clarification_is_not_executable(self):
        self.workspace.model_gateway.enabled = True
        with patch.object(self.workspace.model_gateway, 'complete', return_value=self.model_output('clarify')):
            plan = self.workspace.assistant_plans.create({'question': '帮我评估长势情况'})
        self.assertEqual(plan['status'], 'needs_data')
        self.assertIn('范围', plan['summary'])
        with self.assertRaises(GeoError):
            self.confirm(plan)
        self.assertEqual(self.workspace.assistant.list(), [])

    def test_enabled_model_validated_execution_is_frozen_without_preview_work(self):
        self.workspace.model_gateway.enabled = True
        output = self.model_output('application', application_id='layer_summary', parameters_json='{}',
                                  context_json=json.dumps({'dataset_id': self.dataset['id']}))
        with patch.object(self.workspace.model_gateway, 'complete', return_value=output) as inference, \
                patch.object(self.workspace, 'create_analysis') as computation:
            plan = self.workspace.assistant_plans.create({'question': '帮我盘点这些用户数据',
                                                        'context': {'dataset_id': self.dataset['id']}})
        inference.assert_called_once()
        computation.assert_not_called()
        self.assertTrue(plan['executable'], plan)
        self.assertEqual(plan['model_plan']['kind'], 'execute')
        self.assertEqual(plan['tool']['inputs']['dataset_id'], self.dataset['id'])
        with patch.object(self.workspace.model_gateway, 'complete', side_effect=AssertionError('model repeated')), \
                patch.object(self.workspace.executions, 'prepare', side_effect=AssertionError('replanned')):
            question = self.settle(self.confirm(plan)['id'])
        self.assertEqual(question['status'], 'answered', question)
        self.assertEqual(question['application_ref']['id'], 'layer_summary')

    def test_model_inference_does_not_hold_workspace_lock(self):
        self.workspace.model_gateway.enabled = True
        def infer(*args, **kwargs):
            acquired = []
            def other_request():
                with self.workspace.lock:
                    acquired.append(True)
            thread = threading.Thread(target=other_request)
            thread.start()
            thread.join(.5)
            self.assertEqual(acquired, [True], 'inference held global workspace lock')
            return self.model_output('reply', message='NDVI是一种植被光谱指数。')
        with patch.object(self.workspace.model_gateway, 'complete', side_effect=infer):
            plan = self.workspace.assistant_plans.create({'question': '解释一下NDVI'})
        self.assertTrue(plan['read_only'])

    def test_real_model_validation_keeps_administrative_download_disabled(self):
        self.workspace.model_gateway.enabled = True
        with patch.object(self.workspace.tianditu, 'administrative', side_effect=AssertionError('downloaded boundary')) as fetch, \
                patch.object(self.workspace.model_gateway, 'complete', side_effect=AssertionError('fixed crop route needs no model')):
            plan = self.workspace.assistant_plans.create({'question': '统计武汉市2024年水稻参考面积，先不要运行'})
        self.assertFalse(plan['executable'])
        fetch.assert_not_called()

    def test_model_rewrite_cannot_drop_original_vector_grouping_requirement(self):
        self.workspace.model_gateway.enabled = True
        output = self.model_output('application', application_id='layer_summary',
                                  parameters_json='{}', context_json='{}')
        with patch.object(self.workspace.model_gateway, 'complete', return_value=output):
            plan = self.workspace.assistant_plans.create({'question': '按区域分组统计所选数据的对象数量',
                                                        'context': {'dataset_id': self.dataset['id']}})
        self.assertEqual(plan['status'], 'unsupported', plan)
        self.assertFalse(plan['executable'])
        with self.assertRaises(GeoError):
            self.confirm(plan)
        self.assertEqual(self.workspace.executions.list(), [])


if __name__ == '__main__':
    unittest.main()
