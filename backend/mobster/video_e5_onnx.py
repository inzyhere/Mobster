"""Small local CPU-only E5 runtime; no torch or remote model downloads."""
import hashlib
import math
from pathlib import Path
import re
import threading

from .video_semantic_search import DIM, MAX_BATCH, literal


def sha256_file(path):
    digest=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b""):
            digest.update(chunk)
    return digest.hexdigest()


class OnnxE5:
    def __init__(self,path,revision,model_sha,tokenizer_sha,threads=1):
        self.path=Path(path).resolve()
        if not re.fullmatch(r"[0-9a-f]{40}",revision or ""):
            raise ValueError("explicit source revision required")
        if any(not re.fullmatch(r"[0-9a-f]{64}",x or "") for x in (model_sha,tokenizer_sha)):
            raise ValueError("verified artifact checksums required")
        if type(threads) is not int or not 1<=threads<=2:
            raise ValueError("CPU thread limit must be 1..2")
        self.model_sha=model_sha
        self.tokenizer_sha=tokenizer_sha
        self.threads=threads
        # Never mix quantized artifacts, tokenizer revisions or pooling policy.
        self.model_id="e5-onnx-mean128-v1:"+revision+":"+model_sha+":"+tokenizer_sha
        self._lock=threading.Lock()
        self._runtime=None

    def _load(self):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer
        model=self.path/"model.onnx"
        tokenizer=self.path/"tokenizer.json"
        if not 0<model.stat().st_size<=256*1024*1024 or not 0<tokenizer.stat().st_size<=32*1024*1024:
            raise ValueError("model artifact exceeds local budget")
        if sha256_file(model)!=self.model_sha or sha256_file(tokenizer)!=self.tokenizer_sha:
            raise ValueError("model artifact checksum mismatch")
        # Trusted standalone ONNX graph only; operator must review provenance.
        tok=Tokenizer.from_file(str(tokenizer))
        pad=tok.token_to_id("<pad>")
        if pad is None: raise ValueError("missing E5 pad token")
        tok.enable_truncation(max_length=128)
        tok.enable_padding(pad_id=pad,pad_token="<pad>")
        options=ort.SessionOptions()
        options.intra_op_num_threads=self.threads
        options.inter_op_num_threads=1
        options.add_session_config_entry("session.intra_op.allow_spinning","0")
        session=ort.InferenceSession(str(model),sess_options=options,
                                    providers=["CPUExecutionProvider"])
        names={x.name for x in session.get_inputs()}
        if not {"input_ids","attention_mask"}<=names or names-{"input_ids","attention_mask","token_type_ids"}:
            raise ValueError("unsupported E5 graph inputs")
        if "last_hidden_state" not in {x.name for x in session.get_outputs()}:
            raise ValueError("expected token embeddings")
        return np,tok,session,names

    def encode(self,texts,*,query=False):
        if not 1<=len(texts)<=MAX_BATCH or any(not isinstance(t,str) or not 1<=len(t)<=512 for t in texts):
            raise ValueError("invalid semantic inputs")
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("semantic encoder busy")
        try:
            if self._runtime is None: self._runtime=self._load()
            np,tok,session,names=self._runtime
            prefix="query: " if query else "passage: "
            output=[]
            # Limit activation memory regardless of backfill batch size.
            for start in range(0,len(texts),4):
                enc=tok.encode_batch([prefix+t for t in texts[start:start+4]])
                inputs={"input_ids":np.asarray([e.ids for e in enc],dtype=np.int64),
                        "attention_mask":np.asarray([e.attention_mask for e in enc],dtype=np.int64)}
                if "token_type_ids" in names:
                    inputs["token_type_ids"]=np.asarray([e.type_ids for e in enc],dtype=np.int64)
                hidden=session.run(["last_hidden_state"],inputs)[0]
                mask=inputs["attention_mask"]
                if hidden.shape!=(*mask.shape,DIM): raise ValueError("unexpected token embedding shape")
                pooled=(hidden*mask[:,:,None]).sum(axis=1)/np.maximum(mask.sum(axis=1)[:,None],1)
                norms=np.linalg.norm(pooled,axis=1,keepdims=True)
                if not np.all(np.isfinite(norms)) or np.any(norms<=0):
                    raise ValueError("invalid model output")
                output.extend(literal(v) for v in pooled/norms)
            return output
        finally:
            self._lock.release()
