"""Default-on coarse coverage hints. Never retain or export raw user queries."""
from .video_query_expansion import topic_concept
from .video_search import tokens
import unicodedata

TOPICS=("music","cricket","football","science","mathematics","astronomy",
        "documentary","animation","story","shayari","comedy","song",
        "recipe","tutorial","dance","history")
MIN_AGGREGATE=3


def public_topic(query):
    # Accept only an exact, single public topic alias. Names, IDs, mixed
    # queries and arbitrary input never enter the shared discovery store.
    if not isinstance(query,str) or len(query)>80:
        return None
    word=unicodedata.normalize("NFKC",query).casefold().strip()
    if tokens(word)!=[word]:
        return None
    concept=topic_concept(word)
    return concept if concept in TOPICS else None


def record_gap(connection,query,returned):
    topic=public_topic(query)
    if topic is None or type(returned) is not int or not 0<=returned<3:
        return False
    # Savepoint keeps optional aggregate telemetry from aborting retrieval.
    # Never wait on a busy row or persist any per-user identifier.
    try:
        with connection.transaction():
            with connection.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='50ms'")
                cur.execute("SET LOCAL statement_timeout='150ms'")
                cur.execute("""INSERT INTO mobster_video_discovery_topic(topic,day,gap_count)
                    VALUES (%s,(now() AT TIME ZONE 'UTC')::date,1)
                    ON CONFLICT(topic) DO UPDATE SET
                        day=excluded.day,
                        gap_count=CASE WHEN mobster_video_discovery_topic.day=excluded.day
                            THEN least(1000,mobster_video_discovery_topic.gap_count+1)
                            ELSE 1 END""",(topic,))
        return True
    except Exception:
        return False


def priority_topics(connection):
    with connection.cursor() as cur:
        cur.execute("""SELECT topic FROM mobster_video_discovery_topic
            WHERE day=(now() AT TIME ZONE 'UTC')::date AND gap_count>=%s
            ORDER BY gap_count DESC,topic""",(MIN_AGGREGATE,))
        return [topic for topic, in cur.fetchall() if topic in TOPICS]
