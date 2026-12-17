"""Offline transport tests; these calls are never benchmark observations."""
import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm_adapter import RealLLM, RequestBudgetExceeded


def configured(limit=2):
    model = RealLLM(max_requests=limit)
    model._settings = SimpleNamespace(llm_provider='openai', llm_model='unit-test-only',
                                     openai_api_key='unit-test-credential',
                                     openai_base_url='https://example.invalid/v1')
    return model


class AdapterTests(unittest.TestCase):
    def test_response_and_usage_without_double_counting(self):
        usage = {'prompt_tokens': 10, 'completion_tokens': 8, 'total_tokens': 18,
                 'completion_tokens_details': {'reasoning_tokens': 5}}
        payload = {'model': 'unit-test-only', 'usage': usage,
                   'choices': [{'message': {'content': '{"status":"UNKNOWN"}'},
                                'finish_reason': 'stop'}]}
        model = configured()
        messages = [{'role': 'user', 'content': 'Return JSON.'}]
        with patch('llm_adapter.urllib.request.urlopen', return_value=io.BytesIO(json.dumps(payload).encode())):
            record = model.complete(messages, 'offline-test')
        messages.append({'role': 'user', 'content': 'A later round.'})
        self.assertEqual(len(record['messages']), 1)
        self.assertEqual(record['parsed'], {'status': 'UNKNOWN'})
        self.assertEqual(record['usage'], usage)
        self.assertIsNone(record['error'])
        self.assertNotIn('unit-test-credential', json.dumps(model.records))

    def test_failures_consume_budget_without_retry(self):
        model = configured(limit=1)
        with patch('llm_adapter.urllib.request.urlopen', side_effect=urllib.error.URLError('offline')) as call:
            result = model.complete([], 'offline-failure')
            self.assertEqual(call.call_count, 1)
        self.assertEqual(result['error'], 'transport_url_error')
        self.assertIsNone(result['usage'])
        with self.assertRaises(RequestBudgetExceeded):
            model.complete([], 'must-not-call')
        self.assertEqual(len(model.records), 1)

    def test_truncation_is_recorded_as_failure_with_actual_usage(self):
        payload = {'usage': {'total_tokens': 77}, 'choices': [
            {'message': {'content': '{"status":'}, 'finish_reason': 'length'}]}
        with patch('llm_adapter.urllib.request.urlopen', return_value=io.BytesIO(json.dumps(payload).encode())):
            result = configured().complete([], 'offline-truncation')
        self.assertIsNotNone(result['error'])
        self.assertEqual(result['finish_reason'], 'length')
        self.assertEqual(result['usage']['total_tokens'], 77)


if __name__ == '__main__':
    unittest.main()
