<p align="center"><img src="logo.png" width="160" alt="Bounce Studio logo"></p>

<h1 align="center">Bounce Studio</h1>

<p align="center">Make satisfying bouncing-ball videos for Shorts, TikTok and Reels. Every bounce plays the next note of a song.</p>

---

A ball bounces around inside glowing rainbow rings. Each hit throws sparks and plays the next note of the melody you pick. Bounce Studio is a single Python file with a live preview, and it renders straight to an MP4 with audio.

## Modes

| Mode | What happens |
|------|--------------|
| **Escape** | Hundreds of rings around the ball. Each bounce breaks rings and the camera zooms out until the ball gets free. |
| **Grow** | The ball gets bigger every time it touches the wall, until it fills the circle and the circle bursts. |
| **Gap Rings** | Spinning rings, each with an opening. The opening slowly shrinks, widens when the ball reaches it, and the ring pops once the ball gets through. |

## Features

- Live preview with sound
- Melodies: built-in tunes or your own MIDI file
- Six instruments, with reverb
- Colour palettes and ball trails, glow and sparks
- Physics controls
- Output at 1080×1920, 720×1280, square or landscape
- Presets you can save and load
- The same seed always gives the same video

## Run it

**Windows:** double-click `run.bat`.

**Any OS:**

```
python bounce_studio.py
```

You need **Python 3.10 or newer**. The first time it starts, Bounce Studio checks for the libraries it needs (PyQt6, pygame-ce, numpy, mido) and installs any that are missing. If ffmpeg isn't on your PATH, it also installs a bundled copy (`imageio-ffmpeg`).

Videos are saved to `~/Videos/Bounce Studio` by default. You can change this in the app.
