"""Resize only a preview copy; retain the original frame for storage.

The overlay is drawn on the preview copy only: a translucent status panel, a metrics chip,
a key-hint bar and corner-bracket face boxes. Shapes use OpenCV; text is drawn once per frame
with the macOS system font via Pillow, falling back to OpenCV Hershey text if either is missing.
"""
from functools import lru_cache
import cv2
import numpy as np

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # Pillow is optional; the overlay still works without it.
    Image = None

AA = cv2.LINE_AA
WHITE, SOFT, MUTED, INK = (245, 245, 245), (215, 215, 215), (160, 160, 160), (25, 25, 25)
PANEL, KEYCAP = (28, 24, 22), (78, 72, 68)
ACCENT = (120, 220, 100)
PAD = 16
SYSTEM_FONT = '/System/Library/Fonts/SFNS.ttf'
# style: (point size, variable-font weight, Hershey scale, Hershey thickness)
STYLES = {'title': (21, b'Semibold', .66, 2), 'body': (16, b'Regular', .5, 1), 'meta': (14, b'Medium', .45, 1),
          'label': (15, b'Semibold', .5, 1), 'key': (13, b'Semibold', .45, 1)}


@lru_cache(maxsize=None)
def _font(style):
    if Image is None:
        return None
    size, weight = STYLES[style][:2]
    try:
        font = ImageFont.truetype(SYSTEM_FONT, size)
        try:
            font.set_variation_by_name(weight)
        except (OSError, ValueError):
            pass
        return font
    except OSError:
        return None


def _size(text, style):
    """(width, cap height) in pixels."""
    font = _font(style)
    if font:
        cap = font.getbbox('H', anchor='ls')
        return int(font.getlength(text)), cap[3] - cap[1]
    _, _, scale, thick = STYLES[style]
    return cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick)[0]


def _flush(img, ops):
    """Draw queued (text, (x, baseline_y), style, bgr) in one pass."""
    if ops and _font('body'):
        canvas = Image.fromarray(img)
        draw = ImageDraw.Draw(canvas)
        for text, org, style, color in ops:  # colors stay BGR: the array is passed through unchanged
            draw.text(org, text, font=_font(style), fill=color, anchor='ls')
        img[:] = np.asarray(canvas)
        return
    for text, org, style, color in ops:
        _, _, scale, thick = STYLES[style]
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, AA)


def _rounded(img, p1, p2, color, r):
    (x1, y1), (x2, y2) = p1, p2
    r = max(0, min(r, (x2 - x1) // 2, (y2 - y1) // 2))
    cv2.rectangle(img, (x1 + r, y1), (x2 - r, y2), color, -1)
    cv2.rectangle(img, (x1, y1 + r), (x2, y2 - r), color, -1)
    for c in ((x1 + r, y1 + r), (x2 - r, y1 + r), (x1 + r, y2 - r), (x2 - r, y2 - r)):
        cv2.circle(img, c, r, color, -1, AA)


def _glass(img, p1, p2, color=PANEL, alpha=.78, r=12):
    """Blend a rounded rectangle into img in place."""
    x1, y1 = max(p1[0], 0), max(p1[1], 0)
    x2, y2 = min(p2[0], img.shape[1]), min(p2[1], img.shape[0])
    if x2 - x1 < 2 or y2 - y1 < 2:
        return
    roi = img[y1:y2, x1:x2]
    mask = np.zeros(roi.shape[:2], np.uint8)
    _rounded(mask, (0, 0), (x2 - x1 - 1, y2 - y1 - 1), 255, r)
    a = (mask.astype(np.float32) * (alpha / 255))[..., None]
    roi[:] = (roi * (1 - a) + np.array(color, np.float32) * a).astype(np.uint8)


def _keys(line):
    """Split 'SPACE identify  C confirm | Q quit' into (key, label) pairs; None if not a key line."""
    tokens = [t.strip() for t in line.replace('|', '  ').split('  ') if t.strip()]
    pairs = []
    for t in tokens:
        key, _, label = t.partition(' ')
        if not (key.isupper() and len(key) <= 5):
            return None
        pairs.append((key, label))
    return pairs or None


def _panel(img, ops, lines, accent):
    if not lines:
        return
    rows = [('title', WHITE, 34)] + [('body', SOFT, 26)] * (len(lines) - 1)
    width = max(_size(t, s)[0] for t, (s, _, _) in zip(lines, rows))
    height = sum(step for *_, step in rows)
    x, y = PAD, PAD
    _glass(img, (x, y), (x + width + 2 * PAD + 6, y + height + PAD), r=14)
    _rounded(img, (x + 8, y + 12), (x + 11, y + height + PAD - 12), accent, 2)
    cy = y + 6
    for text, (style, color, step) in zip(lines, rows):
        cy += step
        ops.append((text, (x + PAD + 6, cy - 8), style, color))


def _chip(img, ops, text):
    w, h = _size(text, 'meta')
    x2 = img.shape[1] - PAD
    _glass(img, (x2 - w - 24, PAD), (x2, PAD + h + 18), r=(h + 18) // 2)
    ops.append((text, (x2 - w - 12, PAD + h + 9), 'meta', SOFT))


def _keybar(img, ops, pairs):
    gap, cap_pad = 18, 8
    items = [(k, l, _size(k, 'key')[0] + 2 * cap_pad, _size(l, 'meta')[0]) for k, l in pairs]
    total = sum(kw + (lw + 8 if l else 0) for _, l, kw, lw in items) + gap * (len(items) - 1)
    x = (img.shape[1] - total) // 2
    y2 = img.shape[0] - PAD
    _glass(img, (x - PAD, y2 - 44), (x + total + PAD, y2), r=22)
    for key, label, kw, lw in items:
        _rounded(img, (x, y2 - 34), (x + kw, y2 - 10), KEYCAP, 6)
        ops.append((key, (x + cap_pad, y2 - 17), 'key', WHITE))
        x += kw
        if label:
            ops.append((label, (x + 8, y2 - 17), 'meta', MUTED))
            x += lw + 8
        x += gap


def _face(img, ops, x, y, w, h, color, label):
    t, n = 2, max(10, int(min(w, h) * .22))
    for (cx, cy), (dx, dy) in (((x, y), (1, 1)), ((x + w, y), (-1, 1)), ((x, y + h), (1, -1)), ((x + w, y + h), (-1, -1))):
        cv2.line(img, (cx, cy), (cx + dx * n, cy), color, t, AA)
        cv2.line(img, (cx, cy), (cx, cy + dy * n), color, t, AA)
    if label:
        lw, lh = _size(label, 'label')
        top = y - lh - 22 if y - lh - 22 > 0 else y + 6
        _glass(img, (x, top), (x + lw + 22, top + lh + 16), color, .9, r=(lh + 16) // 2)
        ops.append((label, (x + 11, top + lh + 8), 'label', INK))


def show(frame, text, title='Dataset collection', boxes=(), accent=ACCENT):
    """Display a resized copy. First text line is a metrics chip; a trailing key-hint line becomes a key bar.

    boxes: (x, y, w, h, bgr_color, label) in original-frame pixels.
    """
    h, w = frame.shape[:2]
    scale = min(1280 / w, 720 / h, 1)
    preview = cv2.resize(frame, (int(w * scale), int(h * scale)))
    ops = []
    for bx, by, bw, bh, color, label in boxes:
        _face(preview, ops, int(bx * scale), int(by * scale), int(bw * scale), int(bh * scale), color, label)
    lines = [line for line in text.split('\n') if line.strip()]
    pairs = _keys(lines[-1]) if len(lines) > 1 else None
    if pairs:
        lines = lines[:-1]
    if len(lines) > 1:
        _chip(preview, ops, lines[0])
        lines = lines[1:]
    _panel(preview, ops, lines, accent)
    if pairs:
        _keybar(preview, ops, pairs)
    _flush(preview, ops)
    cv2.imshow(title, preview)
    key = cv2.waitKey(1) & 255
    if cv2.getWindowProperty(title, cv2.WND_PROP_VISIBLE) < 1:
        return ord('q')
    return key
