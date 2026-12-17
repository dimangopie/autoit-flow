"""YOLO detection helpers and optional local-model integration."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image

from autoit_flow import detect as detect_module
from autoit_flow.detect import (
    COCO_CLASSES,
    decode_outputs,
    download_model,
    normalize_classes,
    preprocess_image,
)
from autoit_flow.errors import AfError
from autoit_flow.runtime import Runtime


ROOT = Path(__file__).resolve().parents[2]
MODEL_SOURCE = Path(os.environ.get("AF_TEST_YOLO11N_MODEL", ROOT / "artifacts" / "tmp" / "yolo11n.onnx"))
SAMPLE_IMAGE = Path(os.environ.get("AF_TEST_DETECT_IMAGE", ROOT / "artifacts" / "tmp" / "bus.jpg"))


class _FileHandler(BaseHTTPRequestHandler):
    payload = b"test-onnx-bytes"
    requests = 0

    def do_GET(self):
        type(self).requests += 1
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.payload)))
        self.end_headers()
        self.wfile.write(self.payload)

    def log_message(self, *_args):
        pass


class DetectionHelperTests(unittest.TestCase):
    def test_normalize_classes(self):
        self.assertIsNone(normalize_classes(None, COCO_CLASSES))
        self.assertEqual(normalize_classes("person, 2", COCO_CLASSES), [0, 2])
        self.assertEqual(normalize_classes(["TRAFFIC_LIGHT", "laptop"], COCO_CLASSES), [9, 63])
        self.assertEqual(normalize_classes([], COCO_CLASSES), [])
        with self.assertRaises(AfError) as cm:
            normalize_classes("not-a-class", COCO_CLASSES)
        self.assertEqual(cm.exception.code, "USAGE_ERROR")

    def test_preprocess_letterbox(self):
        image = Image.new("RGB", (1000, 500), (10, 20, 30))
        tensor, transform = preprocess_image(image, 640)
        self.assertEqual(tensor.shape, (1, 3, 640, 640))
        self.assertEqual(tensor.dtype.name, "float32")
        self.assertEqual(transform["scale"], 0.64)
        self.assertEqual((transform["padX"], transform["padY"]), (0, 160))
        self.assertEqual((transform["origWidth"], transform["origHeight"]), (1000, 500))

    def test_decode_standard_output_and_nms(self):
        import numpy as np

        output = np.zeros((1, 84, 3), dtype=np.float32)
        # Anchor 0: person at center (320, 320), 200x100 (letterbox = original).
        output[0, :4, 0] = [320, 320, 200, 100]
        output[0, 4 + 0, 0] = 0.90
        # Anchor 1: a more confident overlapping car box; class-aware NMS keeps both.
        output[0, :4, 1] = [320, 320, 200, 100]
        output[0, 4 + 2, 1] = 0.95
        # Anchor 2: person below confidence threshold.
        output[0, :4, 2] = [100, 100, 20, 20]
        output[0, 4 + 0, 2] = 0.10
        transform = {"origWidth": 640, "origHeight": 640, "scale": 1.0, "padX": 0, "padY": 0, "inputSize": 640}

        all_dets = decode_outputs(output, transform, COCO_CLASSES, conf=0.5, iou=0.45,
                                  class_ids=None, max_results=10)
        self.assertEqual([d["label"] for d in all_dets], ["car", "person"])
        self.assertEqual(all_dets[1]["bbox"], {"x": 220, "y": 270, "width": 200, "height": 100})
        self.assertEqual((all_dets[1]["imageX"], all_dets[1]["imageY"]), (320.0, 320.0))

        persons = decode_outputs(output, transform, COCO_CLASSES, conf=0.5, iou=0.45,
                                 class_ids=[0], max_results=10)
        self.assertEqual(len(persons), 1)
        self.assertEqual(persons[0]["label"], "person")

        # Overlapping same-class boxes are suppressed.
        output[0, 4 + 0, 1] = 0.80
        persons = decode_outputs(output, transform, COCO_CLASSES, conf=0.5, iou=0.45,
                                 class_ids=[0], max_results=10)
        self.assertEqual(len(persons), 1)

    def test_decode_fused_output(self):
        import numpy as np

        output = np.array([[[10, 20, 110, 120, 0.9, 0]]], dtype=np.float32)
        transform = {"origWidth": 640, "origHeight": 640, "scale": 1.0, "padX": 0, "padY": 0, "inputSize": 640}
        dets = decode_outputs(output, transform, COCO_CLASSES, conf=0.5, iou=0.45,
                              class_ids=None, max_results=10)
        self.assertEqual(len(dets), 1)
        self.assertEqual(dets[0]["label"], "person")
        self.assertEqual(dets[0]["bbox"], {"x": 10, "y": 20, "width": 100, "height": 100})

    def test_download_model_atomic_and_verified(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _FileHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}/model.onnx"
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "models" / "test.onnx"
                payload = _FileHandler.payload
                result = download_model(url, target, expected_sha256=hashlib.sha256(payload).hexdigest(),
                                        expected_size=len(payload), timeout=10)
                self.assertEqual(result, target)
                self.assertEqual(target.read_bytes(), payload)
                with self.assertRaises(AfError) as cm:
                    download_model(url, Path(tmp) / "bad.onnx",
                                   expected_sha256="0" * 64, expected_size=len(payload), timeout=10)
                self.assertEqual(cm.exception.code, "MODEL_DOWNLOAD_ERROR")
                self.assertFalse((Path(tmp) / "bad.onnx").exists())
                self.assertFalse((Path(tmp) / "bad.onnx.part").exists())
        finally:
            server.shutdown()
            server.server_close()

    def test_models_registry_without_downloading(self):
        with tempfile.TemporaryDirectory() as tmp:
            rt = Runtime(data_dir=Path(tmp) / "data")
            try:
                models = rt.detect.models()
                self.assertEqual(models["default"], "yolo11n")
                spec = models["models"][0]
                self.assertFalse(spec["cached"])
                self.assertIn("yolo11n.onnx", spec["path"])
                self.assertEqual(len(spec["labels"]), 80)
            finally:
                rt.close()


@unittest.skipUnless(MODEL_SOURCE.exists() and SAMPLE_IMAGE.exists(),
                     "yolo11n.onnx / bus.jpg not available locally (set AF_TEST_YOLO11N_MODEL/AF_TEST_DETECT_IMAGE)")
class DetectionIntegrationTests(unittest.TestCase):
    def test_runtime_detect_find_with_cached_model(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            models = root / "data" / "models"
            models.mkdir(parents=True)
            shutil.copy(MODEL_SOURCE, models / "yolo11n.onnx")
            rt = Runtime(data_dir=root / "data")
            try:
                result = rt.detect.find(SAMPLE_IMAGE, classes=["bus", "person"], conf=0.25)
                self.assertTrue(result["found"])
                self.assertGreater(result["count"], 0)
                labels = {d["label"] for d in result["detections"]}
                self.assertIn("bus", labels)
                self.assertIn("person", labels)
                self.assertFalse(result["model"]["downloaded"])
                self.assertEqual(result["detections"][0]["x"], result["detections"][0]["imageX"])
                # Trace records the detection call.
                self.assertIn("detect.find", [trace["command"] for trace in rt.traces.recent(5)["traces"]])
            finally:
                rt.close()


if __name__ == "__main__":
    unittest.main()
