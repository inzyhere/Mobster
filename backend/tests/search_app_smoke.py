"""Check the versioned search route on the verifier's disposable cluster only."""
import io
import json
import os
from pathlib import Path
import runpy
import secrets
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import urlencode

import psycopg

from backend.tests.native_postgres import NativePostgres
from backend.tests.test_native_accounts_postgres import TestAuthenticator


def check_app(pg, queries):
    if not isinstance(pg, NativePostgres) or not pg.started:
        raise ValueError("a running disposable PostgreSQL cluster is required")
    queries = tuple(queries)[:8]
    if not queries:
        raise ValueError("no cases")
    root = Path(__file__).resolve().parents[1]
    settings = {
        "DATABASE_URL": pg.get_uri(),
        "MOBSTER_CURSOR_SECRET_HEX": secrets.token_hex(32),
        "MOBSTER_SEARCH_GATEWAY_ENABLED": "true",
        "MOBSTER_WEBAUTHN_RP_ID": TestAuthenticator.rp,
        "MOBSTER_WEBAUTHN_RP_NAME": "Mobster",
        "MOBSTER_WEBAUTHN_ORIGINS": json.dumps(["https://" + TestAuthenticator.rp]),
    }
    # The CLI owns the process. Do this only after the discovery worker
    # closes. No inherited service DSNs, model switches or cloud accounts.
    sys.path.insert(0, str(root))
    try:
        with patch.dict(os.environ, settings, clear=True):
            runtime = runpy.run_path(str(root / 'wsgi.py'))
            try:
                return exercise(runtime, queries)
            finally:
                runtime['discovery'].close()
                runtime['connect_database'].close()
    finally:
        sys.path.pop(0)


def exercise(runtime, queries):
    requests = 0

    def call(path, *, body=None, params=None, token=None, expected=200):
        nonlocal requests
        requests += 1
        raw = json.dumps(body).encode() if body is not None else b''
        env = {'REQUEST_METHOD': 'POST' if body is not None else 'GET',
               'PATH_INFO': '/v1' + path, 'QUERY_STRING': urlencode(params or {}),
               'REMOTE_ADDR': '127.0.0.1', 'wsgi.input': io.BytesIO(raw),
               'CONTENT_LENGTH': str(len(raw)), 'CONTENT_TYPE': 'application/json'}
        if token:
            env['HTTP_AUTHORIZATION'] = 'Bearer ' + token
        status = []
        def start_response(code, headers, exc_info=None):
            if exc_info is not None:
                raise exc_info[1].with_traceback(exc_info[2])
            status.append(code)
        value = b''.join(runtime['app'](env, start_response))
        if len(status) != 1 or not status[0].startswith(str(expected) + ' '):
            raise RuntimeError(f'{path} expected {expected}, got {status}')
        return json.loads(value)

    def signup():
        options = call('/auth/accounts', body={'credentialMethod': 'passkey'})
        credential = TestAuthenticator().response(options, True)
        session = call('/auth/passkeys/signup/verify',
                       body={'challengeId': options['challengeId'], 'credential': credential})
        return session['accessToken']

    first, second = signup(), signup()
    empty = {'enabled': True, 'queries': []}
    if call('/search/history', token=first) != empty:
        raise RuntimeError('unexpected initial history')
    call('/search/history', token=first, body={'action': 'record', 'query': queries[0]})
    expected_history = {'enabled': True, 'queries': [queries[0]]}
    if call('/search/history', token=first) != expected_history:
        raise RuntimeError('submitted search history missing')
    if call('/search/history', token=second) != empty:
        raise RuntimeError('history isolation failed')
    disabled = {'enabled': False, 'queries': []}
    if (call('/search/history', token=second, body={'action': 'disable'}) != disabled
            or call('/search/history', token=second,
                    body={'action': 'record', 'query': queries[0]}) != disabled):
        raise RuntimeError('explicit history opt-out ignored')
    answered = 0
    for query in queries:
        params = {'kind': 'refresh', 'page': 0, 'limit': 20, 'q': query}
        guest = call('/search', params=params)
        auth = call('/search', params=dict(params, personalized=1), token=first)
        for result in (guest, auth):
            if result.get('query') != query or 'recheck_after_seconds' not in result:
                raise RuntimeError('client refresh contract mismatch')
            if any(r.get('content_type') != 'video' or r.get('playback_policy') != 'source_page_only'
                   for r in result['results']):
                raise RuntimeError('invalid permissions in search response')
        if sorted(r['video_id'] for r in guest['results']) != sorted(r['video_id'] for r in auth['results']):
            raise RuntimeError('new account personalization changed candidate set')
        if auth['results']:
            if not auth['personalized'] or guest['personalized']:
                raise RuntimeError('personalization did not run on a nonempty page')
            answered += 1
    if call('/search/history', token=first) != expected_history:
        raise RuntimeError('read-only search recorded history')
    if runtime['discovery'].worker is not None:
        raise RuntimeError('refresh launched a new discovery worker')
    if not call('/auth/logout', body={}, token=first)['revoked']:
        raise RuntimeError('logout failed')
    call('/search', params=dict(params, personalized=1), token=first, expected=401)
    if call('/search/history', token=second) != disabled:
        raise RuntimeError('second account history changed after logout of first account')
    with runtime['connect_database']() as db:
        if not db.execute("SELECT EXISTS (SELECT 1 FROM api_rate_limit_bucket)").fetchone()[0]:
            raise RuntimeError('rate limiter was not exercised')
    return {'wsgi_requests': requests, 'guest_and_account_queries': len(queries),
            'personalized_nonempty': answered, 'passkey_test_accounts': 2,
            'history_isolated': True, 'revoked_session_rejected': True,
            'rate_limit_buckets_present': True, 'new_discovery_worker': False}


if __name__ == '__main__':
    from backend.mobster.migrations import apply_migrations
    with tempfile.TemporaryDirectory(prefix='mobster-api-check-') as directory:
        cluster = NativePostgres(directory, locale_name='C.UTF-8')
        try:
            with psycopg.connect(cluster.get_uri()) as db:
                apply_migrations(db)
            print(json.dumps(check_app(cluster, ('public video',))))
        finally:
            cluster.cleanup()
