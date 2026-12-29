-- Public key material and bounded ciphertext only. Never store a private identity or message preview.
CREATE TABLE mobster_dm_identity (
 account_id uuid PRIMARY KEY REFERENCES fluxhub_account ON DELETE CASCADE,
 revision bigint NOT NULL DEFAULT 0, signing_bundle jsonb
);
CREATE TABLE mobster_dm_device (
 device_id uuid PRIMARY KEY, account_id uuid NOT NULL REFERENCES fluxhub_account ON DELETE CASCADE,
 session_id uuid UNIQUE NOT NULL REFERENCES fluxhub_auth_session ON DELETE CASCADE,
 public_bundle jsonb NOT NULL, state text NOT NULL CHECK(state IN ('pending','verified','revoked')),
 created_at timestamptz NOT NULL DEFAULT now(), revoked_at timestamptz
);
CREATE INDEX mobster_dm_device_owner ON mobster_dm_device(account_id,state);
CREATE TABLE mobster_dm_one_time_key (
 device_id uuid REFERENCES mobster_dm_device ON DELETE CASCADE,key_id text,public_key jsonb NOT NULL,
 claimed_at timestamptz, claimed_by_device uuid REFERENCES mobster_dm_device ON DELETE SET NULL,
 PRIMARY KEY(device_id,key_id)
);
CREATE INDEX mobster_dm_key_claim_rate ON mobster_dm_one_time_key(claimed_by_device,claimed_at);
CREATE TABLE mobster_dm_conversation (
 conversation_id uuid PRIMARY KEY, low_id uuid NOT NULL REFERENCES fluxhub_account ON DELETE CASCADE,
 high_id uuid NOT NULL REFERENCES fluxhub_account ON DELETE CASCADE,
 initiator uuid NOT NULL CHECK(initiator IN(low_id,high_id)),
 state text NOT NULL CHECK(state IN ('request','accepted','declined','revoked')),
 updated_at timestamptz NOT NULL DEFAULT now(),created_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(low_id,high_id),CHECK(low_id<high_id)
);
CREATE INDEX mobster_dm_inbox_high ON mobster_dm_conversation(high_id,updated_at DESC);
CREATE INDEX mobster_dm_inbox_low ON mobster_dm_conversation(low_id,updated_at DESC);
CREATE TABLE mobster_dm_message (
 message_id uuid PRIMARY KEY, conversation_id uuid NOT NULL REFERENCES mobster_dm_conversation ON DELETE CASCADE,
 sender_device uuid NOT NULL REFERENCES mobster_dm_device ON DELETE CASCADE, fingerprint bytea NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),expires_at timestamptz NOT NULL DEFAULT now()+interval '30 days'
);
CREATE INDEX mobster_dm_messages ON mobster_dm_message(conversation_id,created_at);
CREATE INDEX mobster_dm_message_expiry ON mobster_dm_message(expires_at);
CREATE TABLE mobster_dm_envelope (
 message_id uuid REFERENCES mobster_dm_message ON DELETE CASCADE,
 device_id uuid REFERENCES mobster_dm_device ON DELETE CASCADE, seq bigint GENERATED ALWAYS AS IDENTITY,
 ciphertext bytea NOT NULL CHECK(octet_length(ciphertext) BETWEEN 1 AND 16384),
 PRIMARY KEY(message_id,device_id)
);
CREATE INDEX mobster_dm_queue ON mobster_dm_envelope(device_id,seq);
CREATE TABLE mobster_dm_transfer (
 transfer_id uuid PRIMARY KEY, source uuid NOT NULL REFERENCES mobster_dm_device ON DELETE CASCADE,
 destination uuid NOT NULL REFERENCES mobster_dm_device ON DELETE CASCADE, CHECK(source<>destination),
 expires_at timestamptz NOT NULL DEFAULT now()+interval '1 hour',
 acknowledged integer NOT NULL DEFAULT -1 CHECK(acknowledged BETWEEN -1 AND 255),
 page_count integer CHECK(page_count BETWEEN 0 AND 256)
);
CREATE TABLE mobster_dm_transfer_page (
 transfer_id uuid REFERENCES mobster_dm_transfer ON DELETE CASCADE, page integer CHECK(page BETWEEN 0 AND 255),
 ciphertext bytea NOT NULL CHECK(octet_length(ciphertext) BETWEEN 1 AND 65536),PRIMARY KEY(transfer_id,page)
);
CREATE TABLE mobster_dm_verification_event (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 source uuid NOT NULL REFERENCES mobster_dm_device ON DELETE CASCADE,
 destination uuid NOT NULL REFERENCES mobster_dm_device ON DELETE CASCADE,
 event_type text NOT NULL,content jsonb NOT NULL,
 expires_at timestamptz NOT NULL DEFAULT now()+interval '10 minutes', CHECK (source<>destination)
);
CREATE INDEX mobster_dm_sas ON mobster_dm_verification_event(destination,id);

-- A block must invalidate queued ciphertext; removing a block must not silently
-- revive the previous conversation. This applies to every block writer.
CREATE FUNCTION mobster_dm_on_block() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE conversation uuid;
BEGIN
 SELECT conversation_id INTO conversation FROM mobster_dm_conversation
 WHERE low_id=least(NEW.blocker_account_id,NEW.blocked_account_id)
   AND high_id=greatest(NEW.blocker_account_id,NEW.blocked_account_id)
 FOR UPDATE;
 IF conversation IS NOT NULL THEN
   DELETE FROM mobster_dm_message WHERE conversation_id=conversation;
   UPDATE mobster_dm_conversation SET state='revoked',updated_at=now()
     WHERE conversation_id=conversation;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER mobster_dm_block_revoke AFTER INSERT ON account_block
 FOR EACH ROW EXECUTE FUNCTION mobster_dm_on_block();
