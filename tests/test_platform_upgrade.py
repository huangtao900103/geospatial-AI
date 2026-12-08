import tempfile
import unittest
from pathlib import Path

from backend.server import Workspace
from backend.integrations.codex_gateway import CodexGatewayError
from backend.workflows.platform_backup import export_project, restore_project


class UpgradeBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Workspace(self.root / 'state.sqlite3', node_delay=0)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_compatible_receipt_preserves_provider_and_cancel_usage(self):
        class Gateway:
            enabled = True
            provider = 'openai_compatible'
            model = 'fixture-model'

            def complete(self, payload, schema, cancel=None):
                error = CodexGatewayError('MODEL_CANCELLED', 'cancelled fixture')
                error.metadata = {'provider': self.provider, 'model': self.model,
                                  'request_sent': True,
                                  'usage': {'input_tokens': 9, 'cached_input_tokens': 2, 'output_tokens': 4}}
                raise error

        with self.assertRaises(CodexGatewayError):
            self.store.platform.metering.complete('local', {}, {'type': 'object'},
                request_id='provider-fixture', gateway=Gateway())
        event = self.store.platform.all('meter_event', 'local')[0]
        self.assertEqual(event['provider'], 'openai_compatible')
        self.assertEqual(event['status'], 'cancelled')
        self.assertEqual(event['total_tokens'], 13)
        self.assertEqual(event['unresolved_tokens'], 0)

    def test_backup_restores_conversation_without_old_professional_execution_binding(self):
        p = self.store.platform
        p.put('ai_conversation', {'id': 'c1', 'project_id': 'local', 'title': '合成备份验证',
            'turn_count': 1, 'updated_at': '2026-12-01T00:00:00Z', 'last_route': 'remote_sensing'})
        p.put('ai_turn', {'id': 't1', 'project_id': 'local', 'conversation_id': 'c1',
            'status': 'answered', 'answer': '历史合成验证', 'created_at': '2026-12-01T00:00:00Z',
            'professional_plan': {'id': 'old-plan', 'executable': True},
            'professional_task': {'id': 'old-task'}})
        p.put('ai_plan_binding', {'id': 'old-plan', 'project_id': 'local', 'turn_id': 't1'})
        database = restore_project(export_project(p, 'local'), self.root / 'restored')
        restored = Workspace(database, node_delay=0)
        try:
            self.assertEqual(restored.platform.all('ai_plan_binding', 'local'), [])
            turn = restored.platform.get('ai_turn', 't1', 'local')
            self.assertNotIn('professional_plan', turn)
            self.assertNotIn('professional_task', turn)
            self.assertEqual(turn['status'], 'needs_input')
            self.assertIn('重新生成方案', turn['answer'])
        finally:
            restored.close()
