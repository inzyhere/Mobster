import unittest
from unittest.mock import patch
from backend.mobster.video_e5_onnx import OnnxE5
from backend.mobster.video_semantic_search import make_encoder

class OnnxTests(unittest.TestCase):
    def test_artifact_identity_separates_quantization(self):
        a=OnnxE5("/missing","a"*40,"b"*64,"c"*64)
        b=OnnxE5("/missing","a"*40,"d"*64,"c"*64)
        self.assertNotEqual(a.model_id,b.model_id)
        self.assertIsNone(a._runtime)
        with self.assertRaises(ValueError): OnnxE5("/missing","a"*40,"b"*64,"c"*64,threads=3)
        with self.assertRaises(ValueError): OnnxE5("/missing","a"*40,"bad","c"*64)

    def test_backend_selection_lazy_and_bounded(self):
        env={"MOBSTER_E5_BACKEND":"onnx","MOBSTER_E5_MODEL_SHA256":"b"*64,
             "MOBSTER_E5_TOKENIZER_SHA256":"c"*64"}
        with patch.dict("os.environ",env,clear=True):
            encoder=make_encoder("/missing","a"*40)
            self.assertIsInstance(encoder,OnnxE5)
            self.assertIsNone(encoder._runtime)
            with self.assertRaises(ValueError): encoder.encode([])
