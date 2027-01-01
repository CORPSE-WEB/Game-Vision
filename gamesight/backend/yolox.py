"""Optional profile-specific YOLOX Nano, decoded xywh ONNX output only."""

import json
import re


def decode(data, names, shape, threshold=0.6, *, scored=False):
    import cv2
    import numpy as np

    if (
        data.ndim != 3
        or data.shape[0] != 1
        or data.shape[2] != 5 + len(names)
        or not names
        or data.shape[1] > 50000
    ):
        raise ValueError("Expected decoded [1,N,5+classes] YOLOX predictions")
    h, w = shape[:2]
    scale = 416 / max(w, h)
    rows = data[0]
    ids = rows[:, 5:].argmax(axis=1)
    conf = rows[:, 4] * rows[:, 5:].max(axis=1)
    mask = (
        np.isfinite(rows).all(axis=1)
        & (rows[:, 4:] >= 0).all(axis=1)
        & (rows[:, 4:] <= 1).all(axis=1)
        & (conf >= threshold)
        & (conf <= 1)
        & (rows[:, 2:4] > 0).all(axis=1)
    )
    rows, ids, conf = rows[mask], ids[mask], conf[mask]
    if len(rows) > 500:
        selected = np.argsort(-conf)[:500]
        rows, ids, conf = rows[selected], ids[selected], conf[selected]
    boxes = rows[:, :4].astype(float) / scale
    boxes[:, :2] -= boxes[:, 2:] / 2
    result = []
    for cls in np.unique(ids):
        idx = np.flatnonzero(ids == cls)
        keep = cv2.dnn.NMSBoxes(
            boxes[idx].tolist(), conf[idx].tolist(), threshold, 0.45
        )
        for k in keep:
            i = idx[int(k)]
            x, y, bw, bh = boxes[i]
            coords = np.clip([x / w, y / h, (x + bw) / w, (y + bh) / h], 0, 1)
            if coords[0] < coords[2] and coords[1] < coords[3]:
                result.append((conf[i], [names[cls], *coords.tolist()]))
    return [
        box + [float(confidence)] if scored else box
        for confidence, box in sorted(result, reverse=True)[:12]
    ]


class Detector:
    def __init__(self, path):
        import cv2

        self.names = json.loads(path.with_suffix(".json").read_text())
        if (
            not isinstance(self.names, list)
            or not 1 <= len(self.names) <= 256
            or not all(
                isinstance(n, str) and re.fullmatch("[A-Za-z0-9 _-]{1,32}", n)
                for n in self.names
            )
        ):
            raise ValueError("Invalid class names")
        import os

        self.runtime = None
        self.canvas = None
        cv2.setNumThreads(1)
        if os.getenv("GV_ONNX_RUNTIME") == "1":
            try:
                import onnxruntime as ort

                ort.disable_telemetry_events()
                settings = ort.SessionOptions()
                settings.intra_op_num_threads = 1
                settings.inter_op_num_threads = 1
                self.runtime = ort.InferenceSession(
                    str(path), settings, providers=["CPUExecutionProvider"]
                )
                self.input_name = self.runtime.get_inputs()[0].name
            except Exception as exc:
                import logging

                self.runtime = None
                logging.getLogger(__name__).warning(
                    "ONNX Runtime unavailable (%s), using OpenCV", type(exc).__name__
                )
        if self.runtime is None:
            self.net = cv2.dnn.readNetFromONNX(str(path))

    def __call__(self, frame):
        import cv2
        import numpy as np

        h, w = frame.shape[:2]
        ratio = 416 / max(w, h)
        if self.canvas is None:
            self.canvas = np.empty((416, 416, 3), np.uint8)
        canvas = self.canvas
        canvas.fill(114)
        resized = cv2.resize(
            frame, (max(1, round(w * ratio)), max(1, round(h * ratio)))
        )
        canvas[: resized.shape[0], : resized.shape[1]] = resized
        blob = cv2.dnn.blobFromImage(canvas)
        if self.runtime is not None:
            predictions = self.runtime.run(None, {self.input_name: blob})[0]
        else:
            self.net.setInput(blob)
            predictions = self.net.forward()
        return decode(predictions, self.names, frame.shape, threshold=0.65, scored=True)
