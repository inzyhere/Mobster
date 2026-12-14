import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.video_safety_review import apply_reviews, coverage
from backend.mobster.search_gateway import SearchGateway
from backend.mobster.video_index import search_index

class VideoSafetyReviewTests(unittest.TestCase):
    def test_unreviewed_index_is_preserved_and_reported(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(624,20,0,0,0,624)
        self.assertEqual(coverage(db)["unknown"],624)
        sql=cur.execute.call_args.args[0]
        self.assertIn("LEFT JOIN",sql)
        self.assertNotIn("DELETE",sql)

    def test_review_must_match_current_observation(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.rowcount=0
        review={"canonical_key":"example-key","observed_at":"2026-12-14T00:00:00+00:00",
                "classification":"general"}
        with self.assertRaises(ValueError):
            apply_reviews(db,[review],source="trusted-review")
        cur.rowcount=1
        self.assertEqual(apply_reviews(db,[review],source="trusted-review"),1)

    def test_strict_lexical_uses_reviewed_view(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        search_index(db,"gameplay",0,5,safe_only=True)
        self.assertIn("FROM mobster_general_video_search_document",cur.execute.call_args.args[0])

    def test_strict_gateway_never_falls_back_to_unreviewed_rust(self):
        gateway=SearchGateway(MagicMock(),enabled=True,rust_enabled=True,safe_only=True)
        gateway.opener=MagicMock()
        start=MagicMock()
        gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=gameplay"},start)
        self.assertEqual(start.call_args.args[0],"503 Service Unavailable")
        gateway.opener.open.assert_not_called()

    def test_strict_suggestions_use_safe_index(self):
        db_factory=MagicMock()
        gateway=SearchGateway(MagicMock(),enabled=True,rust_enabled=True,safe_only=True,
                              index_connection_factory=db_factory)
        gateway.opener=MagicMock()
        with patch("backend.mobster.video_index.search_index",return_value=([],False)) as search:
            start=MagicMock()
            gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=gameplay&kind=suggest"},start)
            self.assertEqual(start.call_args.args[0],"200 OK")
            self.assertTrue(search.call_args.kwargs["safe_only"])
        gateway.opener.open.assert_not_called()
