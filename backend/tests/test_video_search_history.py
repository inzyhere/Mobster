import io
import json
import os
import uuid
import unittest
from unittest.mock import MagicMock,patch
from backend.mobster.video_search_history import parse_action,read_history,change_history
from backend.mobster.search_gateway import SearchGateway

OWNER="11111111-1111-4111-8111-111111111111"

class SearchHistoryTests(unittest.TestCase):
    def test_rejects_account_override_and_control_chars(self):
        for value in ({"action":"clear","account_id":"other"},{"action":"record","query":"a\nb"},{"action":"record","query":"   "}):
            with self.assertRaises(ValueError):
                parse_action(json.dumps(value).encode())
        self.assertEqual(parse_action(b'{"action":"record","query":"  film   noir "}'),("record","film noir"))

    def test_new_accounts_default_on_without_writing_on_get(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        self.assertEqual(read_history(db,OWNER),{"enabled":True,"queries":[]})
        self.assertFalse(any("INSERT INTO" in call.args[0] for call in cur.execute.call_args_list))

    def test_first_record_explicitly_sets_new_account_history_on(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(True,)
        cur.fetchall.return_value=[(True,"camera")]
        self.assertEqual(change_history(db,OWNER,"record","camera"),{"enabled":True,"queries":["camera"]})
        self.assertTrue(any("VALUES (%s,TRUE)" in call.args[0] for call in cur.execute.call_args_list))
        self.assertTrue(any("INSERT INTO mobster_video_search_history(" in call.args[0]
                            for call in cur.execute.call_args_list))

    def test_remove_is_account_scoped_and_normalized(self):
        import hashlib
        self.assertEqual(parse_action(b'{"action":"remove","query":"   Film Noir  "}'),("remove","Film Noir"))
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(True,)
        cur.fetchall.return_value=[(True,None)]
        self.assertEqual(change_history(db,OWNER,"remove","Film Noir"),{"enabled":True,"queries":[]})
        cur.execute.assert_any_call("DELETE FROM mobster_video_search_history WHERE account_id=%s AND query_key=%s",
                                   (OWNER,hashlib.sha256(b"film noir").hexdigest()))

    def test_disabled_history_is_not_written(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(False,)
        cur.fetchall.return_value=[(False,None)]
        self.assertEqual(change_history(db,OWNER,"record","camera"),{"enabled":False,"queries":[]})
        self.assertFalse(any("INSERT INTO mobster_video_search_history(" in call.args[0]
                             for call in cur.execute.call_args_list))

    def test_disable_deletes_only_verified_account_history(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(True,)
        cur.fetchall.return_value=[(False,None)]
        change_history(db,OWNER,"disable")
        cur.execute.assert_any_call("DELETE FROM mobster_video_search_history WHERE account_id=%s",(OWNER,))

    def test_history_requires_bearer(self):
        factory=MagicMock()
        gateway=SearchGateway(MagicMock(),enabled=True,index_connection_factory=factory,
            authenticate_bearer=lambda _:OWNER)
        start=MagicMock()
        gateway({"PATH_INFO":"/search/history","REQUEST_METHOD":"GET"},start)
        self.assertEqual(start.call_args.args[0],"401 Unauthorized")
        factory.assert_not_called()

    def test_history_uses_verified_owner(self):
        factory=MagicMock()
        gateway=SearchGateway(MagicMock(),enabled=True,index_connection_factory=factory,
            authenticate_bearer=lambda _:OWNER)
        raw=b'{"action":"clear"}'
        with patch("backend.mobster.video_search_history.change_history",return_value={"enabled":True,"queries":[]}) as change:
            start=MagicMock()
            gateway({"PATH_INFO":"/search/history","REQUEST_METHOD":"POST",
                "HTTP_AUTHORIZATION":"Bearer token","CONTENT_TYPE":"application/json",
                "CONTENT_LENGTH":str(len(raw)),"wsgi.input":io.BytesIO(raw)},start)
            self.assertEqual(start.call_args.args[0],"200 OK")
            self.assertEqual(change.call_args.args[1:],(OWNER,"clear",None))

@unittest.skipUnless(os.getenv("MOBSTER_AUTH_TEST_DATABASE_URL"), "requires disposable PostgreSQL")
class SearchHistoryPostgresTests(unittest.TestCase):
    def test_default_on_isolation_clear_remove_and_legacy_disable(self):
        import psycopg
        from psycopg import sql
        from backend.mobster.migrations import apply_migrations
        uri=os.environ["MOBSTER_AUTH_TEST_DATABASE_URL"]
        schema="search_history_"+uuid.uuid4().hex
        with psycopg.connect(uri) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with psycopg.connect(uri,options="-c search_path="+schema) as db:
                apply_migrations(db)
                a,b=str(uuid.uuid4()),str(uuid.uuid4())
                db.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,'history_alice'),(%s,'history_bob')",(a,b))
                self.assertEqual(read_history(db,a),{"enabled":True,"queries":[]})
                self.assertEqual(change_history(db,a,"record","Camera"),{"enabled":True,"queries":["Camera"]})
                self.assertEqual(change_history(db,b,"record","Sunrise"),{"enabled":True,"queries":["Sunrise"]})
                change_history(db,a,"record","camera")
                self.assertEqual(read_history(db,a)["queries"],["camera"])
                change_history(db,a,"remove","CAMERA")
                self.assertEqual(read_history(db,a)["queries"],[])
                self.assertEqual(read_history(db,b)["queries"],["Sunrise"])
                change_history(db,a,"record","Lens")
                change_history(db,a,"clear")
                self.assertEqual(read_history(db,a),{"enabled":True,"queries":[]})
                change_history(db,a,"disable")
                self.assertEqual(change_history(db,a,"record","Private"),{"enabled":False,"queries":[]})
                self.assertEqual(read_history(db,b)["queries"],["Sunrise"])
        finally:
            with psycopg.connect(uri) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
