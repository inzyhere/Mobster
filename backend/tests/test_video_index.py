import json
import unittest
from unittest.mock import MagicMock
from backend.mobster.video_index import parse_sitemap,search_index,parse_publisher_catalogue

SITEMAP=b'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:video="http://www.google.com/schemas/sitemap-video/1.1">
<url><loc>https://example.org/watch/1</loc><video:video><video:title>Suits S01E06</video:title><video:thumbnail_loc>https://example.org/img.jpg</video:thumbnail_loc><video:player_loc>https://example.org/player/1</video:player_loc><video:duration>2418</video:duration></video:video></url>
<url><loc>https://elsewhere.org/watch/2</loc><video:video><video:title>Different owner</video:title><video:thumbnail_loc>https://example.org/img.jpg</video:thumbnail_loc><video:player_loc>https://example.org/player/2</video:player_loc></video:video></url>
<url><loc>https://example.org/blog/3</loc><video:video><video:title>Blog</video:title><video:thumbnail_loc>https://example.org/img.jpg</video:thumbnail_loc><video:player_loc>https://example.org/player/3</video:player_loc></video:video></url>
</urlset>'''

class VideoIndexTests(unittest.TestCase):
    def test_sitemap_only_same_publisher_video_metadata(self):
        docs=parse_sitemap(SITEMAP,"https://example.org/video-sitemap.xml")
        self.assertEqual(len(docs),1)
        self.assertEqual(docs[0][4],"Suits S01E06")
        self.assertEqual(docs[0][6],2418)
        self.assertEqual(docs[0][-2:],(1,6))
        self.assertNotIn("player/1",str(docs))

    def test_reject_dtd(self):
        with self.assertRaises(ValueError):
            parse_sitemap(b"<!DOCTYPE urlset>"+SITEMAP,"https://example.org/video-sitemap.xml")

    def test_query_filters_episode_before_pagination(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[("Suits S01E06","https://example.org/watch/1","https://example.org/img.jpg",2418,None)]
        result,more=search_index(db,"Suits season 1 episode 6",0,10)
        self.assertEqual(len(result),1)
        self.assertIn("admission_kind='primary_watch'",cur.execute.call_args.args[0])
        self.assertFalse(more)
        self.assertEqual(cur.execute.call_args.args[1],("suits",1,1,6,1,6,"suits",11,0))

    def test_cjk_query_retrieves_inner_title_words(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[("絶対！バターチキンカレー","https://example.org/watch/1",
                                    "https://example.org/img.jpg",30,None)]
        results,more=search_index(db,"カレー",0,10)
        sql,args=cur.execute.call_args.args
        self.assertIn("regexp_split_to_array",sql)
        self.assertIn("strpos(normalize(title,NFKC),%s)>0",sql)
        self.assertEqual(args[0],sorted(set("カレー")))
        self.assertEqual(args[1:3],("カレー","カレー"))
        self.assertEqual(len(results),1)
        self.assertFalse(more)

    def test_durable_lane_rejects_old_navigation_metadata(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[
            ("Football","https://example.org/search/videos/football","https://example.org/img.jpg",60,None),
            ("Football highlights","https://example.org/watch/one","https://example.org/img.jpg",60,None)]
        results,_=search_index(db,"football",0,10)
        self.assertEqual([r["url"] for r in results],["https://example.org/watch/one"])

    def test_reviewed_catalogue_deduplicates_and_preserves_provenance(self):
        record={"url":"https://example.org/video/one","title":"Moon video",
            "thumbnail":"https://example.org/img.jpg","duration":620,"publishedAt":"2026-08-04"}
        payload={"publisherSource":"https://example.org/videos","records":[record,record]}
        docs=parse_publisher_catalogue(json.dumps(payload).encode())
        self.assertEqual(len(docs),1)
        self.assertEqual(docs[0][2],"https://example.org/videos")
        self.assertEqual(docs[0][6],620)

    def test_catalogue_item_metadata_does_not_relax_web_page_admission(self):
        from backend.mobster.video_search import watch_page
        source="https://example.org"
        item=source+"/details/abc_1"
        self.assertFalse(watch_page(item))
        def read(url,thumb):
            return parse_publisher_catalogue(json.dumps({"publisherSource":source,"records":[
                {"url":url,"title":"Wind turbines","thumbnail":thumb,
                 "duration":72,"publishedAt":None}]}).encode())
        image=source+"/video/abc_1/preview.jpg"
        self.assertEqual(read(item,image)[0][1],item)
        for url,thumb in [(item,source+"/page.jpg"),(item+"?session=x",image),
                          (item+"#fragment",image),(source+"/details/",image),
                          ("https://other.org/details/abc_1",image)]:
            with self.subTest(url=url),self.assertRaises(ValueError):
                read(url,thumb)

    def test_catalogue_rejects_cross_host_and_encoded_article(self):
        for url in ("https://other.org/video/one","https://example.org/%62log/video/one",
                    "https://example.org/articles/video/one"):
            payload={"publisherSource":"https://example.org/videos","records":[
                {"url":url,"title":"Article","thumbnail":"https://example.org/img.jpg",
                 "duration":620,"publishedAt":"2026-08-04"}]}
            with self.assertRaises(ValueError):
                parse_publisher_catalogue(json.dumps(payload).encode())

    def test_sitemap_rejects_unenforceable_restrictions(self):
        for tag in (b'<video:restriction relationship="allow">US</video:restriction>',
                    b'<video:expiration_date>2027-01-01</video:expiration_date>',
                    b'<video:requires_subscription>yes</video:requires_subscription>',
                    b'<video:platform relationship="deny">mobile</video:platform>'):
            xml=SITEMAP.replace(b'<video:duration>2418</video:duration>',tag)
            self.assertEqual(parse_sitemap(xml,"https://example.org/video-sitemap.xml"),[])


    def test_mixed_cjk_retrieval_preserves_non_cjk_terms_before_pagination(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        search_index(db,"カレー recipe 2026",2,10)
        sql,args=cur.execute.call_args.args
        self.assertIn("regexp_split_to_array",sql)
        self.assertIn("title_tokens @@ plainto_tsquery('simple',%s)",sql)
        self.assertEqual(args,(sorted(set("カレー")),"カレー","recipe 2026","カレー recipe 2026",11,20))


    def test_exact_title_and_phrase_priority_apply_before_pagination(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        search_index(db,"Camera lenses",2,10,safe_only=True)
        sql,args=cur.execute.call_args.args
        self.assertIn("FROM mobster_general_video_search_document",sql)
        self.assertLess(sql.index("lower(normalize(title,NFKC))"),
                        sql.index("phraseto_tsquery"))
        self.assertLess(sql.index("phraseto_tsquery"),sql.index("LIMIT"))
        # Both words qualify for bounded spelling expansion. Assert the
        # actual concept groups, original-query predicate and ordering.
        self.assertEqual(args[:2],("camera","lenses"))
        self.assertIn("to_tsquery('simple',%s)",sql)
        self.assertEqual(args[3:],
                         ("Camera lenses","camera lenses","camera","lenses",
                          "camera lenses","camera lenses","camera lenses",11,20))
        self.assertEqual(sql.count("%s"),len(args))
        self.assertIn(" & lenses",args[2])

    def test_expanded_search_prioritizes_original_query_before_phrase_and_limit(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        search_index(db,"kahani india",1,10)
        sql,args=cur.execute.call_args.args
        order=sql.split("ORDER BY",1)[1]
        self.assertLess(order.index("plainto_tsquery"),order.index("phraseto_tsquery"))
        self.assertLess(order.index("phraseto_tsquery"),order.index("LIMIT"))
        # Alternatives bind each concept independently: (story OR its
        # aliases) AND india, rather than a list of whole-query variants.
        self.assertEqual(args[:6],("kahani","story","कहानी","کہانی","kahaani","india"))
        self.assertIn(") && (",sql)
        self.assertIn(" | ",args[6])
        self.assertEqual(args[7:],
                         ("kahani india","kahani india","kahani","story",
                          "कहानी","کہانی","kahaani","india",
                          "kahani india","kahani india","kahani india",11,10))
        self.assertEqual(sql.count("%s"),len(args))

    def test_native_parser_recall_preserves_punctuation_and_entities(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        for query in ("Climate conference 21/05/26",
                      "Protecting Creative Momentum: When the &#39;Wrong&#39; Way Is the Right Way",
                      "Music conference 21/05/26"):
            with self.subTest(query=query):
                search_index(db,query,0,10,public_index=True)
                sql,args=cur.execute.call_args.args
                self.assertIn("OR title_tokens @@ plainto_tsquery('simple',%s)",sql)
                self.assertIn(query,args)
                self.assertEqual(sql.count("%s"),len(args))
                self.assertIn("admission_kind='primary_watch'",sql)
                self.assertIn("observed_at >= now()-interval '30 days'",sql)


    def test_public_contextual_search_reuses_title_order_and_bound_parameters(self):
        from backend.mobster.video_search import rank
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[
            ("Ocean currents","https://example.org/watch/one","https://example.org/cover.jpg",60,None,None),
            ("Marine documentary","https://other.org/watch/two","https://other.org/cover.jpg",60,None,"Ocean currents explained")]
        items,more=search_index(db,"ocean currents",0,10,public_index=True)
        sql,args=cur.execute.call_args.args
        self.assertIn("FROM mobster_public_video_search_document",sql)
        self.assertIn("title_tokens || to_tsvector",sql)
        self.assertEqual(sql.count("%s"),len(args))
        self.assertEqual(args[-2:],(11,0))
        self.assertFalse(more)
        ranked=rank("ocean currents",items)
        self.assertEqual([r["title"] for r in ranked],["Ocean currents","Marine documentary"])
        self.assertNotIn("_publisher_description",ranked[1])

    def test_compact_recall_uses_existing_partial_index_predicates(self):
        from backend.mobster.video_index import concept_predicate
        from backend.mobster.video_search import compact_intent_groups
        query="why indian diesel locomotive wheels slip on wet monsoon rails"
        compact_sql,compact_params=concept_predicate(compact_intent_groups(query))
        self.assertTrue(compact_params)
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        search_index(db,query,2,5,public_index=True)
        sql,args=cur.execute.call_args.args
        title=f"(video_description IS NULL AND title_tokens @@ ({compact_sql}))"
        combined="(title_tokens || to_tsvector('simple'::regconfig,coalesce(video_description,'')))"
        context=f"(video_description IS NOT NULL AND {combined} @@ ({compact_sql}))"
        where=sql.split("ORDER BY",1)[0]
        self.assertIn(title,where)
        self.assertIn(context,where)
        # Both indexable disjoint branches bind the same compact concepts;
        # the existing combined-vector order remains untouched.
        index=where[:where.index(title)].count("%s")
        self.assertEqual(args[index:index+len(compact_params)*2],compact_params*2)
        self.assertIn(f"({combined} @@ ({compact_sql})) DESC",sql.split("ORDER BY",1)[1])
        self.assertEqual(sql.count("%s"),len(args))
        self.assertEqual(args[-2:],(6,10))
        self.assertIn("FROM mobster_public_video_search_document",where)
        self.assertIn("admission_kind='primary_watch'",where)
        self.assertIn("observed_at >= now()-interval '30 days'",where)

    def test_context_recall_keeps_structured_and_suggestion_routes_title_only(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        for query in ("Suits season 1 episode 6","camera 2026","full movie","カレー"):
            search_index(db,query,0,10,public_index=True)
            self.assertNotIn("video_description",cur.execute.call_args.args[0])
        search_index(db,"camera",0,10,public_index=True,suggestions=True)
        self.assertNotIn("video_description",cur.execute.call_args.args[0])


    def test_native_context_retrieval_uses_public_projection_and_complete_terms(self):
        from datetime import datetime,timezone,timedelta
        from tempfile import TemporaryDirectory
        from backend.tests.native_postgres import NativePostgres,native_available
        from backend.mobster.migrations import apply_migrations
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from backend.mobster.video_search import rank
        if not native_available():
            self.skipTest("native PostgreSQL unavailable")
        try:
            import psycopg
        except ImportError:
            self.skipTest("psycopg unavailable")
        with TemporaryDirectory() as tmp:
            pg=NativePostgres(tmp,locale_name="C.UTF-8")
            try:
                with psycopg.connect(pg.get_uri()) as db:
                    apply_migrations(db)
                    stamp=datetime.now(timezone.utc)-timedelta(minutes=1)
                    def record(key,title,description,observed=stamp):
                        url="https://example.org/watch/"+key
                        return (key,url,url,"example.org",title,"https://example.org/cover.jpg",
                                60,None,None,None,description,observed)
                    import_snapshot(db,[
                        record("lesson","Kotlin tutorial in Hindi",None),
                        record("course","Kotlin Full Course in Hindi",None),
                        record("language","Kotlin Full Course in Urdu",None),
                        record("different","Java Full Course in Hindi",None),
                        record("partial","Kotlin course in Hindi","Full course in Hindi"),
                        record("split","Kotlin full semester course in Hindi",None),
                        record("description","Kotlin Full Course","In Hindi"),
                        record("tagged","Rust for beginners #RustTutorial #RustinHindi",None),
                        record("other","PHP Tutorial in Hindi",None),
                        record("chapter","Multipart jazz piano course - Part 1",None),
                        record("direct","Jazz piano tutorial",None),
                        record("instruction","Jazz piano lessons",None),
                        record("instrument","Multipart jazz guitar course",None),
                        record("differenttopic","Classical piano tutorial",None),
                        record("topic","Jazz piano discussion",None),
                        record("exact","Ocean currents",None),
                        record("context","Ocean documentary","Explains currents and marine ecosystems"),
                        record("unrelated","Forest documentary","Ocean life"),
                        record("stale","Marine documentary","Ocean currents",stamp-timedelta(days=31)),
                        record("withdrawn","Water documentary","Ocean currents"),
                        record("compact-title","Indian diesel locomotive wheels slip wet monsoon rails",None),
                        record("compact-context","Indian diesel locomotive wheels slip","wet monsoon rails"),
                        record("compact-missing","Indian diesel locomotive wheels slip","wet rails"),
                        record("compact-stale","Indian diesel locomotive wheels slip wet monsoon rails",None,stamp-timedelta(days=31))])
                    db.execute("UPDATE mobster_video_search_document SET admission_kind='legacy' WHERE canonical_key='withdrawn'")
                    for query in ("jazz piano tutorial","जैज़ पियानो ट्यूटोरियल"):
                        first,more=search_index(db,query,0,1,public_index=True)
                        self.assertTrue(more)
                        self.assertEqual([r["title"] for r in first],["Jazz piano tutorial"])
                        found,more=search_index(db,query,0,10,public_index=True)
                        self.assertFalse(more)
                        self.assertEqual({r["title"] for r in rank(query,found)},{
                            "Jazz piano tutorial","Multipart jazz piano course - Part 1","Jazz piano lessons"})
                    for query in ("kotlin tutorial in hindi","kotlin ट्यूटोरियल हिंदी"):
                        first,more=search_index(db,query,0,1,public_index=True)
                        self.assertTrue(more)
                        second,more=search_index(db,query,1,1,public_index=True)
                        self.assertFalse(more)
                        expected=["Kotlin tutorial in Hindi","Kotlin Full Course in Hindi"]
                        self.assertEqual([r["title"] for r in first+second],expected)
                        self.assertEqual([r["title"] for r in rank(query,second+first)],expected)
                    for query in ("rust tutorial in hindi","rust ट्यूटोरियल हिंदी"):
                        tagged,more=search_index(db,query,0,10,public_index=True)
                        self.assertFalse(more)
                        self.assertEqual([r["title"] for r in rank(query,tagged)],
                                         ["Rust for beginners #RustTutorial #RustinHindi"])
                    items,more=search_index(db,"ocean currents",0,10,public_index=True)
                    self.assertFalse(more)
                    self.assertEqual([r["title"] for r in rank("ocean currents",items)],
                                     ["Ocean currents","Ocean documentary"])
                    first,more=search_index(db,"ocean currents",0,1,public_index=True)
                    self.assertTrue(more)
                    second,more=search_index(db,"ocean currents",1,1,public_index=True)
                    self.assertFalse(more)
                    self.assertEqual([r["title"] for r in first+second],
                                     ["Ocean currents","Ocean documentary"])
                    query="why indian diesel locomotive wheels slip on wet monsoon rails"
                    candidates,more=search_index(db,query,0,10,public_index=True)
                    self.assertFalse(more)
                    urls={r["url"] for r in candidates}
                    self.assertIn("https://example.org/watch/compact-title",urls)
                    self.assertIn("https://example.org/watch/compact-context",urls)
                    self.assertNotIn("https://example.org/watch/compact-stale",urls)
                    # Related-anchor fallback may admit other raw candidates;
                    # verify the entire unchanged SQL order across pages.
                    pages=[]
                    for i in range(len(candidates)):
                        found,more=search_index(db,query,i,1,public_index=True)
                        self.assertEqual(more,i+1<len(candidates))
                        pages.extend(found)
                    self.assertEqual(pages,candidates)
            finally:
                pg.cleanup()


    def test_mixed_language_context_aliases_preserve_all_concepts(self):
        from backend.mobster.video_search import rank
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[
            ("क्रिकेट India","https://example.org/watch/one","https://example.org/cover.jpg",60,None,"खेल की جھلکیاں"),
            ("क्रिकेट Pakistan","https://other.org/watch/two","https://other.org/cover.jpg",60,None,"جھلکیاں")]
        rows,_=search_index(db,"cricket india highlights",0,10,public_index=True)
        sql,args=cur.execute.call_args.args
        self.assertIn("OR (title_tokens || to_tsvector",sql)
        self.assertEqual(sql.count("%s"),len(args))
        result=rank("cricket india highlights",rows)
        self.assertEqual([x["title"] for x in result],["क्रिकेट India"])
        self.assertEqual(result[0]["relevance_tier"],27)
        self.assertNotIn("_publisher_description",result[0])
