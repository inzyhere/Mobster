import io
import json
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
