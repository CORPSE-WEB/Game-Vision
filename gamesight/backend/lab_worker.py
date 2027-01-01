"""Local worker entry points. Heavy packages live outside the desktop venv."""

import json
import os
from pathlib import Path
import sys

ROOT = Path.home() / ".local/share/game-vision-lab"
DATA = Path.home() / ".local/share/game-vision"
os.environ.update(
    OMP_NUM_THREADS="2",
    OPENBLAS_NUM_THREADS="1",
    HF_HUB_OFFLINE="1",
    YOLO_AUTOINSTALL="false",
)


def train(source):
    import numpy as np
    from sklearn.neural_network import MLPClassifier
    import tempfile

    source = Path(source)
    with np.load(source, allow_pickle=False) as demo:
        x = demo["features"].astype("float64") / 255
        y = demo["actions"].astype(int)
    if len(x) < 40 or len(set(y)) < 2:
        print("Need 40 examples covering at least two actions.")
        return
    # Hold out entire runs of samples, not random adjacent frames.
    valid = np.arange(len(x)) // 10 % 5 == 3
    mean = x[~valid].mean(axis=0)
    scale = np.maximum(x[~valid].std(axis=0), 0.025)
    inputs = (x - mean) / scale
    clf = MLPClassifier(
        hidden_layer_sizes=(48,), max_iter=1200, random_state=7, solver="lbfgs"
    )
    if len(set(y[~valid])) < 2:
        print("Not enough distinct actions outside the validation blocks.")
        return
    clf.fit(inputs[~valid], y[~valid])
    pred = clf.predict(inputs[valid])
    score = float(np.mean(pred == y[valid]))
    baseline = float(np.mean(y[valid] == np.bincount(y[~valid]).argmax()))
    print(
        f"{source.stem} · {len(x)} examples · validation {score:.1%} · majority {baseline:.1%}"
    )
    if score < 0.6 or score <= baseline or len(set(pred)) < 2:
        print("Rejected. Keeping current policy.")
        return
    folder = DATA / "policies"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / source.name
    if path.exists():
        with np.load(path, allow_pickle=False) as old:
            logits = np.maximum(x[valid] @ old["a"] + old["b"], 0) @ old["c"] + old["d"]
            indices = (
                (logits[:, 0] > 0).astype(int)
                if logits.shape[1] == 1
                else logits.argmax(1)
            )
            previous = float(np.mean(old["labels"][indices] == y[valid]))
            print(f"Previous checkpoint on same blocks {previous:.1%}")
            if previous >= score:
                print("Keeping previous checkpoint.")
                return
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        try:
            np.savez(
                f,
                a=clf.coefs_[0] / scale[:, None],
                b=clf.intercepts_[0] - (mean / scale) @ clf.coefs_[0],
                c=clf.coefs_[1],
                d=clf.intercepts_[1],
                labels=clf.classes_,
                score=score,
                examples=len(x),
                reference=x,
            )
            f.flush()
            if path.exists():
                # Keep the serving checkpoint in place until publication.
                import shutil

                shutil.copy2(path, path.with_suffix(".previous"))
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)
    print("Saved local checkpoint.")


def detector():
    import torch
    from torch.nn import (
        BatchNorm2d,
        Sequential,
        ModuleList,
        Upsample,
        SiLU,
        Conv2d,
        MaxPool2d,
    )
    from ultralytics.nn.modules import Bottleneck, SPPF, C2f, Detect, Concat, DFL, Conv
    from ultralytics.nn.tasks import DetectionModel

    with torch.serialization.safe_globals(
        [
            Bottleneck,
            SPPF,
            C2f,
            Detect,
            Concat,
            DFL,
            Conv,
            DetectionModel,
            BatchNorm2d,
            Sequential,
            ModuleList,
            Upsample,
            SiLU,
            Conv2d,
            MaxPool2d,
        ]
    ):
        return (
            torch.load(
                ROOT / "src/Hollow-knight-AI/best.pt",
                map_location="cpu",
                weights_only=True,
            )["model"]
            .float()
            .eval()
        )


def detect(model, frame):
    import torch, cv2, supervision as sv
    import numpy as np

    scaled = cv2.resize(frame, (640, 640))
    with torch.no_grad():
        tensor = (
            torch.from_numpy(scaled[:, :, ::-1].copy()).permute(2, 0, 1)[None].float()
            / 255
        )
        data = model(tensor)[0][0].T.numpy()
    probabilities = data[:, 4:]
    keep = probabilities.max(axis=1) > 0.55
    if not keep.any():
        return []
    xy = data[keep, :2]
    wh = data[keep, 2:4] / 2
    det = sv.Detections(
        xyxy=np.clip(np.hstack([xy - wh, xy + wh]) / 640, 0, 1),
        class_id=probabilities[keep].argmax(axis=1),
        confidence=probabilities[keep].max(axis=1),
    ).with_nms()
    return [
        [model.names[int(cls)], *box.tolist()]
        for cls, box in zip(det.class_id[:12], det.xyxy[:12])
    ]


def observe(game):
    import base64, cv2, numpy as np, re

    engine = None
    hk = detector() if game == "hollow" else None
    custom = None
    if game.startswith("yolox:"):
        try:
            if __package__:
                from .yolox import Detector
            else:
                from yolox import Detector

            custom = Detector(Path(game[6:]))
        except Exception as exc:
            print("ERROR YOLOX unavailable " + str(exc)[:120], flush=True)
    import time

    if custom is None or os.getenv("GV_DETECTOR_OCR") == "1":
        from rapidocr import RapidOCR

        cv2.setNumThreads(1)
        engine = RapidOCR(
            params={
                "EngineConfig.onnxruntime.intra_op_num_threads": 1,
                "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            }
        )
    next_ocr = 0.0
    anchors = {}
    for line in sys.stdin:
        try:
            frame = cv2.imdecode(np.frombuffer(base64.b64decode(line), np.uint8), 1)
            boxes = detect(hk, frame) if hk else []
            if custom is not None:
                try:
                    boxes = custom(frame)
                except Exception as exc:
                    print("ERROR YOLOX disabled " + str(exc)[:120], flush=True)
                    custom = None
                    continue
            if engine is None or (custom is not None and time.monotonic() < next_ocr):
                print("GV " + json.dumps(boxes[:20]), flush=True)
                continue
            next_ocr = time.monotonic() + 1.5
            result = engine(frame)
            # Keep only gameplay vocabulary. Never forward chat or arbitrary screen text.
            for word, points, score in zip(
                result.txts or (),
                result.boxes if result.boxes is not None else (),
                result.scores or (),
            ):
                if score < 0.70:
                    continue
                found = re.search(
                    r"\b(pause[d]?|resume|inventory|game over|respawn|spectating|settings|health|mana|objective|quest|crafting|oxygen|stamina|save and quit|round over|victory|defeat)\b",
                    word.lower(),
                )
                if found:
                    pts = points / [frame.shape[1], frame.shape[0]]
                    coords = np.concatenate([pts.min(axis=0), pts.max(axis=0)])
                    last = anchors.get(found[0])
                    if last is not None and np.max(np.abs(coords - last)) < 0.05:
                        coords = last * 0.65 + coords * 0.35
                    anchors[found[0]] = coords
                    boxes.append([found[0], *coords.tolist()])
            print("GV " + json.dumps(boxes[:20]), flush=True)
        except Exception as exc:
            print("ERROR " + type(exc).__name__ + " " + str(exc)[:130], flush=True)


def index_video(path, game):
    import whisper, faiss
    from scenedetect import detect, ContentDetector
    from sentence_transformers import SentenceTransformer

    scenes = detect(path, ContentDetector())
    print(f"Found {len(scenes)} scene segments", flush=True)
    audio = whisper.load_model(
        "tiny.en", device="cpu", download_root=str(ROOT / "models")
    )
    notes = audio.transcribe(path, fp16=False, language="en")["segments"]
    if not notes:
        print("No spoken commentary found.")
        return
    encoder = SentenceTransformer(str(ROOT / "models/minilm"), device="cpu")
    vectors = encoder.encode([n["text"] for n in notes], normalize_embeddings=True)
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    folder = DATA / "video" / game
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = str(__import__("time").time_ns())
    faiss.write_index(index, str(folder / (key + ".faiss")))
    (folder / (key + ".json")).write_text(
        json.dumps(
            dict(
                notes=[[n["start"], n["text"]] for n in notes],
                scenes=[a.get_seconds() for a, b in scenes],
            )
        )
    )
    print(f"Indexed {len(notes)} local commentary segments.")


def search(game, question):
    import faiss
    from sentence_transformers import SentenceTransformer

    encoder = SentenceTransformer(str(ROOT / "models/minilm"), device="cpu")
    query = encoder.encode([question], normalize_embeddings=True)
    hits = []
    for path in (DATA / "video" / game).glob("*.json"):
        notes = json.loads(path.read_text())["notes"]
        index = faiss.read_index(str(path.with_suffix(".faiss")))
        scores, ids = index.search(query, min(3, len(notes)))
        hits.extend((float(s), *notes[i]) for s, i in zip(scores[0], ids[0]))
    for score, t, words in sorted(hits, reverse=True)[:5]:
        print(f"{int(t//60)}m{int(t%60):02d}s · {score:.2f} · {words.strip()}")
    if not hits:
        print("Index a commentary video first.")


def cs2():
    from pygsi import GSIServer
    import re

    ids = re.findall(
        r'"([0-9]{17})"',
        (Path.home() / ".steam/steam/config/loginusers.vdf").read_text(),
    )
    if not ids:
        raise ValueError("No local Steam player ID found")
    app = GSIServer(ids, host="127.0.0.1", port=4213)

    @app.on_state_update
    async def status(player_id, old, new):
        if new.player:
            print(
                f"Activity {new.player.activity} · HP {new.player.state.health} · round {new.round.phase if new.round else 'unknown'}",
                flush=True,
            )

    app.run()


if __name__ == "__main__":
    from typing import Callable

    operations: dict[str, Callable] = {
        "train": train,
        "observe": observe,
        "video": index_video,
        "search": search,
        "cs2": cs2,
    }
    if sys.argv[1] in ("train", "video"):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
        from gamesight.runtime_lock import activity_lock

        with activity_lock():
            operations[sys.argv[1]](*sys.argv[2:])
    else:
        operations[sys.argv[1]](*sys.argv[2:])
