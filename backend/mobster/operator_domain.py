"""Independent Admin host and certificate association, default off.

Digital Asset Links are public metadata, not owner admission. No database call
or consumer credential is needed to serve the specific Admin association.
"""
import base64
import json
import re

ADMIN_HOST = 'admin.mobster.online'
ADMIN_PACKAGE = 'online.mobster.admin'
_FP = re.compile(r'(?:[0-9A-F]{2}:){31}[0-9A-F]{2}')


def operator_association(environ, consumer_passkey):
    if environ.get('MOBSTER_OPERATOR_ASSOCIATION_READY', '').strip().lower() != 'true':
        return None
    fingerprint = environ.get('MOBSTER_OPERATOR_CERT_SHA256', '').strip().upper()
    if (consumer_passkey is None or not _FP.fullmatch(fingerprint)
            or environ.get('MOBSTER_OPERATOR_RP_ID') != ADMIN_HOST
            or consumer_passkey.rp_id == ADMIN_HOST):
        return None
    digest = bytes.fromhex(fingerprint.replace(':', ''))
    origin = 'android:apk-key-hash:' + base64.urlsafe_b64encode(digest).decode('ascii').rstrip('=')
    if (environ.get('MOBSTER_OPERATOR_ANDROID_ORIGIN') != origin
            or origin in consumer_passkey.expected_origins):
        return None
    return [{'relation': ['delegate_permission/common.get_login_creds'],
             'target': {'namespace': 'android_app', 'package_name': ADMIN_PACKAGE,
                        'sha256_cert_fingerprints': [fingerprint]}}]


class OperatorDomainMiddleware:
    def __init__(self, application, association):
        self.application = application
        self.association = association

    @staticmethod
    def _reply(start_response, status, body=b'', extra=()):
        start_response(status, [('Content-Length', str(len(body))),
                                ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'), *extra])
        return [body]

    def __call__(self, environ, start_response):
        # Never use a client-controlled X-Forwarded-Host. Host is only a
        # routing restriction; the server still requires all operator proofs.
        host = environ.get('HTTP_HOST', '').lower()
        admin = host in (ADMIN_HOST, ADMIN_HOST + ':443')
        path = environ.get('PATH_INFO', '')
        operator = path == '/v1/admin' or path.startswith('/v1/admin/')
        if operator and not admin:
            return self._reply(start_response, '404 Not Found')
        if not admin:
            return self.application(environ, start_response)
        if path == '/.well-known/assetlinks.json':
            if environ.get('REQUEST_METHOD') != 'GET':
                return self._reply(start_response, '405 Method Not Allowed', extra=(('Allow', 'GET'),))
            if not self.association or environ.get('QUERY_STRING', ''):
                return self._reply(start_response, '404 Not Found')
            body = json.dumps(self.association, separators=(',', ':')).encode('utf-8')
            return self._reply(start_response, '200 OK', body, (('Content-Type', 'application/json'),))
        if operator and self.association:
            return self.application(environ, start_response)
        if path == '/health' and environ.get('REQUEST_METHOD') == 'GET':
            return self.application(environ, start_response)
        return self._reply(start_response, '404 Not Found')
