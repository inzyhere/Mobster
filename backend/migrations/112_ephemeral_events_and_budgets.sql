CREATE TABLE mobster_resource_budget (
 resource text NOT NULL,period date NOT NULL,used_bytes bigint NOT NULL CHECK(used_bytes>=0),PRIMARY KEY(resource,period)
);
CREATE TABLE mobster_resource_reservation (
 resource text,operation_id uuid,bytes bigint NOT NULL CHECK(bytes>0),created_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(resource,operation_id)
);
-- Reuse existing account journal topics so a version-skewed client can still resync.
CREATE FUNCTION mobster_block_ephemeral() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE a uuid:=NEW.blocker_account_id; b uuid:=NEW.blocked_account_id;
BEGIN
 DELETE FROM mobster_follow_request WHERE (requester_id,recipient_id) IN ((a,b),(b,a));
 UPDATE mobster_dm_conversation SET state='revoked',updated_at=now() WHERE low_id=least(a,b) AND high_id=greatest(a,b);
 DELETE FROM mobster_dm_message WHERE conversation_id IN (SELECT conversation_id FROM mobster_dm_conversation
   WHERE low_id=least(a,b) AND high_id=greatest(a,b));
 DELETE FROM native_live_grant g USING native_live_room r,content_item c WHERE r.room_id=g.room_id
    AND c.content_id=r.content_id AND (c.creator_account_id,g.account_id) IN ((a,b),(b,a));
 RETURN NEW;
END $$;
CREATE TRIGGER mobster_block_ephemeral AFTER INSERT ON account_block FOR EACH ROW EXECUTE FUNCTION mobster_block_ephemeral();
