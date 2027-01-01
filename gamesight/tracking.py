"""Optional geometric steering for sparse 2D scenes with distinct colored markers."""

import cv2
import numpy as np


def objects(bgr):
    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 118, 142), (180, 255, 255))
    if cv2.countNonZero(mask) > 0.115 * h * w:
        return {}
    kernel = np.ones((max(3, round(w * 0.007)) | 1,) * 2, np.uint8)
    found = {}
    low = 0
    # Segment hues independently. Touching markers can otherwise become a single blob.
    for limit, color in (
        (7, "red"),
        (19, "orange"),
        (35, "yellow"),
        (82, "green"),
        (98, "cyan"),
        (128, "blue"),
        (150, "purple"),
        (170, "pink"),
        (181, "red"),
    ):
        channel = cv2.inRange(hsv, (low, 118, 142), (limit - 1, 255, 255))
        low = limit
        if cv2.countNonZero(channel) < h * w * 0.0004:
            continue
        filled = cv2.morphologyEx(channel, cv2.MORPH_CLOSE, kernel)
        _, _, stats, centers = cv2.connectedComponentsWithStats(filled)
        for i in np.argsort(stats[1:, 4])[::-1][:5] + 1:
            x, y, bw, bh, area = stats[i]
            if area < h * w * 0.00065:
                break
            if area > h * w * 0.04 or not 0.45 < bw / bh < 2.2 or y < h * 0.08:
                continue
            if color in found:
                found[color] = None
            else:
                found[color] = tuple(
                    round(float(v) * 100 / d, 1) for v, d in zip(centers[i], (w, h))
                )
    markers = {name: pos for name, pos in found.items() if pos is not None}
    return markers if 2 <= len(markers) <= 5 else {}


def direction(markers, player, target):
    if player == target or player not in markers or target not in markers:
        return None
    x, y = markers[player]
    tx, ty = markers[target]
    dx, dy = tx - x, ty - y
    if max(abs(dx), abs(dy)) < 2:
        return "still"
    if abs(dx) >= abs(dy):
        return "right" if dx > 0 else "left"
    return "down" if dy > 0 else "up"


def response(before, after, move, player=None, scrolling=False):
    """Conservative motion evidence. Camera motion alone never verifies a player."""
    vectors = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
    if move not in vectors:
        return None
    dx, dy = vectors[move]
    if player:
        centers = []
        for frame in (before, after):
            image = cv2.imdecode(np.frombuffer(frame.jpg, np.uint8), cv2.IMREAD_COLOR)
            point = objects(image).get(player)
            if point is None:
                return None
            centers.append(point)
        (x, y), (u, v) = centers
        if (u - x) * dx + (v - y) * dy > 0.8:
            return "marker"
        return "no match"
    if not scrolling or not dx:
        return None
    # Estimate consensus motion across separate regions before phase correlation.
    if before.gray.shape == after.gray.shape and before.gray.shape == (63, 112):
        roi = before.gray[21:59]
        points = cv2.goodFeaturesToTrack(roi, 60, 0.025, 4)
        if points is not None and len(points) >= 12:
            moved, ok, err = cv2.calcOpticalFlowPyrLK(
                roi, after.gray[21:59], points, None, winSize=(13, 13), maxLevel=2
            )
            if moved is not None:
                keep = (ok[:, 0] == 1) & (err[:, 0] < 10)
                offsets = (moved - points)[keep, 0, :]
                if len(offsets) >= 12:
                    median = np.median(offsets, axis=0)
                    agree = np.linalg.norm(offsets - median, axis=1) < 0.7
                    locations = points[keep, 0, 0][agree]
                    if (
                        agree.mean() > 0.8
                        and np.count_nonzero(locations < 42) >= 4
                        and np.count_nonzero(locations > 70) >= 4
                        and median[0] * dx < -0.9
                    ):
                        return "terrain"
    # A scrolling camera normally shifts terrain opposite to travel.
    # Exclude the upper HUD and demand agreement in two separate ground patches.
    estimates = []
    for x in (2, 60):
        left = before.gray[32:59, x : x + 50].astype(np.float32)
        right = after.gray[32:59, x : x + 50].astype(np.float32)
        if min(left.std(), right.std()) < 6:
            return None
        (shift, _), confidence = cv2.phaseCorrelate(left, right)
        if confidence < 0.35 or not np.isfinite([shift, confidence]).all():
            return None
        estimates.append(shift)
    if abs(estimates[0] - estimates[1]) > 1.5:
        return None
    return "terrain" if all(shift * dx < -0.75 for shift in estimates) else "no match"


def edge_consensus(before, after):
    """Remove uninformative shading and compare four disjoint ground regions."""

    def edges(m):
        blurred = cv2.GaussianBlur(m, (7, 7), 1.5)
        return cv2.subtract(m, blurred, dtype=cv2.CV_32F)

    a, b = edges(before), edges(after)
    offsets = []
    for x in (38, 88, 184, 234):
        ref = a[33:82, x : x + 49]
        if ref.std() < 0.7:
            continue
        scores = cv2.matchTemplate(b[:, x - 36 : x + 85], ref, cv2.TM_CCOEFF_NORMED)
        _, best, _, (u, v) = cv2.minMaxLoc(scores)
        scores[max(0, v - 3) : v + 4, max(0, u - 3) : u + 4] = 0
        if best >= 0.37 and best - scores.max() >= 0.09:
            offsets.append((u - 36, v - 33))
    # Three votes necessarily span both sides. Count each patch only once.
    for dx, dy in offsets:
        group = [(u, v) for u, v in offsets if abs(dx - u) <= 1 and abs(dy - v) <= 1]
        if len(group) >= 3:
            return tuple(np.median(group, axis=0))
    return None


def scroll(before, after, direction):
    """Consensus of textured ground patches. Allow vertical travel during a jump."""
    if direction not in ("left", "right"):
        return None
    offsets = []
    # Dim foreground tiles still produce distinctive high-correlation matches.
    # Require agreement across the player, including the sign of camera motion.
    for x in (42, 75, 98, 200, 236, 255):
        ref = before[35:76, x : x + 26]
        contrast = ref.std()
        if contrast < 3 or np.ptp(ref) < 12:
            continue
        match = cv2.matchTemplate(after[:, x - 36 : x + 62], ref, cv2.TM_CCOEFF_NORMED)
        _, confidence, _, (u, v) = cv2.minMaxLoc(match)
        if confidence >= (0.88 if contrast < 10 else 0.75):
            offsets.append((x, u - 36, v - 35))
    votes = []
    for x, dx, dy in offsets:
        group = [u for u, a, b in offsets if abs(dx - a) <= 2 and abs(dy - b) <= 2]
        if min(group) < 160 < max(group):
            votes.append((len(group), dx, dy))
    if votes:
        n, dx, dy = max(votes, key=lambda row: row[0])
        if any(k == n and abs(dx - u) > 3 for k, u, v in votes):
            return None
    else:
        offset = edge_consensus(before, after)
        if offset is None:
            return None
        dx, dy = offset
    if abs(dx) <= 1 and abs(dy) <= 1:
        return "stationary"
    if dx * (1 if direction == "left" else -1) >= 2:
        return "terrain"
    return None
