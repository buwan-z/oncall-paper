"""Bounded, recorded calls to the original project's configured real model.

No automatic retries. Each complete() attempt, including an HTTP or parsing
failure, consumes the shared request budget. Usage is the provider's original
object; missing usage remains None. Tests inject a transport, never a fake model
into the benchmark. Credentials and HTTP headers are never recorded.
"""
from __future__ import annotations

import copy
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


class RequestBudgetExceeded(RuntimeError):
    pass


class RealLLM:
    def __init__(self, max_requests=60, max_tokens=900, timeout=60):
        if max_requests < 1 or max_tokens < 1 or timeout <= 0:
            raise ValueError("request budget, output limit and timeout must be positive")
        self.max_requests = int(max_requests)
        self.max_tokens = int(max_tokens)
        self.timeout = float(timeout)
        self.records: list[dict[str, Any]] = []
        self._settings = None

    def _configuration(self):
        if self._settings is None:
            original_project = Path('/home/buwan/oncall/oncall-python')
            if str(original_project) not in sys.path:
                sys.path.insert(0, str(original_project))
            from oncall_agent.config import get_settings
            self._settings = get_settings()
        settings = self._settings
        if settings.llm_provider != 'openai':
            raise ValueError('configured provider is not the real OpenAI-compatible adapter')
        if not settings.openai_api_key or not settings.openai_base_url:
            raise ValueError('configured real-model endpoint or credential missing')
        base = settings.openai_base_url.rstrip('/')
        address = urllib.parse.urlparse(base)
        if not (address.scheme == 'https' or
                (address.scheme == 'http' and address.hostname in {'127.0.0.1', 'localhost', '::1'})):
            raise ValueError('real-model endpoint must use HTTPS or loopback HTTP')
        return base + '/chat/completions', settings.llm_model, settings.openai_api_key

    @staticmethod
    def _parse(content):
        if not isinstance(content, str) or not content.strip():
            raise ValueError('empty model content')
        value = content.strip()
        if value.startswith('```') and value.endswith('```'):
            lines = value.splitlines()
            value = '\n'.join(lines[1:-1])
        parsed = json.loads(value)
        if not isinstance(parsed, dict):
            raise ValueError('model result must be a JSON object')
        return parsed

    def complete(self, messages, tag):
        if len(self.records) >= self.max_requests:
            raise RequestBudgetExceeded('shared real-model request budget exhausted')
        started = time.perf_counter()
        record = {
            'request_index': len(self.records) + 1,
            'tag': tag,
            'messages': copy.deepcopy(messages),
            'request_parameters': {
                'max_tokens': self.max_tokens,
                'temperature': 0,
                'response_format': {'type': 'json_object'},
            },
            'network_attempted': False,
            'content': None,
            'parsed': None,
            'usage': None,
            'error': None,
            'latency': None,
            'model': None,
            'finish_reason': None,
        }
        # Append before configuration/network so all failed attempts are counted.
        self.records.append(record)
        try:
            endpoint, model, credential = self._configuration()
            record['model'] = model
            body = dict(record['request_parameters'], model=model, messages=record['messages'])
            request = urllib.request.Request(
                endpoint,
                data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                headers={'Authorization': 'Bearer ' + credential,
                         'Content-Type': 'application/json'},
                method='POST',
            )
            record['network_attempted'] = True
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                payload = json.loads(response.read().decode('utf-8'))
            record['model'] = payload.get('model', model)
            record['usage'] = payload.get('usage')
            choice = payload['choices'][0]
            record['finish_reason'] = choice.get('finish_reason')
            record['content'] = choice['message'].get('content')
            try:
                record['parsed'] = self._parse(record['content'])
            except (ValueError, TypeError):
                record['error'] = 'invalid_json_object_or_empty_content'
        except urllib.error.HTTPError as error:
            # Do not store remote error bodies: they may echo request headers.
            record['error'] = 'http_status_' + str(error.code)
        except urllib.error.URLError:
            record['error'] = 'transport_url_error'
        except TimeoutError:
            record['error'] = 'transport_timeout'
        except (ValueError, KeyError, IndexError, TypeError):
            record['error'] = 'configuration_or_response_schema_error'
        except Exception as error:
            # Store the exception type, never arbitrary exception text or secrets.
            record['error'] = 'unexpected_' + type(error).__name__
        finally:
            record['latency'] = time.perf_counter() - started
        return record
