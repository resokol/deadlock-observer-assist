"""Capture the native minimap and optionally tint verified rails in the broadcast image."""

from functools import lru_cache
from pathlib import Path
import re
from threading import Lock
from time import monotonic

import cv2
import numpy as np

from .autocalibration import REFERENCE, locate_minimap
from .capture import validate_snapshot
from .profile import Rect
from .win32 import WindowsApi


# Midtown rail centers in the 215 × 230 calibrated HUD crop. These paths follow
# the two captured maps in assets/minimap-reference.png and tests/fixtures/second-minimap.png.
# Both teams can occupy a rail. The geometry never determines its owner.
_RAIL_PATHS = (
    [(113,33),(113,43),(111,47),(108,50),(98,54),(85,53),(79,53),(74,55),
     (69,59),(60,64),(55,68),(52,73),(48,81),(40,90),(37,94),(35,106),
     (34,111),(31,118),(30,129),(27,137),(28,141),(35,146),(40,149),
     (42,156),(44,164),(48,167),(58,171),(66,177),(71,180),(82,184),(89,191),(89,201)],
    [(117,34),(117,88),(111,89),(106,92),(104,96),(104,109),(105,117),
     (106,123),(106,141),(103,143),(99,145),(97,147),(93,151),(93,201)],
    [(121,33),(121,42),(123,47),(129,50),(140,55),(145,56),(151,60),(157,65),
     (163,68),(167,73),(170,79),(171,86),(175,92)],
    [(185,98),(183,106),(181,114),(177,122),(175,129),(174,137),(175,140),
     (171,144),(166,148),(164,151),(161,153),(159,157),(155,160),(151,163),
     (148,165),(145,166),(142,167),(137,171),(130,176),(124,178),(116,180),
     (108,180),(102,185),(98,189),(97,201)],
)
# Keep fixed map symbols clear, including the neutral center and the base crests.
_RAIL_SYMBOLS = (
    (117,31,8),(103,41,4),(132,41,4),(95,54,5),(139,54,5),(117,65,6),
    (53,72,8),(117,88,8),(167,72,8),(105,117,7),(93,151,9),(45,164,9),
    (159,167,9),(93,171,5),(71,180,5),(115,180,5),(93,207,9),
)


@lru_cache(maxsize=12)
def _rail_stencil(width, height):
    mask = np.zeros((230, 215), np.uint8)
    for points in _RAIL_PATHS:
        cv2.polylines(mask, [np.array(points, np.int32)], False, 255, 3)
    for x, y, radius in _RAIL_SYMBOLS:
        cv2.circle(mask, (x, y), radius, 0, -1)
    return cv2.resize(mask, (width, height), interpolation=cv2.INTER_NEAREST) != 0


@lru_cache(maxsize=1)
def _reference_edges():
    reference = cv2.imread(str(REFERENCE))
    return _map_edges(reference) if reference is not None else None


def _broadcast_rails(image, colors):
    if (not isinstance(colors, (tuple, list)) or len(colors) != 2 or
            not all(isinstance(c, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', c) for c in colors)):
        return image
    height, width = image.shape[:2]
    if min(width, height) < 80 or abs((width / height) / (215 / 230) - 1) > .06:
        return image
    reference = _reference_edges()
    if reference is None:
        return image
    edges = cv2.dilate(_map_edges(image).astype(np.uint8), np.ones((3, 3), np.uint8))
    if np.count_nonzero(edges & reference) < .75 * np.count_nonzero(reference):
        return image
    # Moving portraits share the rail palette. Mask round HUD symbols in the
    # calibrated coordinate system before testing any rail pixels.
    gray = cv2.cvtColor(cv2.resize(image, (215, 230), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    symbols = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, 1, 6, param1=55, param2=13, minRadius=4, maxRadius=9)
    clear = np.ones(gray.shape, np.uint8)
    if symbols is not None:
        for x, y, radius in np.rint(symbols[0]).astype(int):
            cv2.circle(clear, (x, y), radius + 2, 0, -1)
    stencil = _rail_stencil(width, height) & (cv2.resize(clear, (width, height), interpolation=cv2.INTER_NEAREST) != 0)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    hue, saturation, brightness = cv2.split(hsv)
    scale = width / 215
    # Rails form narrow, bright ridges on dark terrain. Exclude flat fills, wide
    # patches and noisy portrait edges, even when their hue is the same as a team.
    kernel_size = max(3, 2 * round(2.5 * scale) + 1)
    peak = cv2.morphologyEx(brightness, cv2.MORPH_TOPHAT, np.ones((kernel_size, kernel_size), np.uint8))
    ridge = (peak >= 12) & (brightness >= 55) & (saturation >= 38)
    # A player POV may use differently colored lanes on the same side. Confirm
    # both native team colors at the base crests and reject additional lane hues.
    for x, y, low, high in ((117, 18, 104, 125), (93, 215, 14, 30)):
        cx, cy = round(x * width / 215), round(y * height / 230)
        r = max(1, round(3 * scale))
        patch = hsv[cy-r:cy+r+1, cx-r:cx+r+1]
        known = (patch[:, :, 0] >= low) & (patch[:, :, 0] <= high) & (patch[:, :, 1] >= 60)
        if known.mean() < .50:
            return image
    # All three outgoing rail stubs at each base must carry that base's color.
    # This rejects a POV with friendly blue/yellow/green lanes even if blue is
    # within the nominal spectator hue window on one of those rails.
    normalized = cv2.resize(hsv, (215, 230), interpolation=cv2.INTER_NEAREST)
    for xs, y0, y1, low, high in (((113, 117, 122), 35, 44, 104, 125),
                                   ((89, 93, 98), 193, 201, 14, 30)):
        for x in xs:
            patch = normalized[y0:y1, x-1:x+2]
            known = ((patch[:, :, 0] >= low) & (patch[:, :, 0] <= high) &
                     (patch[:, :, 1] >= 40) & (patch[:, :, 2] >= 55))
            if known.mean() < .38:
                return image
    foreign = (stencil & (brightness >= 85) & (saturation >= 90) &
               ~(((hue >= 9) & (hue <= 33)) | ((hue >= 99) & (hue <= 131))))
    for low, high in ((0, 8), (34, 98), (132, 179)):
        alternate = (foreign & (hue >= low) & (hue <= high)).astype(np.uint8)
        nearby = cv2.morphologyEx(alternate, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        _, _, regions, _ = cv2.connectedComponentsWithStats(nearby)
        if any(max(w, h) >= 8 * scale for x, y, w, h, area in regions[1:]):
            return image
    candidates = []
    for low, high in ((14, 30), (104, 125)):
        colored = (hue >= low) & (hue <= high) & ridge
        extent = max(3, 2 * round(3 * scale) + 1)
        density = cv2.blur(colored.astype(np.float32), (extent, extent))
        thick = cv2.dilate((density > .65).astype(np.uint8), np.ones((extent, extent), np.uint8))
        core = colored & stencil & (thick == 0)
        near = cv2.dilate(core.astype(np.uint8), np.ones((3, 3), np.uint8)) != 0
        edge = (hue >= low) & (hue <= high) & (saturation >= 28) & (brightness >= 45)
        candidates.append(near & stencil & edge & (thick == 0))
    support = candidates[0] | candidates[1]
    # Require separated stretches on this map. A different map, a portrait or a
    # single similarly colored object is insufficient evidence of compatible rails.
    bands = np.array_split(support, 4)
    if sum(np.count_nonzero(band) >= 8 * scale for band in bands) < 3:
        return image
    result = image.copy()
    for selected, color in zip(candidates, colors):
        target = np.frombuffer(bytes.fromhex(color[1:]), dtype=np.uint8)[::-1].astype(np.float32)
        result[selected] = np.clip(brightness[selected, None] * target / 225, 0, 255).astype(np.uint8)
    return result


def native_minimap(image, colors=None):
    """Return native pixels in the ordinary view, or a separately colored broadcast crop."""
    pixels = cv2.cvtColor(_broadcast_rails(image, colors), cv2.COLOR_BGR2BGRA)
    height, width = image.shape[:2]
    contour = np.zeros((height, width), dtype=np.uint8)
    cv2.ellipse(contour, (width // 2, round(height * .52)),
                (round(width * .49), round(height * .48)), 0, 0, 360, 255, -1, cv2.LINE_AA)
    pixels[:, :, 3] = contour
    pixels[contour == 0] = 0
    return pixels


def _png(image, colors=None):
    ok, encoded = cv2.imencode('.png', native_minimap(image, colors), [cv2.IMWRITE_PNG_COMPRESSION, 1])
    return encoded.tobytes() if ok else None


def minimap_preview(colors=None):
    example = cv2.imread(str(REFERENCE))
    return _png(example, colors) if example is not None else None


@lru_cache(maxsize=32)
def minimap_editor_preview(background=True, contour=False, numbers='off', colors=None):
    """Test-only composition using the existing native minimap reference.

    Terrain can be switched off while retaining representative bright map
    symbols. Numbered markers are demonstrative, not live player positions.
    """
    example=cv2.imread(str(REFERENCE))
    if example is None:return None
    pixels=native_minimap(example,colors)
    height,width=pixels.shape[:2]
    if not background:
        hsv=cv2.cvtColor(pixels[:,:,:3],cv2.COLOR_BGR2HSV)
        symbols=(hsv[:,:,1]>75)&(hsv[:,:,2]>100)
        pixels[:,:,3]=np.where(symbols,pixels[:,:,3],0).astype(np.uint8)
    elif contour:
        # Use the exact installed contour silhouette for the test background.
        svg=(Path(__file__).with_name('panorama')/'minimap_surface.svg').read_text(encoding='utf-8')
        path=re.search(r' d="([^"]+)"',svg)
        if path:
            points=np.array([(round(int(x)*width/1024),round(int(y)*height/1024))
                             for x,y in re.findall(r'(\d+),(\d+)',path[1])],dtype=np.int32)
            mask=np.zeros((height,width),np.uint8)
            cv2.fillPoly(mask,[points],255,cv2.LINE_AA)
            pixels[(mask>0)&(pixels[:,:,3]==0),:3]=(19,21,26)
            pixels[:,:,3]=mask
    if numbers in ('overlay','replace'):
        sample_positions=((47,112),(64,145),(88,163),(101,186),(133,167),(165,140),
                          (53,81),(89,58),(116,63),(145,75),(170,99),(113,107))
        palette=colors or ('#efad45','#94b8ff')
        for i,(x,y) in enumerate(sample_positions):
            x,y=round(x*width/215),round(y*height/230)
            if numbers=='overlay':x+=7;y+=7
            color=palette[i//6].lstrip('#')
            r,g,b=(int(color[n:n+2],16) for n in (0,2,4))
            radius=8 if numbers=='replace' else 6
            cv2.circle(pixels,(x,y),radius,(b,g,r,255),-1,cv2.LINE_AA)
            cv2.circle(pixels,(x,y),radius,(18,20,23,255),1,cv2.LINE_AA)
            label='1234567890-='[i];scale=.30
            (tw,th),_=cv2.getTextSize(label,cv2.FONT_HERSHEY_SIMPLEX,scale,1)
            cv2.putText(pixels,label,(x-tw//2,y+th//2),cv2.FONT_HERSHEY_SIMPLEX,scale,(18,20,23,255),1,cv2.LINE_AA)
    ok,encoded=cv2.imencode('.png',pixels,[cv2.IMWRITE_PNG_COMPRESSION,3])
    return encoded.tobytes() if ok else None


def _map_edges(image):
    gray = cv2.cvtColor(cv2.resize(image, (112, 112), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 24, 70) > 0
    y, x = np.ogrid[-1:1:112j, -1:1:112j]
    return edges & (x * x + y * y < .76)


class SpectatorMinimap:
    HOLD_SECONDS = 8.0

    def __init__(self, api=None):
        self.api = WindowsApi() if api is None else api
        self.lock = Lock()
        self.window = None
        self.roi = None
        self.reference_edges = None
        self.retry_at = 0
        self.next_frame = 0
        self.cached = None
        self.perspective = None
        self.colors = None
        self.last_verified = None
        self.last_verified_at = None
        self.last_roi = None

    def _forget(self):
        self.roi = self.cached = self.last_verified = self.last_roi = None
        self.last_verified_at = self.reference_edges = None
        self.retry_at = self.next_frame = 0

    def frame(self, match, perspective=None, colors=None, *, hold=False):
        with self.lock:
            return self._frame(match, perspective, colors, hold)

    def transition_frame(self, match, perspective=None, colors=None):
        """Only the last verified crop; never capture the cinematic as a map."""
        with self.lock:
            data = self._frame(match, perspective, colors, True, hold_only=True)
            if data is None or self.last_roi is None or self.window is None:
                return None
            game = self.window[3]
            roi = self.last_roi
            return data, ((roi.left-game.left)/game.width, (roi.top-game.top)/game.height,
                          roi.width/game.width, roi.height/game.height)

    def _retained(self, game, now, hold):
        if not hold or self.last_verified is None or self.last_verified_at is None or self.last_roi is None:
            return None
        if now-self.last_verified_at > self.HOLD_SECONDS:
            self.last_verified = self.last_verified_at = self.last_roi = None
            return None
        current = self.api.foreground_snapshot()
        if not validate_snapshot(game,current,self.last_roi,self.api.occluders(game.hwnd,set())).valid:
            self._forget()
            return None
        return self.last_verified

    def _frame(self, match, perspective, colors, hold=False, *, hold_only=False):
        from mss import mss
        from mss.exception import ScreenShotError

        game = self.api.foreground_snapshot()
        if not match or not game or game.title.casefold() != 'deadlock' or game.minimized or not game.visible:
            self.window = None
            self._forget()
            return None
        identity = (match, game.hwnd, game.pid, game.rect, game.dpi)
        now = monotonic()
        if self.window != identity:
            self.window = identity
            self._forget()
        if self.roi is not None and not validate_snapshot(game, game, self.roi,
                                                         self.api.occluders(game.hwnd, set())).valid:
            self._forget()
            return None
        # The observed-player label can disappear as the throne cinematic
        # starts. That is not a confirmed side change. An actual new POV or
        # any palette change invalidates the saved pixels immediately.
        if hold and perspective is None:
            perspective = self.perspective
        if perspective != self.perspective or colors != self.colors:
            self.colors = colors
            self.perspective = perspective
            self._forget()
        if hold_only:
            return self._retained(game,now,True)
        if now < self.next_frame:
            return self.cached if self.cached is not None else self._retained(game,now,hold)
        self.next_frame = now + .12
        try:
            with mss() as capture:
                if self.roi is None:
                    if now < self.retry_at:
                        return self._retained(game,now,hold)
                    self.retry_at = now + 2
                    size = min(game.rect.width, round(game.rect.height * .62))
                    search = Rect(game.rect.left + game.rect.width - size,
                                  game.rect.top + game.rect.height - size, size, size)
                    region = self._grab(capture, search)
                    relative, _ = locate_minimap(region)
                    self.roi = Rect(search.left + relative.left, search.top + relative.top,
                                    relative.width, relative.height)
                    image = region[relative.top:relative.top + relative.height, relative.left:relative.left + relative.width]
                    self.reference_edges = _map_edges(image)
                else:
                    image = self._grab(capture, self.roi)
                foreground = self.api.foreground_snapshot()
                if not validate_snapshot(game, foreground, self.roi, self.api.occluders(game.hwnd, set())).valid:
                    self._forget()
                    return None
                edges = cv2.dilate(_map_edges(image).astype(np.uint8), np.ones((3, 3), dtype=np.uint8)) > 0
                support = np.count_nonzero(self.reference_edges)
                if not support or np.count_nonzero(edges & self.reference_edges) < .45 * support:
                    self.roi = self.cached = None
                    return self._retained(game,now,hold)
                self.cached = _png(image, colors)
                self.last_verified, self.last_verified_at, self.last_roi = self.cached, now, self.roi
        except (ValueError, OSError, ScreenShotError, cv2.error):
            self.roi = self.cached = None
        return self.cached if self.cached is not None else self._retained(game,now,hold)

    @staticmethod
    def _grab(capture, rect):
        return np.asarray(capture.grab(dict(left=rect.left, top=rect.top, width=rect.width,
                                            height=rect.height)))[:, :, :3].copy()
