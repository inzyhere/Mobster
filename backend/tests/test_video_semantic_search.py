import threading
import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.video_semantic_search import literal, recall
from backend.mobster.video_search import row, rank, identity

class SemanticTests(unittest.TestCase):
    def test_automatic_embedding_obeys_visibility_and_shared_reservation(self):
        from backend.mobster.video_semantic_search import refresh_public
        connect,encoder=MagicMock(),MagicMock()
        db=connect.return_value.__enter__.return_value
        reservation=db.execute.return_value.fetchone
        reservation.return_value=(False,)
        self.assertIsNone(refresh_public(connect,encoder))
        encoder.encode.assert_not_called()
        reservation.return_value=(True,)
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[('id','Glacier erosion',None)]
        cur.rowcount=1
        encoder.encode.return_value=['[1]']
        self.assertEqual(refresh_public(connect,encoder)['written'],1)
        for call in cur.execute.call_args_list:
            self.assertIn('FROM mobster_public_video_search_document',call.args[0])

    def test_worker_retries_a_busy_reservation_once_without_another_scan(self):
        from backend.mobster.video_demand import Discovery
        for still_busy in (False, True):
            with self.subTest(still_busy=still_busy):
                service=Discovery(MagicMock(),b'x'*32,[],public_index=True,semantic=(MagicMock(),0.85))
                checkpoint=service.embedding_checkpoint()
                retried=threading.Event()
                extra=threading.Event()
                def attempt(*_):
                    if retried.is_set():
                        extra.set()
                    if refresh.call_count == 1:
                        return None
                    retried.set()
                    if not still_busy:
                        return {'written':1,'next_after_key':None}
                with patch.object(service,'scan') as scan, \
                     patch('backend.mobster.video_demand._EMBEDDING_RETRY_SECONDS',0.02), \
                     patch('backend.mobster.video_demand.run_one',return_value=False), \
                     patch('backend.mobster.video_demand.validation_delay',return_value=60), \
                     patch('backend.mobster.video_semantic_search.refresh_public',side_effect=attempt) as refresh:
                    try:
                        service.start()
                        self.assertTrue(retried.wait(2))
                        self.assertFalse(extra.wait(0.15))
                        self.assertEqual(checkpoint.is_set(),not still_busy)
                        self.assertEqual(refresh.call_count,2)
                        scan.assert_called_once()
                    finally:
                        service.close()

    def test_refresh_failure_does_not_discard_next_request_or_leak_queries(self):
        from backend.mobster.video_demand import Discovery
        service=Discovery(MagicMock(),b'x'*32,[],public_index=True,semantic=(MagicMock(),0.85))
        self.addCleanup(service.close)
        with patch('backend.mobster.video_semantic_search.refresh_public',
                   side_effect=[RuntimeError('private text'),{'written':8,'next_after_key':'abc'}]):
            with self.assertLogs(level='WARNING') as logs:
                service._refresh()
            self.assertNotIn('private text',str(logs.output))
            self.assertFalse(service.refresh_needed.is_set())
            service._refresh()
            self.assertTrue(service.refresh_needed.is_set())

    def test_embedding_notification_requires_committed_writes_and_releases_on_close(self):
        from backend.mobster.video_demand import Discovery
        service=Discovery(MagicMock(),b'x'*32,[],public_index=True,semantic=(MagicMock(),0.85))
        self.addCleanup(service.close)
        before=service.embedding_checkpoint()
        with patch('backend.mobster.video_semantic_search.refresh_public',
                   side_effect=[None,{'written':0,'next_after_key':None},
                                {'written':1,'next_after_key':None}]):
            service._refresh()
            service._refresh()
            self.assertFalse(before.is_set())
            service._refresh()
            self.assertTrue(before.is_set())
            after=service.embedding_checkpoint()
            self.assertFalse(after.is_set())
        service.close()
        self.assertTrue(after.is_set())
        self.assertIsNone(service.embedding_checkpoint())

    def test_vector_validation(self):
        self.assertTrue(literal([1]+[0]*383).startswith("[1,"))
        with self.assertRaises(ValueError): literal([0]*384)
        with self.assertRaises(ValueError): literal([float("nan")]*384)

    def test_cross_language_lower_tier_and_episode_guard(self):
        en=row("Butter chicken recipe","https://example.org/watch/1",provider="Index")
        jp=row("バターチキンカレー","https://example.org/watch/2",provider="Index")
        self.assertEqual(len(rank("butter chicken",[jp])),0)
        self.assertEqual([r["url"] for r in rank("butter chicken",[jp,en],semantic_keys={identity(jp["url"])})],
                         [en["url"],jp["url"]])
        self.assertEqual(rank("Suits S01E06",[jp],semantic_keys={identity(jp["url"])}),[])

    def test_recall_threshold_and_admission(self):
        db=MagicMock(); encoder=MagicMock()
        encoder.model_id="model"; encoder.encode.return_value=["[1]"]
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[
            ("バターチキンカレー","https://example.org/watch/1","https://example.org/cover.jpg",None,None,0.91,None),
            ("Other","https://example.org/watch/2","https://example.org/cover.jpg",None,None,0.5,None)]
        results,_=recall(db,encoder,0.85,"butter chicken",0,2)
        self.assertEqual(len(results),1)
        self.assertIn("admission_kind='primary_watch'",cur.execute.call_args.args[0])
        self.assertEqual(recall(db,encoder,0.85,"Suits S01E06",0,2),([],False))

    def test_cross_script_skill_search_requires_the_subject_even_for_semantic_hits(self):
        lesson = row('Jazz Exercise No 2 - Fingerstyle Guitar Lesson',
                     'https://example.org/watch/a',provider='Index')
        wrong = [row(title, 'https://example.org/watch/'+str(i),provider='Index')
                 for i,title in enumerate(('Python Tutorial In Hindi','Piano lesson',
                                            'Jazz guitar concert','Jazz violin lesson','Guitar lesson'))]
        keys = {identity(r['url']) for r in wrong}
        for query in ('जैज़ गिटार सीखें','جاز گٹار سیکھیں','jazz गिटार lesson'):
            with self.subTest(query=query):
                self.assertEqual(rank(query,wrong,semantic_keys=keys),[])
                ranked = rank(query,[*wrong,lesson],semantic_keys=keys)
                self.assertEqual([(r['url'],r['relevance_tier']) for r in ranked],[(lesson['url'],40)])
        self.assertEqual(rank('वायलिन सीखें', [lesson],semantic_keys={identity(lesson['url'])}),[])
        self.assertEqual(rank('गिटार S01E06',[lesson],semantic_keys={identity(lesson['url'])}),[])

    def test_cross_script_concepts_beat_unrelated_model_hits(self):
        from backend.mobster.video_search import topic_query
        wrong=row('How Glaciers Move','https://example.org/watch/wrong',provider='Index')
        right=row('Ashes Cricket Highlights','https://example.org/watch/right',provider='Index')
        keys={identity(wrong['url'])}
        for query in ('کرکٹ کی جھلکیاں','क्रिकेट की हाइलाइट्स'):
            self.assertEqual([r['url'] for r in rank(query,[wrong,right],semantic_keys=keys)],[right['url']])
            self.assertEqual(rank(query,[wrong],semantic_keys=keys),[])
        for query in ('दिल की बात','गीत का नाम','کسی کی بات','cricket season 2'):
            self.assertEqual(topic_query(query),query)
        related=dict(right,title='Ashes at Lords',_publisher_description='Cricket highlights')
        result=rank('کرکٹ کی جھلکیاں',[related],semantic_keys={identity(right['url'])})
        self.assertEqual(result[0]['url'],right['url'])
        self.assertNotIn('_publisher_description',result[0])


    def test_model_cannot_replace_unrecognized_subjects_with_unrelated_latin_titles(self):
        cases = [
            ('kal ke match ka last over', 'Matiss Kivlenieks Saves vs TOL', 'Last over of the match'),
            ('camera focus ठीक करने का easy तरीका', 'How to Process Refunds on KwickPOS', 'Manual camera focus'),
            ('pyhton की list reverse कैसे करें', 'How to Process Refunds on KwickPOS', 'Python list slicing'),
            ('how do glaciers shape valleys', 'How to replace a kitchen tap', 'Glaciers carve deep valleys'),
            ('caterpillar metamorphosis process', 'Catering for weddings', 'From caterpillar to butterfly'),
        ]
        for query,wrong,right in cases:
            with self.subTest(query=query):
                rows = [row(t,'https://example.org/watch/'+str(i),provider='Index')
                        for i,t in enumerate((wrong,right))]
                result = rank(query,rows,semantic_keys={identity(r['url']) for r in rows})
                self.assertEqual([r['title'] for r in result],[right])
                # A trusted, current description can supply the missing subject.
                context = dict(rows[0],_publisher_description=right)
                accepted = rank(query,[context],semantic_keys={identity(context['url'])})
                self.assertEqual(len(accepted),1)
                self.assertNotIn('_publisher_description',accepted[0])

    def test_instructional_interviews_preserve_the_task_and_equipment_count(self):
        cases=[
            ('how to light an interview with one lamp',
             'Quick Tip - Lighting an Interview with One Light',
             ['Interview using one light', 'Lighting an interview using two lamps',
              'Recording an interview using one microphone']),
            ('how to record a podcast using two microphones',
             'Record a podcast with two wireless mics',
             ['Edit a podcast with two mics', 'Record a podcast with one mic']),
            ('how to light an interview with one lamp',
             'How to film a professional interview with only one light',
             ['How to film an interview with one camera',
              'How to light an interview with two lights',
              'Interview with one light technician']),
            ('how to record an interview with two microphones',
             'How to record an interview with two mics',
             ['How to edit an interview with two mics',
              'How to record an interview with one mic',
              'How to record an interview with two cameras and one mic',
              'How to record a concert with two mics']),
            ('how to record a concert with two microphones',
             'Record a concert with two wireless microphones',
             ['Record a concert with three mics'])]
        for query,good,bad in cases:
            with self.subTest(query=query):
                rows=[row(title,'https://example.org/watch/'+str(i),provider='Index')
                      for i,title in enumerate([good,*bad])]
                keys={identity(item['url']) for item in rows}
                self.assertEqual([item['title'] for item in rank(query,rows,semantic_keys=keys)],[good])

    def test_how_to_question_keeps_explicit_guest_name_and_episode_constraints(self):
        for query,title in [('how to get an interview with Alex James',
                             'How to get an interview with Alex Gordon'),
                            ('how to film an interview with Martin Jones',
                             'How to film an interview with Martin Scott'),
                            ('how to record an interview with two microphones S02E03',
                             'How to record an interview with two mics S02E04')]:
            item=row(title,'https://example.org/watch/1',provider='Index')
            self.assertEqual(rank(query,[item],semantic_keys={identity(item['url'])}),[])

    def test_named_interview_needs_the_requested_person_across_scripts(self):
        titles = ['Interview with Kim Cameron', 'Salman Khan Interview',
                  'Interview with Shah Rukh Kapoor', 'The 2 AM Interview With Shah Rukh Khan',
                  "Shahrukh Khan's Exclusive Interview", 'शाहरुख खान इंटरव्यू',
                  'شاہ رخ خان انٹرویو']
        rows = [row(t,'https://example.org/watch/'+str(i),provider='Index')
                for i,t in enumerate(titles)]
        keys = {identity(r['url']) for r in rows}
        for query in ('शाहरुख खान इंटरव्यू','شاہ رخ خان انٹرویو','Shah Rukh Khan interview',
                      'interview with Shahrukh Khan','शाहरुख Khan interview'):
            with self.subTest(query=query):
                self.assertCountEqual([r['title'] for r in rank(query,rows,semantic_keys=keys)],titles[3:])
        self.assertEqual(len(rank('interview',rows,semantic_keys=keys)),len(rows))
        self.assertEqual(rank('शाहरुख खान इंटरव्यू',rows[3:5]),[])

    def test_interview_comparison_is_bounded_and_not_specific_to_one_name(self):
        rows = [row(t,'https://example.org/watch/'+str(i),provider='Index')
                for i,t in enumerate(('Interview with Kareena Kapoor','Ranbir Kapoor interview','रणबीर कुपुर इंटरव्यू',
                                     'Interview with Ranbir Kapoorwala','Interview with Ranbir Kumar'))]
        result = rank('रणबीर कपूर इंटरव्यू',rows,semantic_keys={identity(r['url']) for r in rows})
        self.assertEqual([r['title'] for r in result],['Ranbir Kapoor interview'])

    def test_passage_preserves_title_and_bounds_multilingual_description(self):
        from backend.mobster.video_semantic_search import passage
        self.assertEqual(passage("Ocean currents",None),"Ocean currents")
        self.assertEqual(passage("Ocean currents",""),"Ocean currents")
        self.assertEqual(passage("Ocean currents","समुद्र की धाराएँ"),"Ocean currents\nसमुद्र की धाराएँ")
        self.assertEqual(passage("Ocean currents","海"*300+"x"*100),"Ocean currents\n"+"海"*300+"x"*100)
        self.assertEqual(len(passage("x"*300,"y"*1024)),512)
        with self.assertRaises(ValueError):
            passage("Ocean currents","海"*400)

    def test_backfill_binds_description_provenance_and_current_observation(self):
        from backend.mobster.video_semantic_search import refresh_batch
        db=MagicMock(); encoder=MagicMock()
        encoder.model_id="model"
        encoder.encode.return_value=["[1]","[2]"]
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[("a","Ocean currents","समुद्र की धाराएँ"),("b","Moon",None)]
        cur.rowcount=1
        result=refresh_batch(db,encoder,limit=2,after_key="0")
        encoder.encode.assert_called_once_with(["Ocean currents\nसमुद्र की धाराएँ","Moon"])
        self.assertEqual(result,{"scanned":2,"written":2,"next_after_key":"b"})
        select,first,second=cur.execute.call_args_list
        self.assertIn("v.source_description IS DISTINCT FROM d.video_description",select.args[0])
        self.assertIn("video_description IS NOT DISTINCT FROM %s",first.args[0])
        self.assertIn("source_description=excluded.source_description",first.args[0])
        self.assertEqual(first.args[1],("model","[1]","a","Ocean currents","समुद्र की धाराएँ"))
        self.assertEqual(second.args[1],("model","[2]","b","Moon",None))
        self.assertTrue(all(sql.count("%s")==len(params) for sql,params in (call.args for call in cur.execute.call_args_list)))

    def test_semantic_recall_joins_current_description_and_public_visibility(self):
        db=MagicMock(); encoder=MagicMock()
        encoder.model_id="model"; encoder.encode.return_value=["[1]"]
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        self.assertEqual(recall(db,encoder,0.85,"समुद्र की धाराएँ",0,10,public_index=True),([],False))
        sql,params=cur.execute.call_args.args
        self.assertIn("JOIN mobster_public_video_search_document d",sql)
        self.assertIn("v.source_description IS NOT DISTINCT FROM d.video_description",sql)
        self.assertIn("v.source_title=d.title",sql)
        self.assertEqual(sql.count("%s"),len(params))
        encoder.encode.assert_called_once_with(["समुद्र की धाराएँ"],query=True)
