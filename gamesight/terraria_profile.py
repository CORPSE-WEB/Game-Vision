"""Optional classic-UI calibration. This module has no access to the input device."""

import cv2
import numpy as np

from .visual_rules import Scene, blobs

NAME = "terraria"
APPLICATIONS = ("terraria.bin.x86_64", "terraria.exe", "terraria")
DEFAULTS = {"route": "right", "navigation": "horizontal"}


def row_size(points):
    return max(
        (sum(abs(y - v) < max(2, size * 0.4) for v, _ in points) for y, size in points),
        default=0,
    )


def hud(bgr):
    """Look for the classic heart row and hotbar. Expanded inventory vetoes play."""
    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr[: max(1, h * 2 // 5)], cv2.COLOR_BGR2HSV)
    life = hsv[: h // 12, w * 3 // 5 : int(w * 0.95)]
    red = cv2.bitwise_or(
        cv2.inRange(life, (0, 135, 135), (10, 255, 255)),
        cv2.inRange(life, (168, 135, 135), (180, 255, 255)),
    )
    # Compression and UI scaling can bridge adjacent hearts with a thin red
    # streak. Remove these bridges before counting aligned components.
    red = cv2.morphologyEx(red, cv2.MORPH_OPEN, np.ones((3, 2), np.uint8))
    hearts = [
        (p[1], height)
        for (_, _, width, height, area), p in blobs(
            red, max(5, w * w // 65000), w * w * 0.003
        )
        if p[1] < h * 0.055
        and 0.55 < width / height < 2
        and width <= 0.055 * w
        and area > 0.4 * width * height
    ]
    slots = cv2.inRange(hsv[:, : w * 3 // 5], (98, 55, 55), (133, 255, 240))
    items = [
        (p[1], height)
        for (_, _, width, height, _), p in blobs(slots, 15, w * w * 0.008)
        if 0.62 < width / height < 1.6 and w * 0.012 < width < w * 0.081
    ]
    top = row_size([(y, size) for y, size in items if y < h * 0.12])
    lower = [(y, size) for y, size in items if y >= h * 0.12]
    inventory = len(lower) >= 10 and row_size(lower) >= 5
    menu = cv2.inRange(
        cv2.cvtColor(
            bgr[h * 3 // 8 : h * 5 // 8, w // 3 : 2 * w // 3], cv2.COLOR_BGR2HSV
        ),
        (114, 95, 60),
        (138, 225, 165),
    )
    inventory |= cv2.countNonZero(menu) > 0.65 * menu.size
    # A sky behind translucent slots often joins them into one connected region.
    # Require the gold selection and adjacent blue strip in that case.
    gold = cv2.inRange(hsv[: h // 8, : w * 3 // 5], (18, 150, 170), (36, 255, 255))
    selected = any(
        0.68 < width / height < 1.48
        and w * 0.014 < width < w * 0.08
        and area > 0.38 * width * height
        for (_, _, width, height, area), _ in blobs(gold, 24, w * w * 0.007)
    )
    blue = cv2.inRange(hsv[: h // 8, : w * 3 // 5], (107, 75, 70), (131, 215, 202))
    strip = np.count_nonzero(blue, axis=1).max() > w * 0.12
    count = int(row_size(hearts))
    return (
        (count if 1 <= count <= 20 else None),
        bool(selected and (top >= 4 or strip)),
        bool(inventory),
    )


def near_terrain(gray):
    # Ground-connected vertical faces on either side of a centered avatar.
    edges = cv2.Canny(gray, 35, 100)
    for name, x in (("right", 59), ("left", 46)):
        if (edges[31:39, x : x + 7] > 0).sum(axis=0).max() >= 6 and gray[
            39:50, x : x + 7
        ].std() > 7:
            return name
    return ""


def surface(bgr):
    """Follow a grass/dirt boundary near the feet, abstaining in other biomes."""
    h, w = bgr.shape[:2]
    patch = bgr[h * 2 // 5 : h * 3 // 4, w * 3 // 8 : w * 5 // 8]
    b, g, r = cv2.split(patch)
    grass = (g > 70) & (cv2.subtract(g, r) > 32) & (cv2.subtract(g, b) > 15)
    soil = (r > b) & (r >= g) & (b < 95)
    margin = max(3, h // 50)
    boundary = grass[:-margin] & soil[margin:]
    mid = boundary.shape[1] // 2
    low, high = int(0.105 * h), int(0.17 * h)
    if boundary[low:high, mid - w // 32 : mid + w // 32].sum() < w // 100:
        return "", ""
    for d, field in (
        ("right", boundary[:, mid:]),
        ("left", boundary[:, :mid][:, ::-1]),
    ):
        ahead = field[:, w // 36 : w // 10]
        if ahead[: int(0.09 * h)].any(axis=0).mean() > 0.45:
            return d, ""
        # A large unsupported drop beyond a visible lip. Stop before committing.
        if (
            ahead[: int(0.24 * h)].any(axis=0).mean() < 0.15
            and ahead[int(0.24 * h) :].any(axis=0).mean() > 0.2
        ):
            return "", d
    return "", ""


def slime(bgr):
    # A green, compact sprite above a short red enemy health bar.
    h, w = bgr.shape[:2]
    y0, x0 = h // 4, w // 4
    roi = bgr[y0 : h * 3 // 4, x0 : w * 3 // 4]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (65, 100, 145), (84, 245, 255))
    for (_, y, bw, bh, area), (cx, cy) in blobs(green, 20, 0.003 * w * h):
        if not (
            0.65 < bw / bh < 2 and area > bw * bh * 0.53 and 0.009 * w < bw < 0.06 * w
        ):
            continue
        below = hsv[
            y + bh : y + bh + int(0.05 * h), max(0, int(cx - bw)) : int(cx + bw)
        ]
        if below.size:
            red = cv2.inRange(below, (0, 125, 40), (10, 255, 230))
            if np.count_nonzero(red, axis=1).max() > bw * 0.55:
                return (100 * (x0 + cx) / w, 100 * (y0 + cy) / h)
    return None


def inspect(bgr, cap, previous):
    gray = cap.gray
    life, bar, inventory = hud(bgr)
    death = motion = False
    if bar and life is None:
        h, w = bgr.shape[:2]
        center = cv2.cvtColor(
            bgr[int(0.42 * h) : h // 2, w // 3 : 2 * w // 3], cv2.COLOR_BGR2HSV
        )
        # The death text spans the centre of the screen. Its hue
        # straddles the HSV wrap, especially with compressed frames.
        pink = cv2.bitwise_or(
            cv2.inRange(center, (156, 25, 165), (179, 188, 255)),
            cv2.inRange(center, (0, 25, 165), (9, 188, 255)),
        )
        death |= bool(
            cv2.countNonZero(pink) > pink.size * 0.022
            and (pink > 0).any(axis=0).mean() > 0.32
        )
    world = bool(
        life
        and bar
        and gray[25:39, 52:60].std() > 2
        and gray[22:55].std() > 3
        and np.ptp(gray[22:55]) >= 14
    )
    player = (50, 50)
    wall, drop = surface(bgr)
    wall = wall or near_terrain(gray)
    if previous is not None:
        diff = cv2.absdiff(gray, previous.gray)
        near = np.count_nonzero(diff[23:40, 38:51] > 30) + np.count_nonzero(
            diff[23:40, 61:74] > 30
        )
        motion = 9 <= near < 100 and cap.changed < 0.035
    return Scene(world, player, life, inventory, death, wall, drop, motion, slime(bgr))
