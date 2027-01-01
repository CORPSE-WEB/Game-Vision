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
    if before.gray.shape == after.gray.shape and before.gray.shape == (63,112):
        roi=before.gray[21:59]
        points=cv2.goodFeaturesToTrack(roi,60,.025,4)
        if points is not None and len(points)>=12:
            moved,ok,err=cv2.calcOpticalFlowPyrLK(roi,after.gray[21:59],points,None,winSize=(13,13),maxLevel=2)
            if moved is not None:
                keep=(ok[:,0]==1)&(err[:,0]<10)
                offsets=(moved-points)[keep,0,:]
                if len(offsets)>=12:
                    median=np.median(offsets,axis=0)
                    agree=np.linalg.norm(offsets-median,axis=1)<.7
                    locations=points[keep,0,0][agree]
                    if (agree.mean()>.8 and np.count_nonzero(locations<42)>=4
                            and np.count_nonzero(locations>70)>=4 and median[0]*dx<-.9):
                        return "terrain"
    # A scrolling camera normally shifts terrain opposite to travel.
    # Exclude the upper HUD and demand agreement in two separate ground patches.
    estimates = []
    for x in (2, 60):
        left = before.gray[32:59, x:x + 50].astype(np.float32)
        right = after.gray[32:59, x:x + 50].astype(np.float32)
        if min(left.std(), right.std()) < 6:
            return None
        (shift, _), confidence = cv2.phaseCorrelate(left, right)
        if confidence < 0.35 or not np.isfinite([shift, confidence]).all():
            return None
        estimates.append(shift)
    if abs(estimates[0] - estimates[1]) > 1.5:
        return None
    return "terrain" if all(shift * dx < -0.75 for shift in estimates) else "no match"


def scroll(before, after, direction):
    """Consensus of textured ground patches. Allow vertical travel during a jump."""
    if direction not in ("left","right"):
        return None
    offsets=[]
    for x in (48,88,200,240):
        ref=before[42:88,x:x+30]
        if ref.std()<10:
            continue
        match=cv2.matchTemplate(after[:,x-36:x+66],ref,cv2.TM_CCOEFF_NORMED)
        _,confidence,_,(u,v)=cv2.minMaxLoc(match)
        if confidence>.72:
            offsets.append((x,u-36,v-42))
    # Opposite sides must agree. Ignore scrolling UI, isolated actors and parallax.
    for x,dx,dy in offsets:
        if x<160 and any(u>=160 and abs(dx-a)<=2 and abs(dy-b)<=2 for u,a,b in offsets):
            if abs(dx)<=1 and abs(dy)<=1:
                return "stationary"
            if dx*(1 if direction=="left" else -1)>=2:
                return "terrain"
    return None
