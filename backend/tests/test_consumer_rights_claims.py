import hashlib,io,json,secrets,unittest,uuid
from unittest.mock import Mock,MagicMock
from mobster.consumer_rights_claims import ConsumerRightsClaimsHttp,claim_input,cursor
from mobster.rate_limit import DatabaseRateLimitMiddleware

class ConsumerRightsClaimTests(unittest.TestCase):
    def setUp(self):
        self.db=MagicMock();self.db.__enter__.return_value=self.db
        self.cur=self.db.cursor.return_value.__enter__.return_value
        self.app=Mock(return_value=[b'downstream']);self.factory=Mock(return_value=self.db)
        self.http=ConsumerRightsClaimsHttp(self.app,self.factory,True)
        self.bearer=secrets.token_urlsafe(32);self.header='Bearer '+self.bearer
        self.reference=str(uuid.uuid4());self.candidate=str(uuid.uuid4())
        self.data={'referenceId':self.reference,'candidateId':self.candidate,'expectedReferenceRevision':2,
                   'statement':'Synthetic claimant statement','evidenceSha256':'a'*64,'attested':True}
    def call(self,path,method='GET',payload=None,header=None,query='',ready=True):
        raw=json.dumps(payload).encode() if payload is not None else b''
        env=dict(PATH_INFO=path,REQUEST_METHOD=method,CONTENT_LENGTH=str(len(raw)),CONTENT_TYPE='application/json',
                 QUERY_STRING=query,HTTP_AUTHORIZATION=header if header is not None else self.header,
                 **{'wsgi.input':io.BytesIO(raw)})
        start=Mock();http=self.http if ready else ConsumerRightsClaimsHttp(self.app,self.factory)
        body=b''.join(http(env,start))
        return start.call_args.args[0],json.loads(body)
    def test_exact_input_rejects_spoof_and_false_attestation(self):
        self.assertEqual(claim_input(self.data)[0],uuid.UUID(self.reference))
        for invalid in (dict(self.data,claimantId=self.reference),dict(self.data,attested=False),dict(self.data,expectedReferenceRevision=True),
                        dict(self.data,statement=''),dict(self.data,statement='x'*1001),dict(self.data,evidenceSha256='x'*64)):
            with self.assertRaises(ValueError):claim_input(invalid)
        with self.assertRaises(ValueError):cursor('after='+self.reference+'&limit=5')
    def test_default_off_and_no_operator_credential(self):
        self.assertEqual(self.call('/me/rights/claims',ready=False)[0],'404 Not Found')
        self.assertEqual(self.call('/me/rights/claims',header='Operator '+self.bearer)[0],'401 Unauthorized')
        self.factory.assert_not_called()
    def test_intake_outage_preserves_existing_claim_access(self):
        self.http=ConsumerRightsClaimsHttp(self.app,self.factory,True,False)
        self.cur.fetchone.return_value=({'items':[]},)
        self.assertEqual(self.call('/me/rights/references')[0],'404 Not Found')
        self.assertEqual(self.call('/me/rights/claims','POST',self.data)[0],'404 Not Found')
        self.assertEqual(self.call('/me/rights/claims')[0],'200 OK')
        self.assertEqual(self.call('/me/rights/claims/'+str(uuid.uuid4())+'/withdraw','POST',{'expectedRevision':1})[0],'200 OK')

    def test_only_digest_and_exact_definer_parameters(self):
        self.cur.fetchone.return_value=({'status':'claim_only'},)
        self.assertEqual(self.call('/me/rights/claims','POST',self.data),('200 OK',{'status':'claim_only'}))
        sql,args=self.cur.execute.call_args.args
        self.assertIn('mobster_rights_claim_submit',sql)
        self.assertEqual(args[0],hashlib.sha256(self.bearer.encode()).digest())
        self.assertEqual(args[1:3],(uuid.UUID(self.reference),uuid.UUID(self.candidate)))
        self.assertNotIn(self.bearer,str(args))
        self.assertEqual(self.call('/me/rights/references/'+self.reference+'/candidates'),('200 OK',{'status':'claim_only'}))
        self.assertEqual(self.cur.execute.call_args.args[1][1],uuid.UUID(self.reference))
        self.assertEqual(self.call('/me/rights/claims',query='wrong=1')[0],'400 Bad Request')
        self.assertEqual(self.call('/me/rights/claims',payload={})[0],'400 Bad Request')
    def test_conflict_rate_and_unavailable(self):
        for value,status in (({'conflict':True},'409 Conflict'),({'limited':True},'429 Too Many Requests'),(None,'404 Not Found')):
            self.cur.fetchone.return_value=(value,)
            self.assertEqual(self.call('/me/rights/claims','POST',self.data)[0],status)
        self.assertEqual(DatabaseRateLimitMiddleware._policy('/me/rights/claims','POST'),('rights-claim-write',5,60))
