"""Bounce Studio - satisfying bouncing-ball video maker (single file).

A ball trapped in hundreds of rings: every bounce shatters rings into sparks
and plays the next note of a song. Live preview, then render to MP4.

    pip install PyQt6 pygame-ce numpy mido      (+ ffmpeg on PATH)
    python bounce_studio.py
"""
from __future__ import annotations

import colorsys, json, math, os, random, shutil, subprocess, sys, tempfile, time, wave
from collections import deque
from dataclasses import asdict, dataclass, fields, replace
from functools import lru_cache
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

# ======================================================= first-run setup
REQUIREMENTS = {"PyQt6": "PyQt6", "pygame-ce": "pygame", "numpy": "numpy", "mido": "mido"}  # pip name -> module


def ensure_dependencies() -> None:
    """Install any missing libraries with pip the first time the app runs."""
    from importlib import metadata, util
    missing = []
    reqs = dict(REQUIREMENTS)
    if not shutil.which("ffmpeg"):
        reqs["imageio-ffmpeg"] = "imageio_ffmpeg"
    for dist, module in reqs.items():
        try:
            metadata.version(dist)
            if util.find_spec(module) is None:
                raise metadata.PackageNotFoundError(dist)
        except metadata.PackageNotFoundError:
            missing.append(dist)
    if not missing:
        return
    print(f"Bounce Studio: first-time setup, installing {', '.join(missing)} ...", flush=True)
    if util.find_spec("pip") is None:
        subprocess.call([sys.executable, "-m", "ensurepip", "--upgrade"])
    if "pygame-ce" in missing:  # the classic 'pygame' package clashes with pygame-ce
        subprocess.call([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "pygame"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", *missing]
    if subprocess.call(cmd) != 0 and subprocess.call(cmd + ["--user"]) != 0:
        sys.exit("Bounce Studio: could not install " + ", ".join(missing) +
                 ".\nTry manually:  " + sys.executable + " -m pip install " + " ".join(missing))
    import importlib
    importlib.invalidate_caches()
    print("Bounce Studio: setup complete.", flush=True)


ensure_dependencies()
import numpy as np
import pygame
from PyQt6.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QThread, QTimer, QUrl,
                          QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import (QColor, QDesktopServices, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen)
from PyQt6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QFileDialog, QFrame,
                             QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                             QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox,
                             QVBoxLayout, QWidget)

pygame.font.init()
SR = 44100
PHYS_HZ = 480

# =============================================================== settings
MELODIES = {  # public-domain tunes (MIDI note numbers)
    "Ode to Joy": [64, 64, 65, 67, 67, 65, 64, 62, 60, 60, 62, 64, 64, 62, 62, 64, 64, 65, 67, 67, 65, 64, 62,
                   60, 60, 62, 64, 62, 60, 60, 62, 62, 64, 60, 62, 64, 65, 64, 60, 62, 64, 65, 64, 62, 60, 62, 55],
    "Für Elise": [76, 75, 76, 75, 76, 71, 74, 72, 69, 60, 64, 69, 71, 64, 68, 71, 72, 64, 76, 75, 76, 75, 76, 71,
                  74, 72, 69, 60, 64, 69, 71, 64, 72, 71, 69],
    "Twinkle Twinkle": [60, 60, 67, 67, 69, 69, 67, 65, 65, 64, 64, 62, 62, 60, 67, 67, 65, 65, 64, 64, 62,
                        67, 67, 65, 65, 64, 64, 62],
    "Pentatonic Sparkle": [60, 62, 64, 67, 69, 72, 74, 76, 79, 81, 84, 81, 79, 76, 74, 72, 69, 67, 64, 62],
    "Major Scale Climb": [60, 62, 64, 65, 67, 69, 71, 72, 74, 76, 77, 79, 81, 83, 84],
}
INSTRUMENTS = ["Piano", "Bell", "Marimba", "Pluck", "Chiptune", "Sine"]
PALETTES = {
    "Rainbow": None,
    "Sunset": ["#ff3c6e", "#ff8a3d", "#ffd23f", "#ff5fa2", "#8a3ffc"],
    "Ocean": ["#00f5d4", "#00bbf9", "#3a86ff", "#5e60ce", "#48cae4"],
    "Neon": ["#ff00e5", "#00fff0", "#faff00", "#7b00ff", "#00ff6a"],
    "Candy": ["#ffadad", "#ffd6a5", "#fdffb6", "#caffbf", "#9bf6ff", "#a0c4ff", "#bdb2ff", "#ffc6ff"],
    "Fire": ["#ff0000", "#ff5a00", "#ff9a00", "#ffce00", "#ff3d00"],
    "Mono": ["#ffffff", "#4a4a4a"],
}
RESOLUTIONS = {"1080×1920 · Shorts / TikTok": (1080, 1920), "720×1280 · Fast": (720, 1280),
               "1080×1080 · Square": (1080, 1080), "1920×1080 · Landscape": (1920, 1080)}
QUALITY = {"Draft": (26, "veryfast"), "High": (18, "medium"), "Max": (14, "slow")}
DEFAULT_OUT = str(Path.home() / "Videos" / "Bounce Studio")


@dataclass
class Settings:
    mode: str = "Escape"
    ball_growth: float = 0.0          # % bigger per hit (all modes)
    gap_start: float = 60.0; gap_min: float = 10.0; gap_max: float = 90.0  # Gap Rings, degrees
    gap_shrink: float = 4.0; gap_expand: float = 300.0; ring_spin: float = 45.0  # degrees / second
    melody: str = "Ode to Joy"; midi_path: str = ""; melody_only: bool = False
    instrument: str = "Piano"; transpose: int = 0; note_length: float = 0.0
    reverb: float = 0.25; volume: float = 0.8
    title: str = "WILL THE BOUNCING BALL ESCAPE?"; title_size: int = 64
    show_counter: bool = True; counter_start: int = 500000
    palette: str = "Rainbow"; hue_cycles: float = 1.6; hue_offset: float = 0.0
    rings: int = 260; line_ratio: float = 0.6
    ball_color: str = "Cycle"; ball_radius: float = 14.0; trail_length: int = 14; glow: float = 0.9
    sparks_per_hit: int = 3500; flash: bool = True
    gravity: float = 2200.0; start_speed: float = 900.0; min_speed: float = 1100.0; max_speed: float = 3400.0
    jitter_deg: float = 7.0; rings_per_hit: float = 1.0; hit_growth: float = 1.075
    inner_radius: float = 200.0; camera_zoom: bool = True; seed: int = 1
    resolution: str = "1080×1920 · Shorts / TikTok"; fps: int = 60; quality: str = "High"
    end_hold: float = 1.2; max_seconds: float = 75.0; output_dir: str = DEFAULT_OUT


# =============================================================== colour
def _hex(c: str): return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def palette_color(name: str, t: float):
    cols = PALETTES.get(name)
    if not cols:
        r, g, b = colorsys.hsv_to_rgb(t % 1, 0.95, 1.0)
        return int(r * 255), int(g * 255), int(b * 255)
    x = (t % 1) * len(cols); i = int(x); f = x - i; f = f * f * (3 - 2 * f)
    a, b = _hex(cols[i]), _hex(cols[(i + 1) % len(cols)])
    return tuple(int(a[j] + (b[j] - a[j]) * f) for j in range(3))


# =============================================================== audio
def load_melody(st: Settings) -> list[tuple[list[int], float, float]]:
    """-> [(pitches, duration, velocity)] in play order."""
    if st.melody == "MIDI file" and st.midi_path:
        import mido
        t, active, notes = 0.0, {}, []
        for msg in mido.MidiFile(st.midi_path):
            t += msg.time
            if msg.type == "note_on" and msg.velocity > 0 and msg.channel != 9:
                active[(msg.channel, msg.note)] = (t, msg.velocity)
            elif msg.type in ("note_off", "note_on") and (msg.channel, msg.note) in active:
                s, v = active.pop((msg.channel, msg.note)); notes.append((s, max(t - s, 0.05), msg.note, v))
        notes.sort(); ev, i = [], 0
        while i < len(notes):
            grp = [n for n in notes[i:] if n[0] - notes[i][0] <= 0.03]; i += len(grp)
            grp.sort(key=lambda n: -n[2]); grp = grp[:1] if st.melody_only else grp[:4]
            ev.append(([n[2] for n in grp], max(n[1] for n in grp), max(n[3] for n in grp) / 127))
    else:
        ev = [([p], 0.4, 0.8) for p in MELODIES.get(st.melody, MELODIES["Ode to Joy"])]
    if not ev:
        raise ValueError("melody has no notes")
    return [([p + st.transpose for p in ps], d, v) for ps, d, v in ev]


@lru_cache(maxsize=512)
def synth_note(pitch: int, length: float, inst: str) -> np.ndarray:
    t = np.arange(int(SR * length)) / SR
    f = 440.0 * 2 ** ((pitch - 69) / 12); w = 2 * np.pi * f * t
    if inst == "Bell":
        y = np.sin(w) + .5 * np.sin(w * 2.76) * np.exp(-6 * t) + .25 * np.sin(w * 5.4) * np.exp(-10 * t); dec = 2.2
    elif inst == "Marimba":
        y = np.sin(w) + .35 * np.sin(w * 4) * np.exp(-25 * t) + .2 * np.sin(w * 9.9) * np.exp(-40 * t); dec = 7.0
    elif inst == "Pluck":
        y = sum(np.sin(w * h) * np.exp(-t * 4 * h) / h for h in range(1, 10) if f * h < SR / 2); dec = 4.0
    elif inst == "Chiptune":
        y = np.sign(np.sin(w)) * .35; dec = 3.0
    elif inst == "Sine":
        y = np.sin(w); dec = 3.5
    else:
        y = sum(np.sin(w * h * (1 + .0004 * h * h)) * np.exp(-t * 1.5 * h) / h ** 1.3
                for h in range(1, 8) if f * h < SR / 2); dec = 2.5
    env = np.minimum(t / .004, 1) * np.clip((length - t) / .03, 0, 1) * np.exp(-dec * t)
    return (y * env).astype(np.float32)


def note_len(st: Settings, dur: float) -> float:
    return round(st.note_length if st.note_length > 0 else float(np.clip(dur * 1.5, .25, 1.6)), 2)


def render_audio(hits, melody, total: float, path: str, st: Settings):
    out = np.zeros(int(SR * (total + 2)), np.float32)
    for i, t0 in enumerate(hits):
        ps, dur, vel = melody[i % len(melody)]
        s0 = int(t0 * SR)
        for p in ps:
            s = synth_note(p, note_len(st, dur), st.instrument) * (.35 + .65 * vel) / len(ps) ** .5
            e = min(s0 + len(s), len(out)); out[s0:e] += s[:e - s0]
    if st.reverb > 0:  # FFT convolution with a decaying noise tail
        ir_t = np.arange(int(SR * 1.6)) / SR
        ir = np.random.default_rng(0).normal(0, 1, len(ir_t)) * np.exp(-ir_t * 4.5)
        n = 1 << int(np.ceil(np.log2(len(out) + len(ir))))
        wet = np.fft.irfft(np.fft.rfft(out, n) * np.fft.rfft(ir, n), n)[:len(out)]
        wet *= (np.std(out) + 1e-9) / (np.std(wet) + 1e-9)
        out = out * (1 - .4 * st.reverb) + wet * st.reverb * .6
    out = out[:int(SR * total)]
    out = np.tanh(out / (np.max(np.abs(out)) or 1) * 1.4) * st.volume
    pcm = (out * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(np.repeat(pcm[:, None], 2, 1).tobytes())


# =============================================================== drawing helpers
@lru_cache(maxsize=64)
def get_font(size: int, italic: bool = False):
    return pygame.font.SysFont("arialblack,impact,arial", max(6, size), bold=True, italic=italic)


def outlined(f, text, thick):
    base, out = f.render(text, True, (255, 255, 255)), f.render(text, True, (0, 0, 0))
    s = pygame.Surface((base.get_width() + 2 * thick, base.get_height() + 2 * thick), pygame.SRCALPHA)
    for dx in range(-thick, thick + 1):
        for dy in range(-thick, thick + 1):
            if dx * dx + dy * dy <= thick * thick:
                s.blit(out, (dx + thick, dy + thick))
    s.blit(base, (thick, thick)); return s


class Particles:
    def __init__(self, cap=200_000):
        self.cap, self.g = cap, 220.0
        self.pos = np.zeros((0, 2), np.float32); self.vel = np.zeros((0, 2), np.float32)
        self.life = np.zeros(0, np.float32); self.ml = np.zeros(0, np.float32); self.col = np.zeros((0, 3), np.float32)

    def _apply(self, fn):
        for k in ("pos", "vel", "life", "ml", "col"):
            setattr(self, k, fn(k, getattr(self, k)))

    def spawn(self, pos, vel, life, col):
        new = dict(pos=pos, vel=vel, life=life, ml=life, col=col)
        self._apply(lambda k, a: np.concatenate([a, new[k].astype(np.float32)])[-self.cap:])

    def update(self, dt):
        if not len(self.life): return
        self.vel[:, 1] += self.g * dt; self.vel *= 1 - .5 * dt; self.pos += self.vel * dt; self.life -= dt
        keep = self.life > 0
        if not keep.all(): self._apply(lambda k, a: a[keep])

    def draw(self, surf, k, ox, oy, size):
        if not len(self.life): return
        w, h = surf.get_size()
        ix = (self.pos[:, 0] * k + ox).astype(np.int32); iy = (self.pos[:, 1] * k + oy).astype(np.int32)
        c = (self.col * (np.clip(self.life / self.ml, 0, 1) ** .7)[:, None]).astype(np.uint8)
        arr = pygame.surfarray.pixels3d(surf)
        for dx in range(size):
            for dy in range(size):
                x, y = ix + dx, iy + dy; m = (x >= 0) & (x < w) & (y >= 0) & (y < h)
                arr[x[m], y[m]] = np.maximum(arr[x[m], y[m]], c[m])
        del arr


# =============================================================== scenes (modes)
MODES = ["Escape", "Grow", "Gap Rings"]
DEFAULT_TITLES = {"Escape": "WILL THE BOUNCING BALL ESCAPE?", "Grow": "WILL THE BALL FILL THE CIRCLE?",
                  "Gap Rings": "CAN IT ESCAPE EVERY RING?"}
MODE_PRESETS = {  # applied (animated) when you switch modes in the GUI
    "Escape": dict(rings=260, inner_radius=200, ball_radius=14, ball_growth=0, gravity=2200, min_speed=1100,
                   start_speed=900, line_ratio=.6),
    "Grow": dict(ball_radius=12, ball_growth=8, gravity=2000, min_speed=1300, start_speed=800),
    "Gap Rings": dict(rings=10, inner_radius=110, ball_radius=10, ball_growth=0, gravity=1600, min_speed=1200,
                      start_speed=700, line_ratio=.3, gap_start=60, gap_min=10, gap_shrink=4),
}


def _angdiff(a, b): return (a - b + math.pi) % (2 * math.pi) - math.pi


class BaseScene:
    """Shared ball physics, sparks and drawing. World units: the canvas's short side is 1080.
    `px` = output pixels per world unit. `self.br` is the ball radius as seen on screen."""

    def __init__(self, st: Settings, W: float, H: float, px: float):
        self.st, self.W, self.H, self.px = st, W, H, px
        self.rng = np.random.default_rng(st.seed)
        self.cx, self.cy = W / 2, H * (.45 if H > W * 1.2 else .5)
        self.corner = max(math.hypot(x - self.cx, y - self.cy) for x in (0, W) for y in (0, H)) + 4
        self.fit = min(self.cx, W - self.cx, self.cy, H - self.cy) - 24
        self.br, self.z, self.zd = st.ball_radius, 1.0, 1.0
        a = math.radians(self.rng.uniform(200, 340))
        self.p = np.array([self.cx + self.rng.uniform(-40, 40), self.cy + self.rng.uniform(-40, 40)])
        self.v = np.array([math.cos(a), math.sin(a)]) * st.start_speed
        self.t, self.hits, self.flash, self.escaped_at, self.free = 0.0, [], 0.0, None, False
        self.ball_hue = self.rng.random(); self.last_ring_col = (255, 255, 255)
        self.sparks = Particles(); self.trail = deque(maxlen=max(1, st.trail_length)); self._glow_r = -1
        self.title = self._make_title()

    def pal(self, f): return palette_color(self.st.palette, self.st.hue_offset + f * self.st.hue_cycles)

    def _make_title(self):
        st, px = self.st, self.px
        if not st.title.strip(): return None
        f = get_font(int(st.title_size * px), True); lines, cur = [], ""
        for wd in st.title.split():
            if f.size((cur + " " + wd).strip())[0] <= self.W * px * .86 or not cur: cur = (cur + " " + wd).strip()
            else: lines.append(cur); cur = wd
        lines.append(cur)
        surfs = [outlined(f, ln, max(1, int(4 * px))) for ln in lines]
        s = pygame.Surface((int(self.W * px), sum(x.get_height() for x in surfs)), pygame.SRCALPHA); y = 0
        for x in surfs:
            s.blit(x, ((s.get_width() - x.get_width()) // 2, y)); y += x.get_height() - int(8 * px)
        return s

    # ------------------------------------------------ mode hooks
    def collide(self, dt): ...
    def update(self, dt): ...
    def status(self) -> str: return ""
    def counter(self): return len(self.hits)
    def progress(self) -> float: return 0.0
    def max_br(self) -> float: return self.fit * .5
    def draw_world(self, f): ...

    # ------------------------------------------------ physics
    def done(self):
        return self.t >= self.st.max_seconds or (self.escaped_at is not None and self.t - self.escaped_at >= self.st.end_hold)

    def step(self, frame_dt):
        end, dt = self.t + frame_dt, 1 / PHYS_HZ
        while self.t + dt <= end + 1e-9:
            self._sub(dt); self.t += dt
        self.t = end; self.sparks.g = 220 / self.z; self.sparks.update(frame_dt)
        self.flash = max(0.0, self.flash - frame_dt * 5); self.zd += (self.z - self.zd) * .3
        self.update(frame_dt); self.trail.append(tuple(self.p))

    def _sub(self, dt):
        k = 1 / self.z
        self.v[1] += self.st.gravity * k * dt; self.p += self.v * dt
        if not self.free:
            self.collide(dt)
        elif self.escaped_at is None:
            x, y = self.cx + (self.p[0] - self.cx) * self.z, self.cy + (self.p[1] - self.cy) * self.z
            if not (-self.br < x < self.W + self.br and -self.br < y < self.H + self.br): self.escaped_at = self.t

    def bounce(self, n) -> bool:
        """Reflect off a wall whose outward normal is n. False if already moving away."""
        st, k = self.st, 1 / self.z; vn = float(self.v @ n)
        if vn <= 0: return False
        self.v -= 2 * vn * n
        j = math.radians(self.rng.uniform(-st.jitter_deg, st.jitter_deg)); c, s = math.cos(j), math.sin(j)
        self.v = np.array([self.v[0] * c - self.v[1] * s, self.v[0] * s + self.v[1] * c])
        sp = math.hypot(*self.v); self.v *= min(max(sp, st.min_speed * k), st.max_speed * k) / sp
        return True

    def register_hit(self) -> bool:
        """Count a note (with a short cooldown so resting contact doesn't machine-gun) and grow the ball."""
        if self.hits and self.t - self.hits[-1] < .045: return False
        self.hits.append(self.t); self.ball_hue = (self.ball_hue + .07) % 1
        self.flash = 1.0 if self.st.flash else 0.0
        if self.st.ball_growth > 0: self.br = min(self.br * (1 + self.st.ball_growth / 100), self.max_br())
        return True

    def burst(self, pos, col, n, speed=320.0, normal=None):
        """Local spark burst at a point; with `normal` (wall's outward normal) it sprays back inward."""
        if n <= 0: return
        rng = self.rng
        th = (rng.uniform(0, 2 * math.pi, n) if normal is None
              else math.atan2(-normal[1], -normal[0]) + rng.uniform(-1.2, 1.2, n))
        vel = np.stack([np.cos(th), np.sin(th)], 1) * (rng.uniform(.2, 1, n) * speed / self.z)[:, None]
        self.sparks.spawn(np.repeat(np.array([pos], np.float32), n, 0) + rng.normal(0, 3, (n, 2)), vel,
                          rng.uniform(.4, 1.6, n), np.repeat(np.array([col], np.float32), n, 0))

    def ring_sparks(self, radius, col, n, jitter=3.0):
        """Shatter a full circle into sparks."""
        if n <= 0: return
        rng = self.rng; th = rng.uniform(0, 2 * math.pi, n); dirs = np.stack([np.cos(th), np.sin(th)], 1)
        pos = np.array([self.cx, self.cy]) + dirs * (radius + rng.uniform(-jitter, jitter, n))[:, None]
        vel = dirs * (rng.uniform(30, 420, n) / self.z * rng.choice([-.6, 1.], n, p=[.3, .7]))[:, None]
        vel += rng.normal(0, 60 / self.z, vel.shape)
        cols = col if np.ndim(col) == 2 else np.repeat(np.array([col], np.float32), n, 0)
        self.sparks.spawn(pos, vel, rng.uniform(.6, 2.4, n), cols)

    # ------------------------------------------------ drawing
    def scr(self, x, y):
        k = self.zd * self.px
        return self.cx * self.px + (x - self.cx) * k, self.cy * self.px + (y - self.cy) * k

    def ball_rgb(self):
        m = self.st.ball_color
        return (255, 255, 255) if m == "White" else self.last_ring_col if m == "Match ring" else palette_color(self.st.palette, self.ball_hue)

    def _glow_surface(self, R):
        if int(R) != self._glow_r:
            self._glow_r = int(R); g = max(2, int(R + max(6 * self.px, min(R * 4, 160 * self.px))))
            yy, xx = np.mgrid[0:2 * g, 0:2 * g]; d = np.hypot(xx - g, yy - g)
            v = (np.clip(1 - (d - R * .6) / max(1, g - R * .6), 0, 1) ** 2.2 * 255).astype(np.uint8)
            self._glow = pygame.Surface((2 * g, 2 * g)); pygame.surfarray.blit_array(self._glow, np.dstack([v] * 3))
        return self._glow

    def draw(self, f: pygame.Surface):
        st, px = self.st, self.px
        f.fill((0, 0, 0)); self.draw_world(f)
        k = self.zd * px; C = (self.cx * px, self.cy * px)
        self.sparks.draw(f, k, C[0] - self.cx * k, C[1] - self.cy * k, 2 if px >= .75 else 1)
        col, R = self.ball_rgb(), self.br * px
        pts = [self.scr(*p) for p in self.trail]
        for i in range(1, len(pts)):
            fr = i / len(pts); c = tuple(int(x * fr * .85) for x in col)
            wd = max(1, int(min(2 * R, 60 * px) * (.35 + .65 * fr)))
            pygame.draw.line(f, c, pts[i - 1], pts[i], wd); pygame.draw.circle(f, c, pts[i], wd / 2)
        bx, by = self.scr(*self.p)
        if st.glow > 0:
            g = self._glow_surface(R).copy()
            g.fill(tuple(min(255, int(c * st.glow)) for c in col), special_flags=pygame.BLEND_RGB_MULT)
            f.blit(g, g.get_rect(center=(bx, by)), special_flags=pygame.BLEND_RGB_ADD)
        rim = max(1.5, min(R * .28, 5 * px)); base = max(1e-6, st.ball_radius * px)
        pygame.draw.circle(f, (255, 255, 255), (bx, by), R); pygame.draw.circle(f, col, (bx, by), R - rim)
        core = (R - rim) * .62 * min(1, max(0, 1 - (R / base - 1) / 2))  # dark core fades out as the ball grows
        if core > .5: pygame.draw.circle(f, (10, 10, 10), (bx, by), core)
        if st.show_counter:
            inside = R > 34 * px
            fnt = get_font(int(min(max(30 * px, R * .45), 140 * px)) if inside else int(30 * px))
            t = outlined(fnt, str(self.counter()), max(1, int(2 * px)))
            f.blit(t, t.get_rect(center=(bx, by)) if inside else t.get_rect(midbottom=(bx, by - R - 6 * px)))
        if self.title: f.blit(self.title, (0, int(60 * px)))


class EscapeScene(BaseScene):
    """Hundreds of rings; each wall hit shatters the innermost ones. Camera zooms out as the hole grows."""

    def __init__(self, *a):
        super().__init__(*a); st = self.st
        self.spacing = (self.corner - st.inner_radius) / st.rings
        self.broken, self.per_hit, self.cavity = 0.0, st.rings_per_hit, st.inner_radius
        self.ring_cols = [self.pal(k / st.rings) for k in range(st.rings)]

    @property
    def remaining(self): return max(0, self.st.rings - int(self.broken))
    def status(self): return f"{self.remaining} rings left"
    def progress(self): return min(1.0, self.broken / self.st.rings)
    def max_br(self): return self.st.inner_radius * .8

    def counter(self):
        if self.st.counter_start <= 0: return self.remaining
        return int(round(self.st.counter_start * max(0.0, 1 - self.broken / self.st.rings)))

    def collide(self, dt):
        r = self.br / self.z; d = self.p - (self.cx, self.cy); dist = math.hypot(*d)
        if dist + r >= self.cavity and dist > 0:
            n = d / dist
            if self.bounce(n): self._hit(); r = self.br / self.z
            self.p = np.array([self.cx, self.cy]) + n * (self.cavity - r)

    def _hit(self):
        st = self.st; self.register_hit()
        b0 = int(self.broken); self.broken = min(st.rings, self.broken + self.per_hit); self.per_hit *= st.hit_growth
        b1 = int(self.broken); self.cavity = st.inner_radius + self.broken * self.spacing
        if st.camera_zoom:
            z0, self.z = self.z, min(1.0, self.fit / self.cavity); self.v *= z0 / self.z
        if b1 > b0:
            self.last_ring_col = self.ring_cols[b1 - 1]; ks = np.arange(b0, b1)
            radii = st.inner_radius + (ks + .5) * self.spacing
            cnt = np.maximum(1, (radii / radii.sum() * st.sparks_per_hit).astype(int))
            for kk, rr, cc in zip(ks, radii, cnt): self.ring_sparks(rr, self.ring_cols[kk], int(cc), self.spacing / 2)
        if self.broken >= st.rings: self.free = True

    def draw_world(self, f):
        st, px, k = self.st, self.px, self.zd * self.px; C = (self.cx * px, self.cy * px)
        if self.free: return
        w = max(1, round(self.spacing * st.line_ratio * k)); lim = self.corner * px + 4
        for i in range(int(self.broken), st.rings):
            r = (st.inner_radius + (i + .5) * self.spacing) * k
            if r > lim: break
            pygame.draw.aacircle(f, self.ring_cols[i], C, r, w)
        pygame.draw.circle(f, (0, 0, 0), C, self.cavity * k)
        if self.flash > 0:
            v = int(255 * self.flash); fw = max(1, int(4 * px))
            pygame.draw.circle(f, (v, v, v), C, self.cavity * k + fw / 2, fw)


class GrowScene(BaseScene):
    """One circle; the ball grows on every touch until it fills the circle."""

    def __init__(self, *a):
        super().__init__(*a); self.R = self.fit; self.finished = False

    def max_br(self): return self.R
    def counter(self): return f"{min(100, round(100 * self.br / self.R))}%"
    def status(self): return f"{min(100, round(100 * self.br / self.R))}% full"
    def progress(self): return min(1.0, (self.br - self.st.ball_radius) / max(1, self.R * .97 - self.st.ball_radius))

    def collide(self, dt):
        if self.finished:
            self.v[:] = 0; self.p = np.array([self.cx, self.cy]); return
        d = self.p - (self.cx, self.cy); dist = math.hypot(*d)
        if dist + self.br >= self.R and dist > 0:
            n = d / dist
            if self.bounce(n) and self.register_hit():
                col = self.pal(len(self.hits) * .02); self.last_ring_col = col
                self.burst((self.cx + n[0] * self.R, self.cy + n[1] * self.R), col, self.st.sparks_per_hit // 12, normal=n)
            self.p = np.array([self.cx, self.cy]) + n * max(0.0, self.R - self.br)
            if self.br >= self.R * .97:  # filled: final explosion
                self.finished = True; self.escaped_at = self.t; self.br = self.R
                self.ring_sparks(self.R, self.ball_rgb(), self.st.sparks_per_hit * 2, 8)

    def draw_world(self, f):
        px = self.px; C = (self.cx * px, self.cy * px); col = self.pal(len(self.hits) * .02)
        for w, m in ((22, .18), (12, .4), (5, 1.0)):  # soft glow then the bright line
            c = tuple(int(x * m) for x in col); pygame.draw.circle(f, c, C, (self.R + w / 2) * px, max(1, int(w * px)))
        if self.flash > 0:
            v = int(255 * self.flash); pygame.draw.circle(f, (v, v, v), C, (self.R + 2) * px, max(1, int(3 * px)))


class GapRingsScene(BaseScene):
    """Spinning rings with openings. The active ring's opening slowly shrinks; when the ball gets into it,
    it widens to let the ball through and the ring pops."""

    def __init__(self, *a):
        super().__init__(*a); st, rng = self.st, self.rng
        self.N = max(1, st.rings); outer = max(self.fit, st.inner_radius + 10)
        self.spacing = (outer - st.inner_radius) / max(1, self.N - 1) if self.N > 1 else 60.0
        self.radii = st.inner_radius + np.arange(self.N) * self.spacing
        self.angles = np.full(self.N, rng.uniform(0, 2 * math.pi))  # every opening lines up
        self.speeds = np.full(self.N, math.radians(st.ring_spin))   # and they all spin together
        self.gaps = np.full(self.N, math.radians(min(st.gap_min, st.gap_start)))  # waiting rings: small opening
        self.gaps[0] = math.radians(st.gap_start); self.flashes = np.zeros(self.N)
        self.cols = [self.pal(i / self.N) for i in range(self.N)]
        self.thick = float(np.clip(self.spacing * st.line_ratio, 3, 24))
        self.k, self.passing, self.pops, self.last_pop = 0, False, [], 0.0
        self.br = min(self.br, self.max_br())

    def max_br(self): return max(3.0, min(self.spacing * .42, self.radii[0] * .5))
    def counter(self): return self.N - self.k
    def status(self): return f"{self.N - self.k} rings left"
    def progress(self): return self.k / self.N

    def update(self, dt):
        self.flashes = np.maximum(0, self.flashes - dt * 5)
        self.pops = [p for p in self.pops if self.t - p[2] < .6]

    def collide(self, dt):
        st = self.st; self.angles += self.speeds * dt
        k = self.k; r = self.radii[k]; d = self.p - (self.cx, self.cy); dist = math.hypot(*d)
        if dist == 0: return
        lo, hi, shrink = math.radians(st.gap_min), math.radians(st.gap_max), math.radians(st.gap_shrink) * dt
        diff = _angdiff(math.atan2(d[1], d[0]), self.angles[k]); half = self.gaps[k] / 2
        age = self.t - self.last_pop
        if k and age < .5:  # a freshly active ring opens up from the small waiting size
            self.gaps[k] = lo + (math.radians(st.gap_start) - lo) * age / .5
        elif abs(diff) < half and dist > r - self.br * 2.5:  # ball is in the opening: it widens
            self.gaps[k] = min(hi, self.gaps[k] + math.radians(st.gap_expand) * dt)
        elif self.t - self.last_pop > 8:  # stuck too long: the opening slowly gives way again
            self.gaps[k] = min(hi, self.gaps[k] + shrink)
        else:  # otherwise it slowly closes
            self.gaps[k] = max(lo, self.gaps[k] - shrink)
        if self.passing:
            if dist - self.br > r: self._pop()
            elif dist + self.br < r: self.passing = False
            return
        if dist + self.br >= r:
            if abs(diff) + math.asin(min(1.0, self.br / dist)) < self.gaps[k] / 2:
                self.passing = True; return
            n = d / dist
            if self.bounce(n) and self.register_hit():
                self.flashes[k] = 1.0; self.last_ring_col = self.cols[k]
                self.burst((self.cx + n[0] * r, self.cy + n[1] * r), self.cols[k], self.st.sparks_per_hit // 14, normal=n)
            self.p = np.array([self.cx, self.cy]) + n * (r - self.br)

    def _pop(self):
        k = self.k; self.register_hit(); self.last_ring_col = self.cols[k]
        self.ring_sparks(self.radii[k], self.cols[k], max(200, self.st.sparks_per_hit // 3), self.thick / 2)
        self.pops.append((self.radii[k], self.cols[k], self.t)); self.k += 1; self.passing = False; self.last_pop = self.t
        if self.k >= self.N: self.free = True
        else: self.br = min(self.br, self.max_br())

    def _arc(self, f, col, r, a0, span, w):
        """Thick anti-aliased arc from angle a0 over `span` radians, with round caps."""
        px = self.px; C = np.array([self.cx * px, self.cy * px]); R, W = r * px, w * px
        n = max(8, int(span * R / 3)); th = a0 + np.linspace(0, span, n)
        u = np.stack([np.cos(th), np.sin(th)], 1)
        outer, inner = C + u * (R + W / 2), C + u * (R - W / 2)
        pygame.draw.polygon(f, col, np.concatenate([outer, inner[::-1]]).tolist())
        pygame.draw.aalines(f, col, False, outer.tolist()); pygame.draw.aalines(f, col, False, inner.tolist())
        for e in (u[0], u[-1]): pygame.draw.aacircle(f, col, (C + e * R).tolist(), W / 2); pygame.draw.circle(f, col, (C + e * R).tolist(), W / 2)

    def draw_world(self, f):
        px = self.px
        for r, col, t0 in self.pops:  # popped rings expand and fade out
            q = (self.t - t0) / .6; c = tuple(int(x * (1 - q)) for x in col)
            w = max(1, int(self.thick * (1 - q) * px))
            pygame.draw.circle(f, c, (self.cx * px, self.cy * px), (r + 90 * q) * px, w)
        for i in range(self.k, self.N):
            col = self.cols[i]
            if self.flashes[i] > 0: col = tuple(int(x + (255 - x) * self.flashes[i] * .7) for x in col)
            if i > self.k: col = tuple(int(x * .55) for x in col)  # waiting rings are dimmer
            span = 2 * math.pi - self.gaps[i]
            self._arc(f, col, self.radii[i], self.angles[i] + self.gaps[i] / 2, span, self.thick)


SCENES = {"Escape": EscapeScene, "Grow": GrowScene, "Gap Rings": GapRingsScene}


def make_scene(st: Settings, W, H, px) -> BaseScene:
    return SCENES.get(st.mode, EscapeScene)(st, W, H, px)

def world_dims(st: Settings):
    W, H = RESOLUTIONS.get(st.resolution, (1080, 1920)); u = min(W, H) / 1080
    return W, H, W / u, H / u, u


# =============================================================== render to file
class Cancelled(Exception): pass


def ffmpeg_bin():
    exe = shutil.which("ffmpeg")
    if exe: return exe
    try:
        import imageio_ffmpeg  # bundled ffmpeg, installed on first run when none is on PATH
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise RuntimeError("ffmpeg not found - install it from ffmpeg.org or run: pip install imageio-ffmpeg")


def render_video(st: Settings, on_progress, on_frame, cancelled) -> str:
    W, H, Wl, Hl, u = world_dims(st); fps = st.fps; crf, preset = QUALITY[st.quality]
    out_dir = Path(st.output_dir or DEFAULT_OUT); out_dir.mkdir(parents=True, exist_ok=True)
    out = str(out_dir / f"bounce_{time.strftime('%Y%m%d_%H%M%S')}.mp4")
    tmp = tempfile.mkdtemp(prefix="bounce_"); vid, wav = os.path.join(tmp, "v.mp4"), os.path.join(tmp, "a.wav")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        for attempt in range(2):  # same seed -> same frames, so a damaged encode is fixed by re-rendering
            sc, frame = make_scene(st, Wl, Hl, u), pygame.Surface((W, H))
            proc = subprocess.Popen([ffmpeg_bin(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                                     "-s", f"{W}x{H}", "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", preset,
                                     "-crf", str(crf), "-pix_fmt", "yuv420p", vid], stdin=subprocess.PIPE, creationflags=flags)
            n, tw = 0, 360
            try:
                while not sc.done():
                    if cancelled(): raise Cancelled()
                    sc.step(1 / fps); sc.draw(frame); proc.stdin.write(pygame.image.tobytes(frame, "RGB")); n += 1
                    if n % 3 == 0:
                        th = int(tw * H / W); small = pygame.transform.smoothscale(frame, (tw, th))
                        on_frame(pygame.image.tobytes(small, "RGB"), tw, th)
                        on_progress(.9 * sc.progress(), f"{n / fps:.1f}s · {sc.status()} · {len(sc.hits)} notes")
            finally:
                proc.stdin.close(); proc.wait()
            chk = subprocess.run([ffmpeg_bin(), "-v", "error", "-i", vid, "-f", "null", "-"], capture_output=True,
                                 text=True, creationflags=flags)
            if not chk.stderr.strip(): break
            on_progress(0, "Encode was damaged - rendering again…")
        on_progress(.93, "Mixing audio…")
        render_audio(sc.hits, load_melody(st), n / fps, wav, st)
        on_progress(.97, "Muxing…")
        subprocess.run([ffmpeg_bin(), "-y", "-loglevel", "error", "-i", vid, "-i", wav, "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "192k", "-shortest", "-movflags", "+faststart", out], check=True, creationflags=flags)
        on_progress(1.0, f"Done · {n / fps:.1f}s · {len(sc.hits)} notes")
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# =============================================================== GUI
ACCENT, ACCENT2 = QColor("#7c5cff"), QColor("#00d4ff")
QSS = """
* { color:#e7e9ee; font-family:'Segoe UI Variable','Segoe UI','Inter',sans-serif; font-size:13px; }
#root { background:#0b0d12; }
#side { background:#10131a; border-right:1px solid #1c2029; }
#card { background:#151922; border:1px solid #1f2430; border-radius:14px; }
#cardHead { background:transparent; border:none; text-align:left; font-weight:600; font-size:14px; padding:12px 14px; }
#cardHead:hover { color:#ffffff; }
#h1 { font-size:20px; font-weight:800; } #muted { color:#8a90a2; font-size:12px; } #lbl { color:#b9bdc9; }
#val { color:#9d8bff; font-weight:600; }
QLineEdit, QComboBox, QSpinBox { background:#1b1f2a; border:1px solid #262b38; border-radius:8px; padding:6px 10px; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color:#7c5cff; }
QComboBox::drop-down { border:none; width:24px; } QSpinBox::up-button, QSpinBox::down-button { width:0; }
QComboBox QAbstractItemView { background:#1b1f2a; border:1px solid #2b3040; selection-background-color:#7c5cff; outline:0; padding:4px; }
QSlider::groove:horizontal { height:4px; background:#262b38; border-radius:2px; }
QSlider::sub-page:horizontal { background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #7c5cff,stop:1 #00d4ff); border-radius:2px; }
QSlider::handle:horizontal { background:#ffffff; width:14px; height:14px; margin:-5px 0; border-radius:7px; }
QSlider::handle:horizontal:hover { background:#d9d2ff; }
QScrollArea, #scrollBody { border:none; background:transparent; }
QScrollBar:vertical { width:8px; background:transparent; margin:4px; }
QScrollBar::handle:vertical { background:#2a2f3d; border-radius:4px; min-height:30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QProgressBar { background:#1b1f2a; border:none; border-radius:4px; max-height:8px; }
QProgressBar::chunk { border-radius:4px; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #7c5cff,stop:1 #00d4ff); }
#toast { background:#1f2430; border:1px solid #343a4b; border-radius:18px; padding:9px 18px; font-weight:600; }
"""


def mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor(*(int(x + (y - x) * t) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


def anim(parent, start, end, ms, cb, curve=QEasingCurve.Type.OutCubic, done=None):
    a = QVariantAnimation(parent); a.setStartValue(start); a.setEndValue(end); a.setDuration(ms)
    a.setEasingCurve(curve); a.valueChanged.connect(cb)
    if done: a.finished.connect(done)
    a.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped); return a


class FancyButton(QPushButton):
    """Rounded button with animated hover glow; `primary` uses the accent gradient."""

    def __init__(self, text, primary=False, small=False):
        super().__init__(text); self.primary, self._h = primary, 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor); self.setMinimumHeight(30 if small else 40)
        f = self.font(); f.setBold(True); self.setFont(f)
        self._a = QVariantAnimation(self); self._a.setDuration(180); self._a.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._a.valueChanged.connect(lambda v: (setattr(self, "_h", v), self.update()))

    def _hover(self, to):
        self._a.stop(); self._a.setStartValue(self._h); self._a.setEndValue(to); self._a.start()

    def enterEvent(self, e): self._hover(1.0); super().enterEvent(e)
    def leaveEvent(self, e): self._hover(0.0); super().leaveEvent(e)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1); press = self.isDown()
        if press: r.adjust(1, 1, -1, -1)
        if self.primary and self.isEnabled():
            g = QLinearGradient(r.topLeft(), r.topRight())
            g.setColorAt(0, ACCENT.lighter(100 + int(18 * self._h))); g.setColorAt(1, ACCENT2.lighter(100 + int(18 * self._h)))
            p.setBrush(g); p.setPen(Qt.PenStyle.NoPen)
        else:
            p.setBrush(mix(QColor("#1b1f2a"), QColor("#272d3c"), self._h))
            p.setPen(QPen(mix(QColor("#2a2f3d"), ACCENT, self._h * .7), 1))
        p.drawRoundedRect(r, 10, 10)
        p.setPen(QColor("#ffffff" if self.isEnabled() else "#666b78")); p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())


class Switch(QAbstractButton):
    def __init__(self, on=False):
        super().__init__(); self.setCheckable(True); self.setChecked(on); self._x = 1.0 if on else 0.0
        self.setFixedSize(42, 24); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggled.connect(lambda c: anim(self, self._x, 1.0 if c else 0.0, 170, lambda v: (setattr(self, "_x", v), self.update())))

    def setValue(self, v, animate=False): self.setChecked(bool(v))

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(mix(QColor("#2a2f3d"), ACCENT, self._x)); p.drawRoundedRect(QRectF(0, 0, 42, 24), 12, 12)
        p.setBrush(QColor("#ffffff")); p.drawEllipse(QRectF(3 + 18 * self._x, 3, 18, 18))


class SliderRow(QWidget):
    changed = pyqtSignal(object)

    def __init__(self, label, lo, hi, step, val, fmt):
        super().__init__(); self.lo, self.step, self.fmt = lo, step, fmt
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 2, 0, 2); lay.setSpacing(4)
        top = QHBoxLayout(); l = QLabel(label); l.setObjectName("lbl"); l.setWordWrap(True)
        self.v = QLabel(); self.v.setObjectName("val")
        top.addWidget(l); top.addStretch(); top.addWidget(self.v); lay.addLayout(top)
        self.s = QSlider(Qt.Orientation.Horizontal); self.s.setRange(0, round((hi - lo) / step))
        self.s.setCursor(Qt.CursorShape.PointingHandCursor); lay.addWidget(self.s)
        self.s.valueChanged.connect(self._ch); self.setValue(val)

    def value(self): return self.lo + self.s.value() * self.step
    def _ch(self, _): v = self.value(); self.v.setText(self.fmt(v) if callable(self.fmt) else self.fmt.format(v)); self.changed.emit(v)

    def setValue(self, v, animate=False):
        target = round((v - self.lo) / self.step)
        if animate: anim(self, self.s.value(), target, 450, lambda x: self.s.setValue(int(x)))
        else: self.s.setValue(target); self._ch(0)


class Segmented(QWidget):
    """Mode picker with a sliding gradient pill."""
    changed = pyqtSignal(str)

    def __init__(self, items, current):
        super().__init__(); self.items, self.idx = items, items.index(current); self._x = float(self.idx)
        self.setFixedHeight(40); self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._a = QVariantAnimation(self); self._a.setDuration(320); self._a.setEasingCurve(QEasingCurve.Type.OutBack)
        self._a.valueChanged.connect(lambda v: (setattr(self, "_x", v), self.update()))

    def setValue(self, v, animate=False):
        if v not in self.items or self.items.index(v) == self.idx: return
        self.idx = self.items.index(v); self._a.stop(); self._a.setStartValue(self._x); self._a.setEndValue(float(self.idx))
        self._a.start(); self.changed.emit(v)

    def mousePressEvent(self, e):
        self.setValue(self.items[min(len(self.items) - 1, int(e.position().x() / (self.width() / len(self.items))))])

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing); r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        p.setPen(QPen(QColor("#1f2430"), 1)); p.setBrush(QColor("#151922")); p.drawRoundedRect(r, 12, 12)
        w = (r.width() - 8) / len(self.items); pill = QRectF(r.left() + 4 + self._x * w, r.top() + 4, w, r.height() - 8)
        g = QLinearGradient(pill.topLeft(), pill.topRight()); g.setColorAt(0, ACCENT); g.setColorAt(1, ACCENT2)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(g); p.drawRoundedRect(pill, 9, 9)
        f = QFont(self.font()); f.setBold(True); p.setFont(f)
        for i, t in enumerate(self.items):
            p.setPen(mix(QColor("#8a90a2"), QColor("#ffffff"), max(0.0, 1 - abs(self._x - i))))
            p.drawText(QRectF(r.left() + 4 + i * w, r.top(), w, r.height()), Qt.AlignmentFlag.AlignCenter, t)


class Card(QFrame):
    """Collapsible section with an animated height change."""

    def __init__(self, title, open_=True):
        super().__init__(); self.setObjectName("card"); lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.title, self.open = title, open_
        self.head = QPushButton(); self.head.setObjectName("cardHead"); self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.clicked.connect(self.toggle); lay.addWidget(self.head)
        self.body = QWidget(); self.bl = QVBoxLayout(self.body); self.bl.setContentsMargins(14, 0, 14, 14); self.bl.setSpacing(10)
        lay.addWidget(self.body); self._label()
        if not open_: self.body.setMaximumHeight(0)

    def _label(self): self.head.setText(("▾   " if self.open else "▸   ") + self.title.replace("&", "&&"))

    def toggle(self):
        self.open = not self.open; self._label(); h = self.body.sizeHint().height()
        a, b = (0, h) if self.open else (self.body.height(), 0)
        anim(self, a, b, 260, lambda v: self.body.setMaximumHeight(int(v)),
             done=(lambda: self.body.setMaximumHeight(16777215)) if self.open else None)


class Preview(QWidget):
    """Phone-shaped live preview with a glowing border that pulses on each hit."""

    def __init__(self):
        super().__init__(); self.img, self.pulse, self.badge = None, 0.0, ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding); self.setMinimumSize(300, 420)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing); p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.img is None: return
        iw, ih = self.img.width(), self.img.height(); s = min((self.width() - 40) / iw, (self.height() - 40) / ih)
        w, h = iw * s, ih * s; r = QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        for i in range(6, 0, -1):  # soft glow
            a = int((10 + 60 * self.pulse) * (7 - i) / 6)
            c = mix(ACCENT, ACCENT2, .5); c.setAlpha(a); p.setPen(QPen(c, i * 2.2)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r, 22, 22)
        path = QPainterPath(); path.addRoundedRect(r, 22, 22); p.setClipPath(path); p.drawImage(r, self.img); p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1)); p.drawRoundedRect(r, 22, 22)
        if self.badge:
            f = QFont(self.font()); f.setPointSize(9); f.setBold(True); p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(self.badge) + 22; b = QRectF(r.center().x() - tw / 2, r.bottom() - 36, tw, 24)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(10, 12, 18, 190)); p.drawRoundedRect(b, 12, 12)
            p.setPen(QColor("#ffffff")); p.drawText(b, Qt.AlignmentFlag.AlignCenter, self.badge)


class RenderWorker(QThread):
    progress = pyqtSignal(float, str); frame = pyqtSignal(QImage); done = pyqtSignal(str); failed = pyqtSignal(str)

    def __init__(self, st): super().__init__(); self.st, self.cancel = replace(st), False

    def run(self):
        try:
            self.done.emit(render_video(self.st, self.progress.emit,
                                        lambda b, w, h: self.frame.emit(QImage(b, w, h, 3 * w, QImage.Format.Format_RGB888).copy()),
                                        lambda: self.cancel))
        except Cancelled: self.failed.emit("Render cancelled")
        except Exception as e: self.failed.emit(f"Render failed: {e}")


# (key, kind, label, *args) - kinds: slider(lo,hi,step,fmt) combo(items) switch text int(lo,hi,step) file(mode)
pct = lambda v: f"{v * 100:.0f}%"
SCHEMA = [
    ("Mode options", True, [
        ("ball_growth", "slider", "Ball grows per hit", 0, 20, .5, lambda v: "Off" if v == 0 else f"+{v:.1f}%"),
        ("ring_spin", "slider", "Ring spin", 0, 240, 5, "{:.0f}°/s"),
        ("gap_start", "slider", "Opening size", 5, 180, 1, "{:.0f}°"),
        ("gap_shrink", "slider", "Opening shrinks by", 0, 40, .5, "{:.1f}°/s"),
        ("gap_min", "slider", "Smallest opening", 2, 120, 1, "{:.0f}°"),
        ("gap_expand", "slider", "Widens when the ball gets in", 0, 1000, 10, "{:.0f}°/s"),
        ("gap_max", "slider", "Widest opening", 10, 270, 1, "{:.0f}°")]),
    ("Song & Sound", False, [
        ("melody", "combo", "Melody", list(MELODIES) + ["MIDI file"]), ("midi_path", "file", "MIDI file", "midi"),
        ("melody_only", "switch", "Top note only (cleaner chords)"), ("instrument", "combo", "Instrument", INSTRUMENTS),
        ("transpose", "slider", "Transpose", -24, 24, 1, "{:+.0f} st"),
        ("note_length", "slider", "Note length", 0, 2, .05, lambda v: "Auto" if v == 0 else f"{v:.2f}s"),
        ("reverb", "slider", "Reverb", 0, 1, .01, pct), ("volume", "slider", "Volume", .1, 1, .01, pct)]),
    ("Look", True, [
        ("title", "text", "Title"), ("title_size", "slider", "Title size", 30, 110, 1, "{:.0f}"),
        ("palette", "combo", "Palette", list(PALETTES)), ("hue_cycles", "slider", "Colour bands", .2, 6, .1, "{:.1f}×"),
        ("hue_offset", "slider", "Colour shift", 0, 1, .01, pct), ("rings", "slider", "Rings", 3, 600, 1, "{:.0f}"),
        ("line_ratio", "slider", "Ring thickness", .15, 1, .05, pct),
        ("ball_color", "combo", "Ball colour", ["Cycle", "Match ring", "White"]),
        ("ball_radius", "slider", "Ball size", 6, 40, 1, "{:.0f}px"), ("trail_length", "slider", "Trail", 1, 40, 1, "{:.0f}"),
        ("glow", "slider", "Glow", 0, 1.5, .05, pct), ("sparks_per_hit", "slider", "Sparks per hit", 0, 12000, 250, "{:.0f}"),
        ("flash", "switch", "Flash on hit"), ("show_counter", "switch", "Show counter"),
        ("counter_start", "int", "Counter starts at (0 = ring count)", 0, 10_000_000, 1000)]),
    ("Physics", False, [
        ("gravity", "slider", "Gravity", 0, 5000, 50, "{:.0f}"), ("start_speed", "slider", "Start speed", 0, 3000, 50, "{:.0f}"),
        ("min_speed", "slider", "Min bounce speed", 200, 3000, 50, "{:.0f}"),
        ("jitter_deg", "slider", "Bounce randomness", 0, 30, .5, "{:.1f}°"),
        ("rings_per_hit", "slider", "Rings per hit", .2, 10, .1, "{:.1f}"),
        ("hit_growth", "slider", "Speed-up per hit", 1, 1.2, .005, lambda v: f"+{(v - 1) * 100:.1f}%"),
        ("inner_radius", "slider", "Starting hole", 60, 450, 5, "{:.0f}px"),
        ("camera_zoom", "switch", "Camera zooms out with the hole"), ("seed", "int", "Seed", 0, 999999, 1)]),
    ("Output", False, [
        ("resolution", "combo", "Resolution", list(RESOLUTIONS)), ("fps", "combo", "Frame rate", ["30", "45", "60"]),
        ("quality", "combo", "Quality", list(QUALITY)), ("end_hold", "slider", "Hold after escape", 0, 5, .1, "{:.1f}s"),
        ("max_seconds", "slider", "Max length", 10, 180, 5, "{:.0f}s"), ("output_dir", "file", "Save to folder", "dir")]),
]
NO_RESTART = {"quality", "fps", "end_hold", "max_seconds", "output_dir", "reverb", "volume", "note_length"}
MODE_ONLY = {  # settings that only matter in some modes are hidden in the others
    "rings_per_hit": {"Escape"}, "hit_growth": {"Escape"}, "camera_zoom": {"Escape"}, "counter_start": {"Escape"},
    "rings": {"Escape", "Gap Rings"}, "inner_radius": {"Escape", "Gap Rings"}, "line_ratio": {"Escape", "Gap Rings"},
    **{k: {"Gap Rings"} for k in ("ring_spin", "gap_start", "gap_shrink", "gap_min", "gap_expand", "gap_max")}}


class Studio(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle("Bounce Studio"); self.resize(1180, 860)
        self.st, self.fields, self.worker, self.last_out = Settings(), {}, None, None
        self.rows, self._loading = {}, False
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        h = QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        h.addWidget(self._side()); h.addWidget(self._stage(), 1)
        self.sound = None
        try:
            pygame.mixer.init(SR, -16, 2, 512); pygame.mixer.set_num_channels(32); self.sound = {}
        except pygame.error:
            self.sound_sw.setEnabled(False)
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick); self.timer.start(16)
        self.restart_t = QTimer(self); self.restart_t.setSingleShot(True); self.restart_t.timeout.connect(self._restart)
        self._restart()
        self.setWindowOpacity(0); self._fade = QPropertyAnimation(self, b"windowOpacity"); self._fade.setDuration(450)
        self._fade.setStartValue(0.0); self._fade.setEndValue(1.0); self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.start()

    # ---------------------------------------------------------- layout
    def _side(self):
        side = QFrame(); side.setObjectName("side"); side.setFixedWidth(410)
        v = QVBoxLayout(side); v.setContentsMargins(20, 20, 10, 16); v.setSpacing(12)
        head = QHBoxLayout(); col = QVBoxLayout(); col.setSpacing(0)
        t = QLabel("Bounce Studio"); t.setObjectName("h1"); s = QLabel("Satisfying ball videos, synced to music"); s.setObjectName("muted")
        col.addWidget(t); col.addWidget(s); head.addLayout(col); head.addStretch()
        for txt, fn in (("Load", self._load), ("Save", self._save)):
            b = FancyButton(txt, small=True); b.setFixedWidth(58); b.clicked.connect(fn); head.addWidget(b)
        v.addLayout(head)
        seg = Segmented(MODES, self.st.mode); seg.changed.connect(self._mode_changed); self.fields["mode"] = seg.setValue
        v.addWidget(seg)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget(); body.setObjectName("scrollBody")
        bl = QVBoxLayout(body); bl.setContentsMargins(0, 0, 10, 0); bl.setSpacing(12)
        for title, open_, items in SCHEMA:
            card = Card(title, open_)
            for it in items:
                self.rows[it[0]] = self._field(*it); card.bl.addWidget(self.rows[it[0]])
            bl.addWidget(card)
        bl.addStretch(); sc.setWidget(body); v.addWidget(sc, 1)
        self._update_visibility()
        return side

    def _update_visibility(self):
        for k, modes in MODE_ONLY.items():
            if k in self.rows: self.rows[k].setVisible(self.st.mode in modes)

    def _mode_changed(self, mode):
        self._set("mode", mode); self._update_visibility()
        if self._loading: return
        data = dict(MODE_PRESETS[mode])
        if self.st.title in DEFAULT_TITLES.values(): data["title"] = DEFAULT_TITLES[mode]  # keep custom titles
        self._apply(data, animate=True); self._toast(f"{mode} mode")

    def _field(self, key, kind, label, *a):
        val, w = getattr(self.st, key), None
        def row(widget, stretch=False):
            box = QWidget(); l = QHBoxLayout(box); l.setContentsMargins(0, 0, 0, 0)
            lab = QLabel(label); lab.setObjectName("lbl"); lab.setWordWrap(True)
            if kind in ("text", "file", "combo"):
                vv = QVBoxLayout(); vv.setSpacing(4); vv.addWidget(lab); vv.addWidget(widget); l.addLayout(vv)
            else:
                l.addWidget(lab, 1); l.addWidget(widget)
            return box
        if kind == "slider":
            w = SliderRow(label, *a[:3], val, a[3]); w.changed.connect(lambda v, k=key: self._set(k, v))
            self.fields[key] = w.setValue; return w
        if kind == "combo":
            c = QComboBox(); c.addItems(a[0]); c.setCurrentText(str(val)); c.setCursor(Qt.CursorShape.PointingHandCursor)
            c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon); c.setMinimumContentsLength(8)
            c.currentTextChanged.connect(lambda v, k=key: self._set(k, v))
            self.fields[key] = lambda v, animate=False, c=c: c.setCurrentText(str(v)); return row(c)
        if kind == "switch":
            sw = Switch(val); sw.toggled.connect(lambda v, k=key: self._set(k, v)); self.fields[key] = sw.setValue; return row(sw)
        if kind == "text":
            e = QLineEdit(val); e.textChanged.connect(lambda v, k=key: self._set(k, v))
            self.fields[key] = lambda v, animate=False, e=e: e.setText(v); return row(e)
        if kind == "int":
            sp = QSpinBox(); sp.setRange(a[0], a[1]); sp.setSingleStep(a[2]); sp.setValue(val); sp.setGroupSeparatorShown(True)
            sp.valueChanged.connect(lambda v, k=key: self._set(k, v)); self.fields[key] = lambda v, animate=False, sp=sp: sp.setValue(int(v))
            if key == "seed":
                box = QWidget(); l = QHBoxLayout(box); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(6); l.addWidget(sp, 1)
                d = FancyButton("🎲", small=True); d.setFixedWidth(40); d.clicked.connect(lambda: sp.setValue(random.randint(0, 999999)))
                l.addWidget(d); return row(box)
            sp.setFixedWidth(130); return row(sp)
        if kind == "file":
            box = QWidget(); l = QHBoxLayout(box); l.setContentsMargins(0, 0, 0, 0); l.setSpacing(6)
            e = QLineEdit(val); e.setPlaceholderText("Choose a .mid file…" if a[0] == "midi" else "")
            e.textChanged.connect(lambda v, k=key: self._set(k, v)); b = FancyButton("Browse", small=True); b.setFixedWidth(72)
            b.clicked.connect(lambda _, e=e, m=a[0]: self._browse(e, m)); l.addWidget(e, 1); l.addWidget(b)
            self.fields[key] = lambda v, animate=False, e=e: e.setText(v); return row(box)

    def _stage(self):
        stage = QWidget(); v = QVBoxLayout(stage); v.setContentsMargins(24, 20, 24, 20); v.setSpacing(14)
        self.preview = Preview(); v.addWidget(self.preview, 1)
        self.status = QLabel("Live preview"); self.status.setObjectName("muted"); self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.status)
        self.bar = QProgressBar(); self.bar.setRange(0, 1000); self.bar.setTextVisible(False); self.bar.setValue(0); v.addWidget(self.bar)
        row = QHBoxLayout(); row.setSpacing(10)
        sl = QLabel("Sound"); sl.setObjectName("lbl"); self.sound_sw = Switch(True); row.addWidget(sl); row.addWidget(self.sound_sw)
        row.addSpacing(10); rp = FancyButton("↻  Replay"); rp.clicked.connect(self._restart); row.addWidget(rp)
        sh = FancyButton("✦  Shuffle look"); sh.clicked.connect(self._shuffle); row.addWidget(sh); row.addStretch()
        self.open_btn = FancyButton("Open video"); self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(lambda: self.last_out and QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_out)))
        row.addWidget(self.open_btn)
        self.render_btn = FancyButton("●  Render video", primary=True); self.render_btn.setMinimumWidth(170)
        self.render_btn.clicked.connect(self._render_clicked); row.addWidget(self.render_btn); v.addLayout(row)
        self.toast = QLabel(stage); self.toast.setObjectName("toast"); self.toast.hide()
        self._tfx = QGraphicsOpacityEffect(self.toast); self.toast.setGraphicsEffect(self._tfx)
        return stage

    # ---------------------------------------------------------- settings
    def _set(self, key, v):
        t = type(getattr(Settings(), key))
        setattr(self.st, key, bool(v) if t is bool else int(round(float(v))) if t is int else float(v) if t is float else v)
        if key == "midi_path" and v and self.st.melody != "MIDI file": self.fields["melody"]("MIDI file")
        if key not in NO_RESTART and not self.worker: self.restart_t.start(220)

    def _browse(self, edit, mode):
        if mode == "dir":
            p = QFileDialog.getExistingDirectory(self, "Save videos to", edit.text() or str(Path.home()))
        else:
            p, _ = QFileDialog.getOpenFileName(self, "Choose a MIDI file", str(Path.home()), "MIDI (*.mid *.midi)")
        if p: edit.setText(p)

    def _apply(self, data, animate=False):
        for k, v in data.items():
            if k in self.fields: self.fields[k](v, animate=animate)

    def _save(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save preset", str(Path.home() / "bounce_preset.json"), "Preset (*.json)")
        if p: Path(p).write_text(json.dumps(asdict(self.st), indent=2), encoding="utf-8"); self._toast("Preset saved")

    def _load(self):
        p, _ = QFileDialog.getOpenFileName(self, "Load preset", str(Path.home()), "Preset (*.json)")
        if not p: return
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8")); valid = {f.name for f in fields(Settings)}
            self._loading = True  # don't let the mode switch overwrite the preset's own values
            self._apply({k: v for k, v in data.items() if k in valid}, animate=True); self._toast("Preset loaded")
        except (OSError, ValueError) as e:
            self._toast(f"Couldn't load preset: {e}")
        finally:
            self._loading = False

    def _shuffle(self):
        r, mode = random.Random(), self.st.mode
        d = {"palette": r.choice(list(PALETTES)), "hue_cycles": round(r.uniform(.6, 4), 1), "hue_offset": round(r.random(), 2),
             "ball_color": r.choice(["Cycle", "Match ring", "White"]), "glow": round(r.uniform(.4, 1.3) * 20) / 20,
             "seed": r.randint(0, 999999)}
        if mode == "Escape":
            d.update(rings=r.randrange(120, 420, 10), inner_radius=r.randrange(120, 300, 5),
                     line_ratio=round(r.uniform(.3, .9) * 20) / 20, hit_growth=round(r.uniform(1.04, 1.11) / .005) * .005)
        elif mode == "Gap Rings":
            d.update(rings=r.randint(6, 14), ring_spin=r.randrange(20, 120, 5), gap_start=r.randrange(45, 80),
                     line_ratio=round(r.uniform(.2, .5) * 20) / 20)
        else:
            d.update(ball_growth=r.choice([5, 6, 7, 8, 10]))
        self._apply(d, animate=True)
        self._toast("New look ✦")

    # ---------------------------------------------------------- live preview
    def _restart(self):
        if self.worker: return
        try:
            self.melody = load_melody(self.st)
        except Exception as e:
            self.melody = load_melody(replace(self.st, melody="Ode to Joy")); self._toast(f"Melody error: {e}")
        _, _, Wl, Hl, _ = world_dims(self.st); px = min(720 / Hl, 720 / Wl)
        self.scene = make_scene(self.st, Wl, Hl, px); self.frame = pygame.Surface((int(Wl * px), int(Hl * px)))
        self.heard, self.hold = 0, 0.0

    def _tick(self):
        try:
            self._tick_inner()
        except Exception as e:  # an exception escaping a Qt slot would abort the whole app
            self.timer.stop(); self._toast(f"Preview error: {e}")
            QTimer.singleShot(1500, lambda: (self._restart(), self.timer.start(16)))

    def _tick_inner(self):
        pv = self.preview; pv.pulse = max(0.0, pv.pulse - .06)
        if self.worker: pv.update(); return
        sc = self.scene
        if sc.done():
            self.hold += 1 / 60
            if self.hold > .8: self._restart()
            return
        sc.step(1 / 60); sc.draw(self.frame)
        while self.heard < len(sc.hits):
            ps, dur, vel = self.melody[self.heard % len(self.melody)]; self.heard += 1; pv.pulse = 1.0
            if self.sound is not None and self.sound_sw.isChecked():
                for p in ps:
                    key = (p, note_len(self.st, dur), self.st.instrument)
                    if key not in self.sound:
                        a = (synth_note(*key) * .3 * 32767).astype(np.int16)
                        self.sound[key] = pygame.sndarray.make_sound(np.ascontiguousarray(np.column_stack([a, a])))
                    snd = self.sound[key]; snd.set_volume(self.st.volume * (.4 + .6 * vel)); snd.play()
        w, h = self.frame.get_size()
        pv.img = QImage(pygame.image.tobytes(self.frame, "RGB"), w, h, 3 * w, QImage.Format.Format_RGB888).copy()
        pv.badge = f"●  LIVE   {len(sc.hits)} notes  ·  {sc.status()}"; pv.update()

    # ---------------------------------------------------------- render
    def _render_clicked(self):
        if self.worker: self.worker.cancel = True; self.render_btn.setEnabled(False); return
        if self.st.melody == "MIDI file" and not self.st.midi_path: return self._toast("Choose a MIDI file first")
        self.worker = RenderWorker(self.st); self.render_btn.setText("■  Cancel"); self.open_btn.setEnabled(False)
        self.worker.progress.connect(self._progress); self.worker.frame.connect(self._render_frame)
        self.worker.done.connect(self._done); self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._worker_end); self.bar.setValue(0); self.worker.start()

    def _progress(self, f, msg):
        self.status.setText(msg); a = QPropertyAnimation(self.bar, b"value", self); a.setDuration(250)
        a.setEndValue(int(f * 1000)); a.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def _render_frame(self, img):
        self.preview.img = img; self.preview.badge = f"●  RENDERING   {self.bar.value() / 10:.0f}%"; self.preview.update()

    def _done(self, path):
        self.last_out = path; self.open_btn.setEnabled(True); self._toast(f"Saved  {Path(path).name}")

    def _failed(self, msg): self.status.setText(msg); self._toast(msg); self.bar.setValue(0)

    def _worker_end(self):
        self.worker = None; self.render_btn.setText("●  Render video"); self.render_btn.setEnabled(True); self._restart()

    def _toast(self, text):
        t = self.toast; t.setText(text); t.adjustSize(); par = t.parentWidget()
        x = (par.width() - t.width()) // 2; y = par.height() - 130; t.move(x, y + 20); t.show(); t.raise_()
        anim(t, 0.0, 1.0, 260, lambda v: (self._tfx.setOpacity(v), t.move(x, int(y + 20 * (1 - v)))))
        QTimer.singleShot(2600, lambda: anim(t, 1.0, 0.0, 300, self._tfx.setOpacity, done=t.hide))

    def closeEvent(self, e):
        if self.worker: self.worker.cancel = True; self.worker.wait(5000)
        super().closeEvent(e)


def paint_logo(p: QPainter, s: float) -> None:
    """The Bounce Studio mark: rainbow rings around a glowing ball, on a dark rounded tile."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    tile = QPainterPath(); tile.addRoundedRect(QRectF(0, 0, s, s), s * .23, s * .23)
    bg = QLinearGradient(0, 0, s, s); bg.setColorAt(0, QColor("#1b1d2e")); bg.setColorAt(1, QColor("#0b0c14"))
    p.fillPath(tile, bg)
    c = s / 2; p.setBrush(Qt.BrushStyle.NoBrush)
    for i in range(7):  # nested arcs, each with a gap that rotates like the Gap Rings mode
        r = s * (.40 - i * .045); w = s * .028
        col = QColor.fromHsvF((i / 7 * .85) % 1, .78, 1)
        pen = QPen(col, w); pen.setCapStyle(Qt.PenCapStyle.RoundCap); p.setPen(pen)
        gap = 70 - i * 6; start = 100 + i * 38
        p.drawArc(QRectF(c - r, c - r, 2 * r, 2 * r), int((start + gap / 2) * 16), int((360 - gap) * 16))
    p.setPen(Qt.PenStyle.NoPen)
    bx, by, br = c + s * .035, c + s * .05, s * .085
    for k, a in ((2.4, 40), (1.7, 70)):  # soft glow
        p.setBrush(QColor(255, 255, 255, a)); p.drawEllipse(QRectF(bx - br * k / 1.4, by - br * k / 1.4,
                                                                   br * k * 1.43, br * k * 1.43))
    p.setBrush(QColor("#ffffff")); p.drawEllipse(QRectF(bx - br, by - br, 2 * br, 2 * br))


def app_icon():
    from PyQt6.QtGui import QIcon, QPixmap
    icon = QIcon()
    ico = Path(__file__).with_name("logo.ico")
    if ico.exists():
        return QIcon(str(ico))
    for n in (16, 32, 48, 64, 128, 256):
        pm = QPixmap(n, n); pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm); paint_logo(p, n); p.end(); icon.addPixmap(pm)
    return icon


def export_logo(folder: Path) -> None:
    """Write logo.png (512px) and a multi-size logo.ico next to the script."""
    from PyQt6.QtGui import QImage
    import io, struct
    pngs = []
    for n in (16, 24, 32, 48, 64, 128, 256, 512):
        img = QImage(n, n, QImage.Format.Format_ARGB32); img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img); paint_logo(p, n); p.end()
        if n == 512: img.save(str(folder / "logo.png"))
        else:
            from PyQt6.QtCore import QBuffer, QByteArray
            ba = QByteArray(); buf = QBuffer(ba); buf.open(QBuffer.OpenModeFlag.WriteOnly)
            img.save(buf, "PNG"); pngs.append((n, bytes(ba)))
    out = io.BytesIO(); out.write(struct.pack("<HHH", 0, 1, len(pngs))); off = 6 + 16 * len(pngs)
    for n, data in pngs:
        out.write(struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), off)); off += len(data)
    for _, data in pngs: out.write(data)
    (folder / "logo.ico").write_bytes(out.getvalue())


def main():
    if "--export-logo" in sys.argv:
        app = QApplication(sys.argv); export_logo(Path(__file__).resolve().parent); print("logo written"); return
    if sys.platform == "win32":  # own taskbar icon instead of python.exe's
        try: __import__("ctypes").windll.shell32.SetCurrentProcessExplicitAppUserModelID("BounceStudio.App")
        except Exception: pass
    app = QApplication(sys.argv); app.setStyle("Fusion"); app.setStyleSheet(QSS)
    app.setWindowIcon(app_icon())
    w = Studio(); w.show(); sys.exit(app.exec())


if __name__ == "__main__":
    main()
