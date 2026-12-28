"""Run only against an explicitly disposable PostgreSQL instance; never production."""
import concurrent.futures
import os
import unittest
import uuid
from pathlib import Path

from backend.mobster import library_service as library

DSN = os.getenv("MOBSTER_LIBRARY_OUTBOX_TEST_DATABASE_URL")
ROOT = Path(__file__).resolve().parents[1]
OWNER = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"
PAYLOAD = {"action":"put", "url":"https://youtu.be/abcdefghijk", "title":"Video"}

@unittest.skipUnless(DSN, "requires disposable PostgreSQL")
class LibraryMutationReceiptPostgresTest(unittest.TestCase):
    def setUp(self):
        import psycopg
        self.psycopg = psycopg
        self.schema = "test_library_receipt_" + uuid.uuid4().hex
        self.db = psycopg.connect(DSN)
        self.db.execute(f'CREATE SCHEMA "{self.schema}"')
        self.db.execute(f'SET search_path TO "{self.schema}"')
        self.db.execute("CREATE TABLE fluxhub_account(account_id UUID PRIMARY KEY)")
        self.db.execute("INSERT INTO fluxhub_account VALUES (%s),(%s)", (OWNER, OTHER))
        for name in ("022_native_library.sql", "104_public_video_reactions.sql", "106_library_mutation_receipts.sql"):
            self.db.execute((ROOT / "migrations" / name).read_text())
        self.db.commit()

    def tearDown(self):
        self.db.rollback()
        self.db.execute(f'DROP SCHEMA "{self.schema}" CASCADE')
        self.db.commit()
        self.db.close()

    def test_commit_replay_does_not_move_history_timestamp(self):
        key = str(uuid.uuid4())
        self.assertEqual(library.change_entry_once(self.db, OWNER,"history",PAYLOAD,key),({"selected":True},False))
        self.db.commit()
        first=self.db.execute("SELECT recorded_at FROM mobster_library_entry WHERE account_id=%s",(OWNER,)).fetchone()[0]
        self.db.commit()
        self.assertEqual(library.change_entry_once(self.db, OWNER,"history",PAYLOAD,key),({"selected":True},True))
        self.db.commit()
        second=self.db.execute("SELECT recorded_at FROM mobster_library_entry WHERE account_id=%s",(OWNER,)).fetchone()[0]
        self.assertEqual(first,second)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_library_mutation_receipt").fetchone()[0],1)

    def test_account_scope_payload_conflict_and_atomic_rollback(self):
        key=str(uuid.uuid4())
        library.change_entry_once(self.db, OWNER,"saved",PAYLOAD,key)
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_library_entry").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_library_mutation_receipt").fetchone()[0],0)
        self.assertFalse(library.change_entry_once(self.db, OWNER,"saved",PAYLOAD,key)[1]);self.db.commit()
        with self.assertRaises(library.LibraryMutationConflict):
            library.change_entry_once(self.db, OWNER,"saved",dict(PAYLOAD,title="Changed"),key)
        self.db.rollback()
        self.assertFalse(library.change_entry_once(self.db, OTHER,"saved",PAYLOAD,key)[1]);self.db.commit()
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_library_mutation_receipt").fetchone()[0],2)

    def test_parallel_same_key_only_one_mutation(self):
        key=str(uuid.uuid4())
        def submit():
            with self.psycopg.connect(DSN) as db:
                db.execute(f'SET search_path TO "{self.schema}"')
                return library.change_entry_once(db,OWNER,"saved",PAYLOAD,key)[1]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            values=list(pool.map(lambda _: submit(), range(2)))
        self.assertEqual(sorted(values),[False,True])
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_library_entry").fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM mobster_library_mutation_receipt").fetchone()[0],1)

    def test_social_receipt_duplicate_conflict_and_shared_library_namespace(self):
        from backend.mobster.social_mutation_receipts import change_once
        self.db.execute("CREATE TABLE side_effects(owner UUID NOT NULL, target UUID NOT NULL)")
        self.db.commit()
        key = str(uuid.uuid4())
        payload = {"targetId":OTHER,"following":True}
        def handler(connection, owner, body):
            connection.execute("INSERT INTO side_effects VALUES (%s,%s)",(owner,body["targetId"]))
            return {"targetId":body["targetId"],"following":body["following"]}
        def submit():
            with self.psycopg.connect(DSN) as db:
                db.execute(f'SET search_path TO "{self.schema}"')
                return change_once(db,OWNER,"/me/follow",payload,key,handler)[1]
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _:submit(),range(2))),[False,True])
        self.assertEqual(self.db.execute("SELECT count(*) FROM side_effects").fetchone()[0],1)
        with self.assertRaises(library.LibraryMutationConflict):
            library.change_entry_once(self.db,OWNER,"saved",PAYLOAD,key)
        self.db.rollback()
        with self.assertRaises(library.LibraryMutationConflict):
            change_once(self.db,OWNER,"/me/follow",dict(payload,following=False),key,handler)
        self.db.rollback()
        self.assertEqual(self.db.execute("SELECT count(*) FROM side_effects").fetchone()[0],1)

    def test_expired_receipts_are_pruned_without_removing_young_receipts(self):
        old=str(uuid.uuid4()); young=str(uuid.uuid4())
        library.change_entry_once(self.db,OTHER,"saved",PAYLOAD,old)
        library.change_entry_once(self.db,OTHER,"liked",PAYLOAD,young)
        self.db.execute("UPDATE mobster_library_mutation_receipt SET created_at=now()-interval '31 days' WHERE mutation_id=%s",(old,))
        self.db.commit()
        library.change_entry_once(self.db,OWNER,"saved",PAYLOAD,str(uuid.uuid4())); self.db.commit()
        ids={str(row[0]) for row in self.db.execute("SELECT mutation_id FROM mobster_library_mutation_receipt WHERE account_id=%s",(OTHER,))}
        self.assertEqual(ids,{young})
