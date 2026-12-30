import json
import unittest
from types import SimpleNamespace
from mobster.operator_domain import OperatorDomainMiddleware, operator_association

FP = ':'.join(['AA'] * 32)
ORIGIN = 'android:apk-key-hash:' + 'qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqo'
BASE = {'MOBSTER_OPERATOR_ASSOCIATION_READY':'true','MOBSTER_OPERATOR_RP_ID':'admin.mobster.online',
        'MOBSTER_OPERATOR_CERT_SHA256': FP,'MOBSTER_OPERATOR_ANDROID_ORIGIN':ORIGIN}
CONSUMER=SimpleNamespace(rp_id='mobster.online',expected_origins=('https://mobster.online',))

class OperatorDomainTests(unittest.TestCase):
    def call(self, host, path, assoc=None, method='GET', query='', forwarded=''):
        states=[]
        def child(env,start):
            start('202 Accepted',[])
            return [b'child']
        app=OperatorDomainMiddleware(child,assoc)
        body=b''.join(app({'HTTP_HOST':host,'HTTP_X_FORWARDED_HOST':forwarded,'PATH_INFO':path,
                          'REQUEST_METHOD':method,'QUERY_STRING':query},lambda s,h:states.append((s,dict(h)))))
        return (*states[0],body)
    def test_exact_association(self):
        a=operator_association(BASE,CONSUMER)
        self.assertEqual(a[0]['target']['package_name'],'online.mobster.admin')
        self.assertEqual(a[0]['target']['sha256_cert_fingerprints'],[FP])
        self.assertEqual(a[0]['relation'],['delegate_permission/common.get_login_creds'])
    def test_missing_mismatch_and_consumer_overlap(self):
        for e in ({},BASE|{'MOBSTER_OPERATOR_CERT_SHA256':FP+','+FP},BASE|{'MOBSTER_OPERATOR_ANDROID_ORIGIN':'wrong'},BASE|{'MOBSTER_OPERATOR_RP_ID':'mobster.online'}):
            self.assertIsNone(operator_association(e,CONSUMER))
        self.assertIsNone(operator_association(BASE,None))
        self.assertIsNone(operator_association(BASE,SimpleNamespace(rp_id='mobster.online',expected_origins=(ORIGIN,))))
    def test_public_dal_does_not_reach_child(self):
        a=operator_association(BASE,CONSUMER)
        status,h,body=self.call('admin.mobster.online','/.well-known/assetlinks.json',a)
        self.assertEqual(status,'200 OK');self.assertEqual(h['Content-Type'],'application/json');self.assertEqual(json.loads(body),a)
        self.assertEqual(self.call('admin.mobster.online','/.well-known/assetlinks.json')[0],'404 Not Found')
        self.assertEqual(self.call('admin.mobster.online','/.well-known/assetlinks.json',a,'POST')[0],'405 Method Not Allowed')
        self.assertEqual(self.call('admin.mobster.online','/.well-known/assetlinks.json',a,query='x=y')[0],'404 Not Found')
    def test_host_boundaries(self):
        a=operator_association(BASE,CONSUMER)
        for host in ('mobster.online','admin.mobster.online.example','admin.mobster.online:80',''):
            self.assertEqual(self.call(host,'/v1/admin/auth/options',a,forwarded='admin.mobster.online')[0],'404 Not Found')
        self.assertEqual(self.call('admin.mobster.online','/v1/admin/auth/options',a)[0],'202 Accepted')
        self.assertEqual(self.call('admin.mobster.online','/v1/admin/auth/options')[0],'404 Not Found')
        self.assertEqual(self.call('admin.mobster.online','/v1/feed',a)[0],'404 Not Found')
        self.assertEqual(self.call('mobster.online','/.well-known/assetlinks.json',a)[0],'202 Accepted')

if __name__ == '__main__': unittest.main()
