-- Disposable DB only; transaction rolled back after the assertions.
BEGIN;
DO $$
DECLARE creator uuid:=gen_random_uuid(); actor uuid:=gen_random_uuid();
 mentioned uuid:=gen_random_uuid(); outsider uuid:=gen_random_uuid();
 media uuid:=gen_random_uuid(); root uuid:=gen_random_uuid(); child uuid:=gen_random_uuid();
 addressed uuid:=gen_random_uuid(); post uuid:=gen_random_uuid(); root2 uuid:=gen_random_uuid();
BEGIN
 INSERT INTO fluxhub_account(account_id,username) VALUES
 (creator,'notice_creator'),(actor,'notice_actor'),(mentioned,'notice_mentioned'),(outsider,'notice_outsider');
 INSERT INTO content_item(content_id,creator_account_id,media_type,mime_type,title,visibility,publication_state,
 rights_state,moderation_state,safety_state,availability_state,published_at)
 VALUES(media,creator,'video','video/mp4','video','public','published','cleared','approved','unscanned','available',now());
 INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body)
 VALUES(root,media,actor,'hello @notice_mentioned email x@notice_outsider');
 IF EXISTS(SELECT 1 FROM mobster_notification WHERE comment_id=root) THEN RAISE EXCEPTION 'Pending notification'; END IF;
 UPDATE mobster_post_comment SET state='approved' WHERE comment_id=root;
 IF (SELECT count(*) FROM mobster_notification WHERE comment_id=root)<>2
 OR NOT EXISTS(SELECT 1 FROM mobster_notification WHERE comment_id=root AND recipient_id=creator AND kind='post_comment')
 OR NOT EXISTS(SELECT 1 FROM mobster_notification WHERE comment_id=root AND recipient_id=mentioned AND kind='comment_mention')
 THEN RAISE EXCEPTION 'Expected comment plus mention, no email'; END IF;
 UPDATE mobster_post_comment SET state='approved' WHERE comment_id=root;
 IF (SELECT count(*) FROM mobster_notification WHERE comment_id=root)<>2 THEN RAISE EXCEPTION 'Duplicate approval'; END IF;
 INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,parent_id,state)
 VALUES(child,media,mentioned,'reply',root,'approved');
 IF NOT EXISTS(SELECT 1 FROM mobster_notification WHERE comment_id=child AND recipient_id=actor AND kind='comment_reply')
 THEN RAISE EXCEPTION 'Root reply missing'; END IF;
 INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,parent_id,reply_to_id,state)
 VALUES(addressed,media,outsider,'reply @notice_mentioned',root,child,'approved');
 IF (SELECT count(*) FROM mobster_notification WHERE comment_id=addressed AND recipient_id=mentioned)<>1
 OR NOT EXISTS(SELECT 1 FROM mobster_notification WHERE comment_id=addressed AND recipient_id=mentioned AND kind='comment_reply')
 OR EXISTS(SELECT 1 FROM mobster_notification WHERE comment_id=addressed AND recipient_id=actor)
 THEN RAISE EXCEPTION 'Addressed reply misrouted'; END IF;
 IF NOT mobster_activity_comment_visible(addressed,mentioned,outsider,'comment_reply')
 THEN RAISE EXCEPTION 'Visible reply denied'; END IF;
 INSERT INTO account_block(blocker_account_id,blocked_account_id) VALUES(mentioned,outsider);
 IF mobster_activity_comment_visible(addressed,mentioned,outsider,'comment_reply')
 THEN RAISE EXCEPTION 'Blocked reply visible'; END IF;
 DELETE FROM account_block WHERE blocker_account_id=mentioned AND blocked_account_id=outsider;
 UPDATE mobster_post_comment SET state='removed',body='' WHERE comment_id=child;
 IF mobster_activity_comment_visible(addressed,mentioned,outsider,'comment_reply')
 THEN RAISE EXCEPTION 'Removed target visible'; END IF;
 INSERT INTO content_item(content_id,creator_account_id,source_type,media_type,title,body_text,visibility,
 publication_state,rights_state,moderation_state,safety_state,availability_state,published_at)
 VALUES(post,creator,'social_post','text','text','Hi @notice_actor','public','published','cleared','approved','clean','available',now());
 INSERT INTO social_post(post_id,creator_account_id,post_type,body_text,visibility)
 VALUES(post,creator,'text','Hi @notice_actor','public');
 IF NOT EXISTS(SELECT 1 FROM mobster_notification WHERE post_id=post AND recipient_id=actor AND kind='post_mention')
 THEN RAISE EXCEPTION 'Post mention missing'; END IF;
 IF mobster_share_public_post(actor,post,'notice_mentioned') THEN RAISE EXCEPTION 'Unsolicited share allowed'; END IF;
 INSERT INTO account_follow(follower_account_id,followed_account_id) VALUES(mentioned,actor);
 IF NOT mobster_share_public_post(actor,post,'notice_mentioned') THEN RAISE EXCEPTION 'Confirmed share rejected'; END IF;
 IF NOT mobster_share_public_post(actor,post,'notice_mentioned') THEN RAISE EXCEPTION 'Share retry failed'; END IF;
 IF (SELECT count(*) FROM mobster_notification WHERE post_id=post AND actor_id=actor AND kind IN ('post_share','shared_with_you'))<>2
 THEN RAISE EXCEPTION 'Share receipt or creator event missing, or duplicated'; END IF;
 UPDATE content_item SET visibility='private' WHERE content_id=post;
 IF mobster_activity_content_visible(post,actor,creator) THEN RAISE EXCEPTION 'Private post visible'; END IF;
 INSERT INTO mobster_post_comment(comment_id,post_id,author_id,body,state)
 VALUES(root2,media,creator,'self @notice_creator','approved');
 IF EXISTS(SELECT 1 FROM mobster_notification WHERE comment_id=root2) THEN RAISE EXCEPTION 'Self notification'; END IF;
END $$;
ROLLBACK;
