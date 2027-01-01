"""Local review of optional Coach clips. Never turn detector guesses into labels."""

from contextlib import closing
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from . import coach, storage

CLASSES = (
    "player",
    "enemy",
    "obstacle",
    "projectile",
    "resource",
    "interact",
    "health",
    "menu",
    "death",
)


def folder(session):
    if type(session) is not int or session <= 0:
        raise ValueError("Use a positive session number")
    return storage.DATA / "labels" / str(session)


def export(session):
    root = folder(session)
    with closing(coach.connect()) as db:
        rows = db.execute(
            """SELECT clips.id,clips.jpg,sessions.game FROM clips
          JOIN sessions ON sessions.id=clips.session WHERE clips.session=? ORDER BY clips.id""",
            (session,),
        )
        count = 0
        for uid, jpg, game in rows:
            path = root / "images" / f"{uid}.jpg"
            if path.exists():
                if path.read_bytes() != jpg:
                    raise ValueError(
                        "Existing clip differs. Preserve its annotations separately."
                    )
            else:
                with storage.atomic_file(path, "wb") as out:
                    out.write(jpg)
            count += 1
        if not count:
            raise ValueError("No recorded clips for that session")
    storage.atomic(root / "classes.json", list(CLASSES))
    storage.atomic(root / "game.json", game)
    return root


def image(root, clip):
    if type(clip) is not int or clip <= 0:
        raise ValueError("Invalid clip ID")
    pic = cv2.imread(str(root / "images" / f"{clip}.jpg"))
    if pic is None:
        raise ValueError("Missing or unreadable clip")
    return pic


def review(session, clip, boxes, *, empty=False):
    """Replace all labels for a reviewed image, using original pixel coordinates."""
    root = folder(session)
    h, w = image(root, clip).shape[:2]
    if bool(boxes) == empty:
        raise ValueError("Choose boxes or an explicit negative")
    lines = []
    for name, *coords in boxes:
        x, y, u, v = map(int, coords)
        if not 0 <= x < u <= w or not 0 <= y < v <= h:
            raise ValueError("Box outside clip")
        lines.append(
            f"{CLASSES.index(name)} {(x+u)/(2*w):.8f} {(y+v)/(2*h):.8f} {(u-x)/w:.8f} {(v-y)/h:.8f}\n"
        )
    with storage.atomic_file(root / "labels" / f"{clip}.txt") as out:
        out.writelines(dict.fromkeys(lines))


def reviewed(root, clip):
    for line in (root / "labels" / f"{clip}.txt").read_text().splitlines():
        k, *vals = line.split()
        x, y, w, h = map(float, vals)
        if not (
            0 <= int(k) < len(CLASSES)
            and 0 < w <= 1
            and 0 < h <= 1
            and w / 2 - 1e-7 <= x <= 1 - w / 2 + 1e-7
            and h / 2 - 1e-7 <= y <= 1 - h / 2 + 1e-7
        ):
            raise ValueError("Invalid local annotation")
        yield CLASSES[int(k)], x - w / 2, y - h / 2, x + w / 2, y + h / 2


def overlap(a, b):
    _, x, y, u, v = a[:5]
    _, r, s, t, q = b[:5]
    intersection = max(0, min(t, u) - max(r, x)) * max(0, min(q, v) - max(s, y))
    return intersection / ((u - x) * (v - y) + (t - r) * (q - s) - intersection)


def evaluate(session, detector):
    """Score only reviewed images. Match same-class detections one-to-one."""
    root = folder(session)
    frames = tp = fp = fn = 0
    for path in sorted((root / "labels").glob("*.txt")):
        clip = int(path.stem)
        expected = list(reviewed(root, clip))
        for box in detector(image(root, clip)):
            options = [
                (overlap(e, box), i) for i, e in enumerate(expected) if box[0] == e[0]
            ]
            iou, i = max(options, default=(0, 0))
            if iou >= 0.5:
                expected.pop(i)
                tp += 1
            else:
                fp += 1
        fn += len(expected)
        frames += 1
    if not frames:
        raise ValueError("No reviewed images")
    return dict(
        frames=frames,
        tp=tp,
        fp=fp,
        fn=fn,
        precision=tp / (tp + fp) if tp + fp else None,
        recall=tp / (tp + fn) if tp + fn else None,
    )


class Templates:
    """Optional same-scale sprite cues from explicitly selected local annotations."""

    def __init__(self, game, pairs):
        self.patches = []
        for session, clip in pairs:
            root = folder(session)
            if json.loads((root / "game.json").read_text()) != game:
                raise ValueError("Template belongs to another game")
            frame = image(root, clip)
            small = self.resize(frame)
            h, w = small.shape[:2]
            for tag, x, y, u, v in reviewed(root, clip):
                if tag not in (
                    "enemy",
                    "projectile",
                    "resource",
                    "interact",
                    "obstacle",
                ):
                    continue
                tile = small[
                    round(y * h) : round(v * h), round(x * w) : round(u * w)
                ].copy()
                a, b = tile.shape[:2]
                if (
                    min(a, b) < 5
                    or max(a, b) > 48
                    or tile.std(axis=(0, 1)).max() < 5
                    or len(self.patches) >= 6
                ):
                    raise ValueError(
                        "Use up to six textured 10–96 pixel sprites at 640px"
                    )
                self.patches.append((tag, tile, h))
        if not self.patches:
            raise ValueError("No supported template boxes")

    @staticmethod
    def resize(frame):
        h, w = frame.shape[:2]
        return cv2.resize(
            frame, (320, max(1, round(h * 320 / w))), interpolation=cv2.INTER_AREA
        )

    def __call__(self, frame):
        small = self.resize(frame)
        h, w = small.shape[:2]
        # Exclude the HUD and keep the CPU cost bounded to nearby objects.
        for tag, tile, height in self.patches:
            x0, y0 = (w // 24 if tag == "resource" else w // 5), h // 4
            roi = small[y0 : 4 * h // 5, x0 : w - x0]
            a, b = tile.shape[:2]
            if height != h or h < 100:
                continue
            scores = cv2.matchTemplate(roi, tile, cv2.TM_CCOEFF_NORMED)
            for _ in range(3):
                _, sim, _, (x, y) = cv2.minMaxLoc(scores)
                if sim < 0.84:
                    break
                yield [
                    tag,
                    (x + x0) / w,
                    (y + y0) / h,
                    (x + x0 + b) / w,
                    (y + y0 + a) / h,
                    sim,
                ]
                scores[max(0, y - a) : y + a, max(0, x - b) : x + b] = 0


def main(args=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="cmd", required=True)
    for cmd in ("export", "review", "check"):
        parser = sub.add_parser(cmd)
        parser.add_argument("session", type=int)
        if cmd == "review":
            parser.add_argument("clip", type=int)
            group = parser.add_mutually_exclusive_group(required=True)
            group.add_argument(
                "--box",
                nargs=5,
                action="append",
                metavar=("CLASS", "X", "Y", "X2", "Y2"),
            )
            group.add_argument("--empty", action="store_true")
        if cmd == "check":
            parser.add_argument("model", type=Path)
    opts = cli.parse_args(args)
    with storage.exclusive():
        if opts.cmd == "export":
            print(export(opts.session))
        elif opts.cmd == "review":
            review(opts.session, opts.clip, opts.box or [], empty=opts.empty)
        else:
            from .backend.yolox import Detector

            print(json.dumps(evaluate(opts.session, Detector(opts.model))))


if __name__ == "__main__":
    main()
