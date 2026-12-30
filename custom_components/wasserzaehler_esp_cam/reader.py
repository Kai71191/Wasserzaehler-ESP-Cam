"""Ablesen einer Sieben-Segment-Anzeige (Kamstrup MULTICAL 21) aus einem Foto.

Nur numpy und Pillow, kein Zugriff auf Home Assistant.

Die Lage aller Segmente ist als festes Modell hinterlegt. Eine Ausrichtung
(Verschiebung, Groesse, Drehung) bildet das Modell auf das Foto ab. Sie wird
einmal mit einem bekannten Zaehlerstand gesucht und danach bei jedem Foto nur
noch um wenige Pixel nachgefuehrt.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import io
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

REF_W = 640.0  # Breite des Fotos, an dem das Modell vermessen wurde
REF_H = 480.0
INTEGER_DIGITS = 5
DECIMAL_DIGITS = 3
DIGITS = INTEGER_DIGITS + DECIMAL_DIGITS
SHARP = (1.25, 1.2)  # Wirkung der Randpruefung auf die Guete
HALO_LINES = 12
HALO = 1.6  # Abstand der Randpruefung in Strichbreiten, kleine Ziffern
HALO_BIG = 1.15  # dasselbe fuer die grossen Ziffern
SEARCH_SCALES = (0.6, 0.67, 0.75, 0.84, 0.94, 1.05, 1.17, 1.31, 1.46, 1.63)
SEARCH_ANGLES = tuple(range(-24, 25, 4))
MIN_START_CONFIDENCE = 0.3  # so gut muss das Foto beim Ausrichten sein
CARRY_MARGIN = 10_000  # Liter; ab dann wird die naechste Stelle wieder gelesen

# Segmente a b c d e f g
PATTERNS = {
    0: (1, 1, 1, 1, 1, 1, 0),
    1: (0, 1, 1, 0, 0, 0, 0),
    2: (1, 1, 0, 1, 1, 0, 1),
    3: (1, 1, 1, 1, 0, 0, 1),
    4: (0, 1, 1, 0, 0, 1, 1),
    5: (1, 0, 1, 1, 0, 1, 1),
    6: (1, 0, 1, 1, 1, 1, 1),
    7: (1, 1, 1, 0, 0, 0, 0),
    8: (1, 1, 1, 1, 1, 1, 1),
    9: (1, 1, 1, 1, 0, 1, 1),
}
_PAT = np.array([PATTERNS[i] for i in range(10)], float)


class ReadError(Exception):
    """Das Foto liess sich nicht auswerten."""


@dataclass
class Alignment:
    """Abbildung vom Modell auf das Foto (Anteile, unabhaengig von der Aufloesung)."""

    dx: float = 0.0  # Verschiebung in Modellpixeln
    dy: float = 0.0
    scale: float = 1.0
    angle: float = 0.0  # Feindrehung in Grad
    quarter: int = 0  # grobe Drehung des Fotos in 90-Grad-Schritten
    # schraeger Blick der Kamera
    stretch: float = 0.0
    shear: float = 0.0
    tilt_x: float = 0.0
    tilt_y: float = 0.0

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Reading:
    """Ergebnis eines Fotos."""

    liters: int
    text: str
    confidence: float  # 0..1, schwaechstes Segment
    per_digit: list[float]
    alignment: Alignment
    skipped: int = 0  # nicht ausgewertete fuehrende Nullen


# --------------------------------------------------------------------------
# Modell der Anzeige (Pixel im Referenzfoto 640 x 480)
# --------------------------------------------------------------------------


def _digit(left, top, width, height, stroke, slant):
    """Mittellinien der sieben Segmente und Hintergrundpunkte einer Ziffer."""
    x0, x1 = left + stroke / 2, left + width - stroke / 2
    y0, y2 = top + stroke / 2, top + height - stroke / 2
    y1 = (y0 + y2) / 2
    i = stroke * 0.95  # Abstand zu den Ecken
    seg = [
        ((x0 + i, y0), (x1 - i, y0)),  # a
        ((x1, y0 + i), (x1, y1 - i)),  # b
        ((x1, y1 + i), (x1, y2 - i)),  # c
        ((x0 + i, y2), (x1 - i, y2)),  # d
        ((x0, y1 + i), (x0, y2 - i)),  # e
        ((x0, y0 + i), (x0, y1 - i)),  # f
        ((x0 + i, y1), (x1 - i, y1)),  # g
    ]
    xm = (x0 + x1) / 2
    w = (x1 - x0) * 0.18
    bg = [
        ((xm - w, (y0 + y1) / 2), (xm + w, (y0 + y1) / 2)),
        ((xm - w, (y1 + y2) / 2), (xm + w, (y1 + y2) / 2)),
    ]
    # Rand: hier darf nichts Dunkles sein, sonst sitzt die Ausrichtung daneben
    o = stroke * (HALO if stroke < 8 else HALO_BIG)
    far = o + stroke * 0.8
    halo = [
        ((x0 + i, y0 - o), (x1 - i, y0 - o)),
        ((x0 + i, y0 + o), (x1 - i, y0 + o)),
        ((x0 + i, y2 - o), (x1 - i, y2 - o)),
        ((x0 + i, y2 + o), (x1 - i, y2 + o)),
        ((x0 - o, y0 + i), (x0 - o, y1 - i)),
        ((x0 - o, y1 + i), (x0 - o, y2 - i)),
        ((x1 + o, y0 + i), (x1 + o, y1 - i)),
        ((x1 + o, y1 + i), (x1 + o, y2 - i)),
        # zweite Reihe fuer groessere Verschiebungen nach oben oder unten
        ((x0 + i, y0 - far), (x1 - i, y0 - far)),
        ((x0 + i, y0 + far), (x1 - i, y0 + far)),
        ((x0 + i, y2 - far), (x1 - i, y2 - far)),
        ((x0 + i, y2 + far), (x1 - i, y2 + far)),
    ]
    # direkte Nachbarn jedes Segments: liegt der Strich dort statt auf dem
    # Segment, ist die Anzeige verrutscht
    near = stroke * 0.95
    for (ax, ay), (bx, by) in seg:
        nx, ny = (0.0, near) if ay == by else (near, 0.0)
        halo.append(((ax - nx, ay - ny), (bx - nx, by - ny)))
        halo.append(((ax + nx, ay + ny), (bx + nx, by + ny)))

    # die Ziffern stehen leicht schraeg
    def lean(lines):
        return [tuple((x + slant * (y1 - y), y) for x, y in line) for line in lines]

    return lean(seg), lean(bg), lean(halo)


_LAYOUT = [
    _digit(-2.3 + 78.25 * n, 103.3, 60.3, 116.0, 10.8, 0.03) for n in range(INTEGER_DIGITS)
] + [_digit(386.0 + 42.5 * n, 103.8, 30.5, 57.0, 4.3, 0.06) for n in range(DECIMAL_DIGITS)]
_STROKES = [10.8] * INTEGER_DIGITS + [4.3] * DECIMAL_DIGITS
_CX, _CY = 252.0, 161.0  # Drehpunkt: Mitte der Anzeige


def _points(line, stroke, n=7):
    (ax, ay), (bx, by) = line
    t = np.linspace(0, 1, n)
    length = math.hypot(bx - ax, by - ay) or 1
    nx, ny = -(by - ay) / length, (bx - ax) / length
    out = [
        np.stack([ax + (bx - ax) * t + nx * o, ay + (by - ay) * t + ny * o], 1)
        for o in (-stroke * 0.2, 0.0, stroke * 0.2)
    ]
    return np.concatenate(out)


# Form: Ziffer x (7 Segmente + 2 Hintergrund + Rand) x Punkte x 2
_MODEL = np.array(
    [
        [_points(line, st) for line in (*seg, *bg, *halo)]
        for (seg, bg, halo), st in zip(_LAYOUT, _STROKES, strict=True)
    ]
)


def _transform(points, al: Alignment, shift=(0.0, 0.0)):
    a = math.radians(al.angle)
    c, s = math.cos(a) * al.scale, math.sin(a) * al.scale
    x, y = points[..., 0] - _CX, points[..., 1] - _CY
    w = 1.0 + (al.tilt_x * x + al.tilt_y * y) / 250.0
    x, y = (x * (1.0 + al.stretch) + al.shear * y) / w, y / w
    return (
        c * x - s * y + _CX + al.dx + shift[0],
        s * x + c * y + _CY + al.dy + shift[1],
    )


# --------------------------------------------------------------------------
# Foto vorbereiten
# --------------------------------------------------------------------------


def load(data: bytes) -> Image.Image:
    """Bilddaten in ein Bild mit der Breite des Referenzfotos umwandeln."""
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as err:
        raise ReadError("Bild unlesbar") from err
    return ImageOps.exif_transpose(img).convert("RGB")


def _orient(img: Image.Image, quarter: int) -> Image.Image:
    if quarter % 4:
        img = img.rotate(90 * (quarter % 4), expand=True)
    factor = REF_W / max(img.size)
    size = (max(1, round(img.width * factor)), max(1, round(img.height * factor)))
    return img.resize(size, Image.Resampling.BILINEAR)


def _darkness(img: Image.Image) -> np.ndarray:
    """Dunkelheit relativ zur Umgebung; gleicht den Lichtfleck des Blitzes aus."""
    r, g, b = img.split()
    gray = Image.blend(g, Image.blend(r, b, 0.5), 0.35)
    gray = gray.filter(ImageFilter.GaussianBlur(0.8))
    small = gray.resize((gray.width // 2, gray.height // 2), Image.Resampling.BILINEAR)
    # Schliessen (erst Maximum, dann Minimum) fuellt die Striche auf, ohne dass
    # der helle Rahmen neben dem Display auf die letzte Ziffer abfaerbt
    light = small.filter(ImageFilter.MaxFilter(17)).filter(ImageFilter.MinFilter(17))
    light = light.filter(ImageFilter.BoxBlur(3))
    light = light.resize(gray.size, Image.Resampling.BILINEAR)
    arr = np.asarray(gray, np.float32)
    ref = np.maximum(np.asarray(light, np.float32), 8.0)
    return np.clip(1.0 - arr / ref, 0.0, 1.0)


def _sample(dark: np.ndarray, x, y):
    """Werte an den Punkten; ausserhalb des Fotos NaN."""
    h, w = dark.shape
    ok = (x >= 0) & (y >= 0) & (x <= w - 1) & (y <= h - 1)
    x, y = np.clip(x, 0, w - 1.001), np.clip(y, 0, h - 1.001)
    xi, yi = x.astype(int), y.astype(int)
    fx, fy = x - xi, y - yi
    val = (dark[yi, xi] * (1 - fx) + dark[yi, xi + 1] * fx) * (1 - fy) + (
        dark[yi + 1, xi] * (1 - fx) + dark[yi + 1, xi + 1] * fx
    ) * fy
    return np.where(ok, val, np.nan)


def _patches(dark, al, shift=(0.0, 0.0)):
    """Mittlere Dunkelheit je Ziffer und Flaeche, NaN wenn kaum im Foto."""
    val = _sample(dark, *_transform(_MODEL, al, shift))
    seen = np.isfinite(val).mean(-1)
    mean = np.nansum(val, -1) / np.maximum(np.isfinite(val).sum(-1), 1)
    return np.where(seen >= 0.5, mean, np.nan)


def _levels(patch):
    """Segmente auf 0 (aus) bis 1 (an) bringen, dazu der dunkelste Rand je Ziffer."""
    out = np.full((DIGITS, 7), np.nan)
    edge = np.zeros((DIGITS, HALO_LINES + 7))
    contrast = 1.0
    for part in (slice(0, INTEGER_DIGITS), slice(INTEGER_DIGITS, DIGITS)):
        seg, bg, halo = patch[part, :7], patch[part, 7:9], patch[part, 9:]
        if not np.isfinite(bg).any() or np.isfinite(seg).sum() < 7:
            raise ReadError("Anzeige nicht im Bild")
        ok = np.isfinite(bg)
        low = np.where(ok, bg, 0).sum(1) / np.maximum(ok.sum(1), 1)
        low = np.where(ok.any(1), low, bg[ok].mean())[:, None]
        rel = seg - low
        good = np.sort(rel[np.isfinite(rel)])
        high = float(np.mean(good[-max(4, len(good) // 3) :]))
        contrast = min(contrast, high)
        out[part] = rel / max(high, 1e-3)
        halo = np.nan_to_num((halo - low) / max(high, 1e-3))
        edge[part, :HALO_LINES] = halo[:, :HALO_LINES]
        near = halo[:, HALO_LINES:].reshape(len(halo), 7, 2).max(-1)
        edge[part, HALO_LINES:] = near - np.nan_to_num(out[part], nan=1.0)
    return np.clip(out, 0.0, 1.0), np.clip(edge, 0.0, 1.0), contrast


def _fit(levels):
    """Abweichung jeder Ziffer zu jedem Muster (Ziffer x 10)."""
    diff = np.abs(levels[:, None, :] - _PAT[None])
    ok = np.isfinite(diff)
    diff = np.where(ok, diff, 0.0)
    count = ok.sum(-1)
    # Ziffern ganz ausserhalb des Fotos zaehlen als halb falsch
    mean = np.where(count > 0, diff.sum(-1) / np.maximum(count, 1), 0.5)
    return mean, diff.max(-1)


def _quality(dark, al, shift=(0.0, 0.0), known=None, skip=0, hint=None):
    try:
        levels, edge, contrast = _levels(_patches(dark, al, shift))
    except ReadError:
        return -1.0
    mean, worst = _fit(levels)
    if known is not None:
        err = mean[np.arange(DIGITS), known]
    else:
        err = mean.min(1)
        if hint is not None:
            # Lagen bevorzugen, in denen die bisherigen Ziffern wieder passen
            err = np.minimum(mean[np.arange(DIGITS), hint], err + 0.15)
    if contrast <= 0:
        return -1.0
    score = float(1.0 - err[skip:].mean() * 2.0 - edge[skip:].mean())
    if known is not None:
        # beim Ausrichten zaehlt auch das schwaechste Segment jeder Ziffer,
        # und starke Verzerrungen muessen sich lohnen
        score -= 0.3 * float(worst[np.arange(DIGITS), known][skip:].mean())
        score -= 0.2 * (abs(al.stretch) + abs(al.shear))
        score -= 0.1 * (abs(al.tilt_x) + abs(al.tilt_y))
    return score * min(1.0, contrast / 0.2) if score > 0 else score


# --------------------------------------------------------------------------
# Ausrichtung
# --------------------------------------------------------------------------


def split_digits(liters: int) -> list[int]:
    text = f"{int(liters):0{DIGITS}d}"
    if liters < 0 or len(text) > DIGITS:
        raise ValueError("Zaehlerstand ausserhalb der Anzeige")
    return [int(c) for c in text]


def format_liters(liters: int) -> str:
    """Stand in m³ ohne fuehrende Nullen."""
    return f"{liters // 1000}.{liters % 1000:03d}"


def leading_zeros(last_liters: int | None) -> int:
    """Anzahl fuehrender Nullen, die sich noch nicht aendern koennen."""
    if last_liters is None:
        return 0
    soon = min(last_liters + CARRY_MARGIN, 10**DIGITS - 1)
    text = f"{soon:0{DIGITS}d}"
    return min(len(text) - len(text.lstrip("0")), INTEGER_DIGITS - 1)


def _refine(dark, al: Alignment, known, steps, skip=0, warp=False) -> tuple[float, Alignment]:
    best = _quality(dark, al, known=known, skip=skip)
    for d_shift, d_scale, d_angle in steps:
        improved = True
        while improved:
            improved = False
            moves = [("dx", d_shift), ("dy", d_shift), ("scale", d_scale), ("angle", d_angle)]
            if warp:
                moves += [
                    ("stretch", d_scale),
                    ("shear", d_scale),
                    ("tilt_x", d_scale * 2),
                    ("tilt_y", d_scale * 2),
                ]
            for field, delta in moves:
                for sign in (-1, 1):
                    cand = Alignment(**al.as_dict())
                    setattr(cand, field, getattr(cand, field) + sign * delta)
                    q = _quality(dark, cand, known=known, skip=skip)
                    if q > best + 1e-5:
                        best, al, improved = q, cand, True
    return best, al


_STEPS = ((4, 0.02, 1.0), (2, 0.01, 0.5), (1, 0.005, 0.25), (0.5, 0.002, 0.1))


def _template(known, scale, angle, reduce):
    """Gezeichnete Anzeige des bekannten Standes fuer die Grobsuche."""
    w, h = int(REF_W * 1.7 / reduce), int(REF_H * 1.7 / reduce)
    img = Image.new("L", (w, h), 128)
    draw = ImageDraw.Draw(img)
    # Dreh-/Bezugspunkt der Anzeige liegt in der Bildmitte
    al = Alignment(dx=w * reduce / 2 - _CX, dy=h * reduce / 2 - _CY, scale=scale, angle=angle)

    def pt(p):
        x, y = _transform(np.array(p, float), al)
        return (float(x) / reduce, float(y) / reduce)

    box = [(-12, 92), (520, 92), (520, 232), (-12, 232)]
    draw.polygon([pt(p) for p in box], fill=70)
    for (seg, *_), st, digit in zip(_LAYOUT, _STROKES, known, strict=True):
        for on, (a, b) in zip(PATTERNS[digit], seg, strict=True):
            if on:
                draw.line([pt(a), pt(b)], fill=255, width=max(1, round(st * scale / reduce)))
    t = np.asarray(img, np.float32) - 128.0
    pos, neg = t > 0, t < 0
    out = np.zeros_like(t)
    out[pos] = 1.0 / max(pos.sum(), 1)
    out[neg] = -1.0 / max(neg.sum(), 1)
    return out


def _polish(img, results, known, skip) -> tuple[float, Alignment]:
    """Beste Funde mit kleinen Zufallsschritten aus Nebenmaxima holen."""
    rng = np.random.default_rng(1)
    results = sorted(results, key=lambda r: -r[0])[:4]
    darks = {al.quarter: _darkness(_orient(img, al.quarter)) for _, al in results}
    best = results[0]
    for spread in (1.0, 0.5):
        cands = []
        for q, al in {id(r): r for r in (best, *results)}.values():
            dark = darks[al.quarter]
            cands.append((q, al))
            for _ in range(60):
                step = rng.normal(0, 1, 6) * spread
                cand = Alignment(
                    al.dx + float(step[0]) * 4,
                    al.dy + float(step[1]) * 4,
                    al.scale * (1 + float(step[2]) * 0.02),
                    al.angle + float(step[3]) * 1.2,
                    al.quarter,
                    al.stretch,
                    al.shear,
                    al.tilt_x + float(step[4]) * 0.02,
                    al.tilt_y + float(step[5]) * 0.02,
                )
                cands.append((_quality(dark, cand, known=known, skip=skip), cand))
        cands.sort(key=lambda c: -c[0])
        for _, al in cands[:8]:
            found = _refine(darks[al.quarter], al, known, _STEPS[1:], skip, warp=True)
            best = max(best, found, key=lambda r: r[0])
    return best


def calibrate(data: bytes, liters: int) -> tuple[float, Alignment]:
    """Anzeige im Foto suchen. Der abgelesene Stand muss bekannt sein."""
    known = np.array(split_digits(liters))
    skip = leading_zeros(liters)
    img = load(data)
    reduce = 5
    results = []
    for quarter in range(4):
        dark = _darkness(_orient(img, quarter))
        h, w = dark.shape
        # gewohnte Lage zuerst direkt probieren
        if w > h:
            q, al = _refine(dark, Alignment(quarter=quarter), known, _STEPS, skip)
            results.append((q, al))
        ch, cw = h // reduce, w // reduce
        coarse = dark[: ch * reduce, : cw * reduce].reshape(ch, reduce, cw, reduce).mean((1, 3))
        cands = []
        shape = None
        for scale in SEARCH_SCALES:
            for angle in SEARCH_ANGLES:
                tpl = _template(known, scale, angle, reduce)
                if shape is None:
                    shape = (ch + tpl.shape[0], cw + tpl.shape[1])
                    f_img = np.fft.rfft2(coarse, shape)
                corr = np.fft.irfft2(f_img * np.conj(np.fft.rfft2(tpl, shape)), shape)
                iy, ix = np.unravel_index(int(corr.argmax()), corr.shape)
                peak = float(corr[iy, ix])
                iy = iy - shape[0] if iy >= ch else iy
                ix = ix - shape[1] if ix >= cw else ix
                mx = (ix + tpl.shape[1] / 2) * reduce
                my = (iy + tpl.shape[0] / 2) * reduce
                cands.append((peak, Alignment(float(mx - _CX), float(my - _CY), scale, angle, quarter)))
        cands.sort(key=lambda c: -c[0])
        for _, al in cands[:10]:
            results.append(_refine(dark, al, known, _STEPS, skip))
    q, al = _polish(img, results, known, skip)
    if q < 0.5:
        raise ReadError("Anzeige nicht gefunden")
    if read(data, al, liters).confidence < MIN_START_CONFIDENCE:
        raise ReadError("Anzeige zu undeutlich")
    return q, al


# --------------------------------------------------------------------------
# Lesen
# --------------------------------------------------------------------------


def read(data: bytes, al: Alignment, last_liters: int | None = None) -> Reading:
    """Zaehlerstand aus einem Foto lesen."""
    dark = _darkness(_orient(load(data), al.quarter))

    # fuehrende Nullen nicht auswerten, sie koennen das Ergebnis nur stoeren
    skip = leading_zeros(last_liters)
    hint = split_digits(last_liters) if last_liters is not None else None

    # kleine Verschiebungen der Kamera ausgleichen
    best = (-2.0, 0.0, 0.0)
    for dy in range(-8, 9, 2):
        for dx in range(-8, 9, 2):
            q = _quality(dark, al, (dx, dy), skip=skip, hint=hint) - 0.005 * math.hypot(dx, dy)
            best = max(best, (q, float(dx), float(dy)))
    _, sx, sy = best
    for dy in (-1.5, -1, -0.5, 0, 0.5, 1, 1.5):
        for dx in (-1.5, -1, -0.5, 0, 0.5, 1, 1.5):
            x, y = sx + dx, sy + dy
            q = _quality(dark, al, (x, y), skip=skip, hint=hint) - 0.005 * math.hypot(x, y)
            best = max(best, (q, x, y))
    used = replace(al, dx=al.dx + float(best[1]), dy=al.dy + float(best[2]))

    levels, edge, contrast = _levels(_patches(dark, used))
    if contrast < 0.08:
        raise ReadError("Anzeige nicht erkennbar")
    _, worst = _fit(levels)

    digits, conf = [0] * skip, []
    for n in range(skip, DIGITS):
        order = np.argsort(worst[n])
        pick = int(order[0])
        # Ziffer ragt aus dem Bild: mehrere Muster passen gleich gut
        same = [int(d) for d in order if worst[n][d] - worst[n][pick] < 0.05]
        if len(same) > 1 and hint is not None and hint[n] in same:
            pick, rest = hint[n], [d for d in range(10) if d not in same] or [pick]
        else:
            rest = [d for d in range(10) if d != pick]
        margin = float(min(worst[n][d] for d in rest) - worst[n][pick])
        clean = 1.2 - 2.0 * float(worst[n][pick])
        sharp = SHARP[0] - SHARP[1] * float(edge[n].max())
        digits.append(pick)
        conf.append(round(max(0.0, min(1.0, margin, clean, sharp)), 3))
    liters = int("".join(map(str, digits)))
    return Reading(liters, format_liters(liters), min(conf), conf, used, skip)


def draw_overlay(data: bytes, al: Alignment, reading: Reading | None, note: str) -> bytes:
    """Kontrollbild mit eingezeichneten Segmenten."""
    img = _orient(load(data), al.quarter)
    draw = ImageDraw.Draw(img)
    use = reading.alignment if reading else al
    digits = split_digits(reading.liters) if reading else None
    for n, (seg, *_) in enumerate(_LAYOUT):
        if reading and n < reading.skipped:
            continue
        for s, line in enumerate(seg):
            pts = [tuple(float(v) for v in _transform(np.array(p, float), use)) for p in line]
            on = digits is not None and PATTERNS[digits[n]][s]
            draw.line(pts, fill=(0, 220, 90) if on else (60, 130, 255), width=2)
    draw.rectangle((0, img.height - 22, img.width, img.height), fill=(0, 0, 0))
    draw.text((6, img.height - 18), note.encode("ascii", "replace").decode(), fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()
