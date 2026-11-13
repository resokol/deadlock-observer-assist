from dataclasses import dataclass
import cv2
import numpy as np


@dataclass(frozen=True)
class Detection:
    team: int
    x: float
    y: float
    confidence: float = 1.0


def detect(frame, profile):
    """Detect calibrated coloured marker components, not hero identities.

    Overlarge merged components are deliberately discarded. This detector needs
    validation against the actual HUD and cannot infer occluded heroes.
    """
    h, w = frame.shape[:2]
    if (w, h) != (profile.roi.width, profile.roi.height) or frame.ndim != 3:
        return []
    hsv = cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2HSV)
    hue = hsv[:, :, 0].astype(np.int16)
    detections = []
    for t in profile.teams:
        delta = np.abs(hue - t.hue)
        distance = np.minimum(delta, 180 - delta)
        mask = ((distance <= t.tolerance) & (hsv[:, :, 1] >= t.saturation_min)
                & (hsv[:, :, 2] >= t.value_min)).astype(np.uint8) * 255
        for x, y, rw, rh in profile.exclusions:
            mask[int(y*h):int(np.ceil((y+rh)*h)), int(x*w):int(np.ceil((x+rw)*w))] = 0
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        count, _, stats, centers = cv2.connectedComponentsWithStats(mask)
        for i in range(1, count):
            _, _, cw, ch, area = stats[i]
            if not (t.min_area <= area <= t.max_area and t.min_size <= cw <= t.max_size
                    and t.min_size <= ch <= t.max_size and .4 <= cw/ch <= 2.5):
                continue
            x, y = centers[i]
            detections.append(Detection(t.team, float(x/w), float(y/h)))
    # Overlapping colour ranges must not manufacture opposing heroes at one point.
    return [d for d in detections if not any(
        o.team != d.team and ((o.x-d.x)*w)**2 + ((o.y-d.y)*h)**2 < 36
        for o in detections)]
