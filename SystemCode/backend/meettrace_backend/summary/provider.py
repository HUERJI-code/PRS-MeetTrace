"""Explicit HTTPS Chat Completions adapter, with bounded retries and no logging."""
import hashlib
import json
import os
import time
from urllib.parse import urlsplit
import httpx
from .service import GroundedSummaryService, SummaryFailure


REASONING_EFFORTS = ('none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max')


class ChatCompletion:
    def __init__(self, *, endpoint, model, api_key, attempts=2, max_completion_tokens=2500,
                 reasoning_effort=None, transport=None):
        url = urlsplit(endpoint)
        if url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError('Summary endpoint must be an explicit HTTPS URL without credentials/query')
        if not isinstance(model, str) or not model.strip() or len(model) > 200:
            raise ValueError('Summary model must be configured')
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError('Summary API key must be configured')
        if type(attempts) is not int or not 1 <= attempts <= 3:
            raise ValueError('Invalid provider attempt budget')
        if type(max_completion_tokens) is not int or not 128 <= max_completion_tokens <= 8000:
            raise ValueError('Invalid completion token budget')
        if reasoning_effort is not None and reasoning_effort not in REASONING_EFFORTS:
            raise ValueError('Invalid reasoning effort')
        self.endpoint, self.model, self._api_key = endpoint, model, api_key
        self.attempts, self.max_completion_tokens = attempts, max_completion_tokens
        self.reasoning_effort = reasoning_effort
        self.transport = transport
        identity = [endpoint, model, attempts, max_completion_tokens]
        # Omitting effort preserves the original payload and provider identity.
        if reasoning_effort is not None:
            identity.append({'reasoning_effort': reasoning_effort})
        self.identity = hashlib.sha256(json.dumps(identity).encode()).hexdigest()

    def __call__(self, messages, context):
        payload = {'model': self.model, 'messages': messages, 'response_format': {'type': 'json_object'},
                   'max_completion_tokens': self.max_completion_tokens}
        if self.reasoning_effort is not None:
            payload['reasoning_effort'] = self.reasoning_effort
        for attempt in range(self.attempts):
            context.check()
            timeout = min(15.0, context.deadline - time.monotonic())
            if timeout <= 0:
                context.check()
            retry = False
            try:
                with httpx.Client(transport=self.transport, trust_env=False, follow_redirects=False,
                                  timeout=max(.001, timeout)) as client:
                    with client.stream('POST', self.endpoint, json=payload,
                                       headers={'Authorization': 'Bearer ' + self._api_key}) as response:
                        context.check()
                        if response.status_code in (429, 500, 502, 503, 504):
                            retry = True
                        elif response.status_code != 200:
                            raise SummaryFailure('summary_provider_rejected')
                        else:
                            raw = bytearray()
                            for block in response.iter_bytes(chunk_size=8192):
                                context.check()
                                raw.extend(block)
                                if len(raw) > 256000:
                                    raise SummaryFailure('summary_response_too_large')
                            data = json.loads(raw)
                            choices = data['choices']
                            if len(choices) != 1 or choices[0]['finish_reason'] != 'stop':
                                raise SummaryFailure('summary_response_incomplete')
                            message = choices[0]['message']
                            if message.get('refusal') or not isinstance(message.get('content'), str):
                                raise SummaryFailure('summary_response_invalid')
                            context.check()
                            return message['content']
            except httpx.TransportError:
                retry = True
            except (ValueError, KeyError, TypeError, IndexError):
                raise SummaryFailure('summary_response_invalid') from None
            if not retry or attempt + 1 == self.attempts:
                raise SummaryFailure('summary_provider_unavailable') from None
            context.stop.wait(min(.5 * (attempt + 1), max(0, context.deadline - time.monotonic())))
            context.check()
        raise SummaryFailure('summary_provider_unavailable')


def build_from_env():
    """Call explicitly at app setup; never enables paid calls by import alone."""
    completion = ChatCompletion(endpoint=os.environ.get('MEETTRACE_SUMMARY_ENDPOINT', ''),
        model=os.environ.get('MEETTRACE_SUMMARY_MODEL', ''), api_key=os.environ.get('MEETTRACE_SUMMARY_API_KEY', ''),
        reasoning_effort=os.environ.get('MEETTRACE_SUMMARY_REASONING_EFFORT'))
    return GroundedSummaryService(completion)
