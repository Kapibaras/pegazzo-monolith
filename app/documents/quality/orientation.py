from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image

from app.config.constants import QualityConfig

MODEL_PATH = Path(__file__).parent / "models" / "doc_orientation.onnx"
ANGLES = (0, 90, 180, 270)
_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


@cache
def _session():
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.log_severity_level = 3
    return ort.InferenceSession(str(MODEL_PATH), sess_options=options, providers=["CPUExecutionProvider"])


def _input(image: Image.Image) -> np.ndarray:
    scale = 256 / min(image.size)
    resized = image.resize((max(224, round(image.width * scale)), max(224, round(image.height * scale))))
    left, top = (resized.width - 224) // 2, (resized.height - 224) // 2
    pixels = np.asarray(resized.crop((left, top, left + 224, top + 224)), dtype=np.float32) / 255.0
    return ((pixels - _MEAN) / _STD).transpose(2, 0, 1)[np.newaxis].astype(np.float32)


def detect(image: Image.Image) -> tuple[int, float]:
    """Return the counterclockwise angle that turns an RGB document image upright, and the model confidence."""
    scores = _session().run(None, {"x": _input(image)})[0][0]
    best = int(np.argmax(scores))
    return ANGLES[best], float(scores[best])


def upright(image: Image.Image) -> tuple[Image.Image, int, float]:
    """Rotate *image* upright when the model is confident enough; return it with the detected angle and confidence."""
    angle, confidence = detect(image)
    if angle and confidence >= QualityConfig.ORIENTATION_MIN_CONFIDENCE:
        return image.rotate(angle, expand=True), angle, confidence
    return image, angle, confidence
