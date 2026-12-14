"""Optional local pretrained multilingual E5 recall. Disabled by default.

Model files and inference runtime must be provisioned explicitly. No remote
inference, automatic downloads, query logging or persistent query embeddings.
"""
import argparse
import math
import os
from pathlib import Path
import re
import threading
from .video_search import episode, row, specific_video_metadata

DIM=384
MAX_BATCH=32


def literal(values):
    vector=[float(v) for v in values]
    if len(vector)!=DIM or not all(math.isfinite(v) for v in vector):
        raise ValueError("invalid semantic vector")
    norm=math.sqrt(sum(v*v for v in vector))
    if not 0.99<=norm<=1.01:
        raise ValueError("semantic vector must be normalized")
    return "["+",".join(format(v,".8g") for v in vector)+"]"


class LocalE5:
    def __init__(self,path,revision):
        self.path=Path(path).resolve()
        if not re.fullmatch(r"[0-9a-f]{40}",revision or ""):
            raise ValueError("explicit model revision required")
        self.model_id="multilingual-e5-small:"+revision
        self._model=None
        self._lock=threading.Lock()

    def encode(self,texts,*,query=False):
        if not 1<=len(texts)<=MAX_BATCH or any(not isinstance(t,str) or not 1<=len(t)<=512 for t in texts):
            raise ValueError("invalid semantic inputs")
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("semantic encoder busy")
        try:
            if self._model is None:
                if not self.path.is_dir():
                    raise RuntimeError("local model unavailable")
                from sentence_transformers import SentenceTransformer
                self._model=SentenceTransformer(str(self.path),device="cpu",
                      local_files_only=True,trust_remote_code=False)
                if self._model.get_sentence_embedding_dimension()!=DIM:
                    self._model=None
                    raise ValueError("unexpected model dimension")
                self._model.max_seq_length=128
            prefix="query: " if query else "passage: "
            vectors=self._model.encode([prefix+t for t in texts],
                batch_size=min(len(texts),8),normalize_embeddings=True,
                show_progress_bar=False)
            return [literal(v) for v in vectors]
        finally:
            self._lock.release()


def configured():
    # No implicit model loading during application startup.
    if os.environ.get("MOBSTER_SEMANTIC_SEARCH_ENABLED","false").lower()!="true":
        return None
    encoder=LocalE5(os.environ["MOBSTER_E5_LOCAL_PATH"],os.environ["MOBSTER_E5_REVISION"])
    threshold=float(os.environ["MOBSTER_E5_MIN_SIMILARITY"])
    if not 0.0<threshold<1.0:
        raise ValueError("explicit calibrated similarity threshold required")
    return encoder,threshold


def refresh_batch(connection,encoder,*,limit=16,after_key=None):
    if type(limit) is not int or not 1<=limit<=MAX_BATCH:
        raise ValueError("invalid batch size")
    with connection.cursor() as cur:
        cur.execute("""SELECT d.canonical_key,d.title FROM mobster_video_search_document d
            LEFT JOIN mobster_video_semantic_v1 v ON v.canonical_key=d.canonical_key
            WHERE d.admission_kind='primary_watch' AND d.observed_at>=now()-interval '30 days'
              AND (%s::text IS NULL OR d.canonical_key>%s)
              AND (v.canonical_key IS NULL OR v.source_title<>d.title OR v.model_id<>%s)
            ORDER BY d.canonical_key LIMIT %s""",(after_key,after_key,encoder.model_id,limit))
        records=cur.fetchall()
        vectors=encoder.encode([title for _,title in records]) if records else []
        if len(vectors)!=len(records): raise ValueError("embedding batch mismatch")
        written=0
        for (key,title),vector in zip(records,vectors):
            cur.execute("""INSERT INTO mobster_video_semantic_v1(canonical_key,source_title,model_id,embedding)
                SELECT canonical_key,title,%s,%s::vector FROM mobster_video_search_document
                WHERE canonical_key=%s AND title=%s AND admission_kind='primary_watch'
                  AND observed_at>=now()-interval '30 days'
                ON CONFLICT(canonical_key) DO UPDATE SET source_title=excluded.source_title,
                model_id=excluded.model_id,embedding=excluded.embedding,indexed_at=now()""",
                (encoder.model_id,vector,key,title))
            written+=max(0,cur.rowcount)
    return {"scanned":len(records),"written":written,
            "next_after_key":records[-1][0] if len(records)==limit else None}


def recall(connection,encoder,threshold,query,page,count):
    if not 0.0<threshold<1.0 or not 0<=page<=100 or not 1<=count<=20:
        raise ValueError("invalid semantic bounds")
    # Exact episodes, identifiers/numbers and very short queries stay lexical.
    if episode(query) or any(ch.isdigit() for ch in query) or len(query.strip())<3:
        return [],False
    vector=encoder.encode([query],query=True)[0]
    with connection.cursor() as cur:
        cur.execute("""SELECT d.title,d.watch_url,d.thumbnail_url,d.duration_seconds,d.published_at,
                1-(v.embedding <=> %s::vector) AS similarity
            FROM mobster_video_semantic_v1 v JOIN mobster_video_search_document d
              ON d.canonical_key=v.canonical_key
            WHERE v.model_id=%s AND v.source_title=d.title AND d.admission_kind='primary_watch'
              AND d.observed_at>=now()-interval '30 days'
              AND (v.embedding <=> %s::vector)<=%s
            ORDER BY v.embedding <=> %s::vector,d.canonical_key
            LIMIT %s OFFSET %s""",(vector,encoder.model_id,vector,1-threshold,vector,count+1,page*count))
        records=cur.fetchall()
    output=[]
    for title,url,thumb,duration,date,score in records[:count]:
        if not math.isfinite(float(score)) or float(score)<threshold: continue
        candidate=row(title,url,thumbnail=thumb,duration=duration,
                      published=date.isoformat() if date else None,provider="Mobster Index")
        if candidate and candidate["thumbnail_url"] and specific_video_metadata(title,url,thumb):
            output.append(candidate)
    return output,len(records)>count


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True)
    p.add_argument("--revision",required=True)
    p.add_argument("--batches",type=int,default=1)
    p.add_argument("--apply",action="store_true")
    args=p.parse_args()
    if not args.apply or not 1<=args.batches<=100:
        p.error("explicit --apply and 1..100 batches required; use rehearsal database only")
    encoder=LocalE5(args.model,args.revision)
    import psycopg
    import json
    after=None
    for _ in range(args.batches):
        with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=5) as db:
            result=refresh_batch(db,encoder,after_key=after)
        print(json.dumps(result),flush=True)
        after=result["next_after_key"]
        if after is None: break


if __name__=="__main__":
    main()
