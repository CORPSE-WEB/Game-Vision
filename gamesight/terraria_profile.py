"""Optional classic-UI calibration. This module has no access to the input device."""

import cv2
import numpy as np

from .visual_rules import Scene, blobs

NAME = "terraria"
APPLICATIONS = ("terraria.bin.x86_64", "terraria.exe", "terraria")
# Conservative reach for the short starting weapon. Override for other loadouts.
DEFAULTS = {"route": "right", "navigation": "horizontal", "attack_range": 6}
# The final partially filled heart can pulse across the color threshold
# every ~0.9 s. Require a sustained increase before rearming a loss.
HEALTH_RISE_SECONDS = 1.05


def row_size(points):
    return max(
        (sum(abs(y - v) < max(2, size * 0.4) for v, _ in points) for y, size in points),
        default=0,
    )


def compact_hud(bgr):
    """A square map frame and filled heart cells survive a covered toolbar.
    Calibrate cell pitch from map size, independently of the capture width.
    """
    h, w = bgr.shape[:2]
    b, g, r = cv2.split(bgr[: h * 2 // 5, w * 3 // 4 :])
    gold = ((cv2.subtract(r, b) > 40) & (r > 95) & (g > 65) & (r > g)).astype("uint8")
    cols = np.flatnonzero(gold.sum(0) > w * 0.048)
    rows = np.flatnonzero(gold.sum(1) > w * 0.058)
    if 2 <= len(cols) <= 12 and 2 <= len(rows) <= 14:
        x, right = int(cols[0]), int(cols[-1])
        y, base = int(rows[0]), int(rows[-1])
        side = right - x + 1
        if not (
            w * 0.065 < side < w * 0.225
            and abs(side - (base - y + 1)) < side * 0.09
            and h * 0.017 < y < h * 0.16
            and min(
                gold[y : base + 1, x].sum(),
                gold[y : base + 1, right].sum(),
                gold[y, x : right + 1].sum(),
                gold[base, x : right + 1].sum(),
            )
            > side * 0.58
        ):
            return None, 0
        pitch = side / 10
        row = cv2.subtract(r, g)[
            max(0, round(y - 0.33 * side)) : round(y - 0.15 * side), x : x + side
        ]
        if row.size == 0:
            return None, 0
        count = 0
        for i in range(10):
            cell = row[:, round(i * pitch) : round((i + 1) * pitch)]
            if not (
                cell.max() > 110 and cv2.countNonZero((cell > 80).astype("uint8")) >= 2
            ):
                break
            count += 1
        return count, side
    return None, 0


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
    cells, side = compact_hud(bgr)
    if side and side < w * 0.14:
        # Compact inventory rows end well above 12% of a tall window.
        # Check the right accessory column and lower left rows as well.
        panel = hsv[:, : w // 4]
        blue_cells = cv2.inRange(panel, (98, 45, 24), (135, 240, 244))
        inv_slots = [
            p[1]
            for (_, _, bw, bh, _), p in blobs(blue_cells, 10, w * w * 0.005)
            if 0.68 < bw / bh < 1.55
            and side * 0.13 < bw < side * 0.26
            and p[1] > 0.34 * side
        ]
        inventory |= len(inv_slots) >= 9
        # Map and hearts remain visible in the settings dialog.
        center = cv2.cvtColor(
            bgr[int(0.4 * h) : int(0.6 * h), w // 3 : 2 * w // 3], cv2.COLOR_BGR2HSV
        )
        dialog = cv2.inRange(center, (114, 95, 42), (142, 235, 189))
        inventory |= bool(dialog.size and cv2.countNonZero(dialog) > 0.42 * dialog.size)
        count = cells
        return count or None, True, bool(inventory)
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


def slope(bgr):
    """Compare light-to-dark surface depth ahead with the supported feet."""
    h, w = bgr.shape[:2]
    g = cv2.cvtColor(
        bgr[h * 42 // 100 : h * 77 // 100, w // 4 : w * 3 // 4],
        cv2.COLOR_BGR2GRAY,
    )
    # Follow the last lit pixel per column. Tree trunks and night sky
    # above the surface must not change the inferred height of the floor.
    light = g[::-1] > 6
    col = np.where(light.any(0), len(g) - light.argmax(0), 0)
    mid = len(col) // 2
    foot = np.median(col[mid - w // 60 : mid + w // 60])
    if not h * 0.07 < foot < h * 0.15:
        return ""
    for label, ray in (("right", col[mid:]), ("left", col[:mid][::-1])):
        near = np.median(ray[w // 30 : w // 16])
        far = np.median(ray[w // 10 : w // 7])
        if (
            near > foot + h * 0.012
            and far > near + h * 0.032
            and far > foot + h * 0.071
        ):
            # Keep the veto for missing floor, gaps and deep falls. A shallow
            # basin needs a rising bank. A gradual descent instead requires
            # continuity even between adjacent columns, before smoothing.
            samples = ray[: 12 * max(1, w // 50)]
            if len(samples) < 12:
                return label
            depths = np.median(samples.reshape(12, -1), axis=1)
            steps = np.diff(depths)
            basin = (
                depths.argmax() < 9 and np.max(depths[-2:]) < depths.max() - h * 0.028
            )
            gradual = (
                np.max(samples) - foot < h * 0.13
                and np.min(steps) > -h * 0.012
                and np.max(steps) < h * 0.032
                and np.max(np.abs(np.diff(samples))) < h * 0.035
            )
            if (
                np.all(samples > 0)
                and np.max(samples) < len(g) - 2
                and depths.max() - foot < h * 0.145
                and np.max(np.abs(steps)) < h * 0.046
                and (basin or gradual)
            ):
                continue
            return label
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


def night_targets(bgr):
    """Compact, dim eye and walker candidates in the classic night palette.

    Require two co-located color structures. Darkness or motion on its own
    cannot authorize a strike. Sizes are relative to the calibrated view.
    """
    h, w = bgr.shape[:2]
    left, top = w // 3, h // 3
    roi = bgr[top : 2 * h // 3, left : 2 * w // 3]
    if cv2.mean(roi)[1] > 26:
        return []
    b, g, r = cv2.split(roi)
    # Color A marks a small head / eye. Color B is the neighboring body.
    eye = cv2.inRange(roi, (15, 15, 15), (26, 26, 26)) & (
        cv2.absdiff(b, r) <= 1
    ).astype("uint8")
    crimson = (cv2.subtract(r, g) > 5) & (cv2.subtract(r, b) > 5) & (r <= 30)
    hood = cv2.inRange(roi, (2, 4, 6), (2, 4, 6))
    coat = (g > 7) & (g < 18) & (r >= g) & (r < 19) & (cv2.subtract(g, b) >= 2)
    candidates = []
    scale = w / 640
    for marker, body, offset, support in ((eye, crimson, 0, 22), (hood, coat, 6, 43)):
        joined = cv2.dilate(marker, np.ones((5, 5), np.uint8))
        for (x, y, bw, bh, _), _ in blobs(joined, 18, 320):
            if (
                max(bw, bh) > 18 * scale
                or cv2.countNonZero(marker[y : y + bh, x : x + bw]) < 6 * scale**2
            ):
                continue
            u, v = int(x + bw / 2), int(y + bh / 2 + offset * scale)
            radius = max(4, round(8 * scale))
            if min(u, v, len(roi) - v, roi.shape[1] - u) < radius:
                continue
            area = body[v - radius : v + radius, u - radius : u + radius]
            if area.sum() < support * scale**2 or area.mean() > 0.60:
                continue
            point = ((u + left) * 100 / w, (v + top) * 100 / h)
            delta = (point[0] - 50) ** 2 + (point[1] - 50) ** 2
            if delta < 1.4**2:
                continue
            candidates.append(point)
    return candidates


def night_flier(bgr):
    """Candidate for dim crimson flying sprites, excluding hair and ground."""
    h, w = bgr.shape[:2]
    x0, y0 = w // 4, h // 3
    patch = bgr[y0 : h * 3 // 5, x0 : 3 * w // 4]
    b, g, r = cv2.split(patch)
    if cv2.mean(g)[0] > 26:
        return None
    mask = ((cv2.subtract(r, g) > 6) & (cv2.subtract(r, b) > 5) & (r < 46)).astype(
        np.uint8
    )
    targets = []
    for (x, y, bw, bh, area), (cx, cy) in blobs(
        mask, max(20, 0.000115 * w * h), 0.00054 * w * h
    ):
        u, v = x0 + cx, y0 + cy
        if (
            v > h * 0.525
            or abs(u - w / 2) < 0.02 * w
            and abs(v - h / 2) < 0.035 * h
            or not 0.014 * w < bw < 0.038 * w
            or not 0.008 * w < bh < 0.03 * w
            or not 0.72 < bw / bh < 3.1
            or area < 0.28 * bw * bh
        ):
            continue
        # Dark, outlined wing against sky with space above and below.
        body = patch[y : y + bh, x : x + bw][mask[y : y + bh, x : x + bw] > 0]
        if body[:, 2].mean() > 26 or body[:, 0].mean() < 2.5 or y < 4:
            continue
        around = patch[y - 4 : y + bh + 4, x : x + bw]
        if (
            len(around) < bh + 8
            or min(around[:3, :, 0].mean(), around[-3:, :, 0].mean()) < 5
        ):
            continue
        targets.append(
            ((u - w / 2) ** 2 + (v - h / 2) ** 2, (100 * u / w, 100 * v / h))
        )
    return min(targets)[1] if targets else None


def slime(bgr):
    # A green, compact sprite above a short red enemy health bar.
    h, w = bgr.shape[:2]
    y0, x0 = h // 4, w // 4
    roi = bgr[y0 : h * 3 // 4, x0 : w * 3 // 4]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    b, g, r = cv2.split(roi)
    # In low light a sprite can join the green ground mask. Separate
    # compact blue-green bodies before falling back to a health strip.
    tint = cv2.inRange(hsv, (64, 80, 28), (76, 216, 180))
    tint = cv2.morphologyEx(tint, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    for (x, y, bw, bh, area), (cx, cy) in blobs(
        tint, max(26, w * w * 0.00015), 0.0012 * w * h
    ):
        if (
            w * 0.013 < bw < w * 0.026
            and w * 0.011 < bh < w * 0.021
            and 0.95 < bw / bh < 1.72
            and area > bw * bh * 0.76
        ):
            body = roi[y : y + bh, x : x + bw][tint[y : y + bh, x : x + bw] > 0]
            if (
                body[:, 0].std() < 8
                and body[:, 2].std() < 8
                and body[:, 0].mean() > body[:, 2].mean() + 4
            ):
                return (100 * (x0 + cx) / w, 100 * (y0 + cy) / h)
    green = cv2.bitwise_or(
        cv2.inRange(hsv, (65, 100, 145), (84, 245, 255)),
        (
            (cv2.subtract(g, r) > 13) & (cv2.subtract(g, b) > 10) & (g > 22) & (b > 8)
        ).astype("uint8")
        * 255,
    )
    for (x, y, bw, bh, area), (cx, cy) in blobs(green, 20, 0.003 * w * h):
        if not (
            0.65 < bw / bh < 2 and area > bw * bh * 0.53 and 0.009 * w < bw < 0.06 * w
        ):
            continue
        body = roi[y : y + bh, x : x + bw][green[y : y + bh, x : x + bw] > 0]
        # Compact cap with a consistent tint. Reject foliage and terrain
        # even if red soil is visible underneath it.
        compact = (
            area >= w * w * 0.00015
            and 0.9 < bw / bh < 1.78
            and w * 0.013 < bw < w * 0.029
            and area > 0.66 * bw * bh
            and body[:, 0].mean() > body[:, 2].mean() + 4
            and body[:, 0].std() < 7
            and body[:, 2].std() < 8
        )
        if compact:
            return (100 * (x0 + cx) / w, 100 * (y0 + cy) / h)
        if body[:, 1].mean() < 115:
            continue
        below = hsv[
            y + bh : y + bh + int(0.05 * h), max(0, int(cx - bw)) : int(cx + bw)
        ]
        if below.size:
            red = cv2.inRange(below, (0, 125, 40), (10, 255, 230))
            # A compact moving green body with a horizontal red health strip.
            if any(
                rw >= max(4, bw * 0.6) and rw >= 3 * rh and covered >= 0.7 * rw * rh
                for (_, _, rw, rh, covered), _ in blobs(red, 4, bw * 6)
            ):
                return (100 * (x0 + cx) / w, 100 * (y0 + cy) / h)
    return None


def trunk(bgr, point):
    """Reject sprite-like patches on a continuous brown vertical surface."""
    h, w = bgr.shape[:2]
    u, v = round(w * point[0] / 100), round(h * point[1] / 100)
    radius = max(4, w // 38)
    margin = max(3, w // 45)
    span = min(v, h - v, max(margin + 3, w // 18))
    if span <= margin:
        return False
    b, g, r = cv2.split(bgr[v - span : v + span, max(0, u - radius) : u + radius])
    wood = (cv2.subtract(r, b) > 1) & (r >= g)
    # A small red body or a health strip alone cannot fill both bands.
    above = wood[: span - margin].mean(0) > 0.5
    below = wood[span + margin :].mean(0) > 0.5
    return bool(np.count_nonzero(above & below) >= max(3, w // 160))


def inspect(bgr, cap, previous):
    gray = cap.gray
    life, bar, inventory = hud(bgr)
    death = motion = False
    if bar and life is None:
        h, w = bgr.shape[:2]
        center = cv2.cvtColor(
            bgr[int(0.45 * h) : h // 2, int(0.415 * w) : int(0.585 * w)],
            cv2.COLOR_BGR2HSV,
        )
        # The death text spans the centre of the screen. Its hue
        # straddles the HSV wrap, especially with compressed frames.
        pink = cv2.bitwise_or(
            cv2.inRange(center, (156, 6, 125), (179, 200, 255)),
            cv2.inRange(center, (0, 6, 125), (11, 200, 255)),
        )
        death |= bool(
            cv2.countNonZero(pink) > pink.size * 0.022
            and (pink > 0).any(axis=0).mean() > 0.32
        )
    world = bool(
        life
        and bar
        and gray[25:39, 52:60].std() > 1.2
        and gray[22:55].std() > 1.8
        and np.ptp(gray[22:55]) >= 11
    )
    player = (50, 50)
    wall, drop = surface(bgr)
    if world and not drop:
        drop = slope(bgr)
    wall = wall or near_terrain(gray)
    if previous is not None:
        diff = cv2.absdiff(gray, previous.gray)
        near = np.count_nonzero(diff[23:40, 38:51] > 30) + np.count_nonzero(
            diff[23:40, 61:74] > 30
        )
        motion = 9 <= near < 100 and cap.changed < 0.035
    reason = (
        "death indicator"
        if death
        else (
            "inventory or menu"
            if inventory
            else (
                "health row missing"
                if not life
                else (
                    "hotbar obscured and map unavailable"
                    if not bar
                    else "insufficient world detail" if not world else ""
                )
            )
        )
    )
    targets = []
    if world and not inventory:
        targets = [p for p in night_targets(bgr) if not trunk(bgr, p)]
        if not targets:
            fallback = night_flier(bgr) or slime(bgr)
            if fallback and not trunk(bgr, fallback):
                targets.append(fallback)
        targets.sort(key=lambda p: (p[0] - 50) ** 2 + (p[1] - 50) ** 2)
    return Scene(
        world,
        player,
        life,
        inventory,
        death,
        wall,
        drop,
        motion,
        targets[0] if targets else None,
        reason,
        tuple(targets[1:8]),
    )
