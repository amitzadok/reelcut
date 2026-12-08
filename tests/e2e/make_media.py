"""Make small synthetic footage for the end-to-end test (needs ffmpeg and numpy).

h.mp4      horizontal 1280x720, 10s, with sound and a red square that moves from side to side
           (something for the item tracker to follow)
v.mp4      vertical 720x1280, 6s, no sound
music.wav  a 120 BPM click track, 30s (something for the beat detector to find)
ding.wav   0.6s of a 2500 Hz tone (an effect to put on a moment of the reel)
logo.png   300x300, a yellow disc with a dark rim on a see-through background (something to lay over the picture)
photo.jpg  an upright photo, 1200x1600: a colour in every quarter and a green square (footage that stands still)
posts.csv  a spreadsheet export with performance numbers
"""
import struct
import subprocess
import sys
import wave
import zlib
from pathlib import Path

import numpy as np

out = Path(sys.argv[1] if len(sys.argv) > 1 else "media")
out.mkdir(parents=True, exist_ok=True)


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:d=10:r=30", "-f", "lavfi", "-i", "color=c=red:s=90x90:d=10:r=30",
   "-f", "lavfi", "-i", "sine=frequency=330:duration=10",
   "-filter_complex", "[0]boxblur=6,eq=saturation=0.5[bg];[bg][1]overlay=x='100+900*(0.5-0.5*cos(t*0.9))':y=300[v]",
   "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "10", str(out / "h.mp4"))
ff("-f", "lavfi", "-i", "testsrc=s=720x1280:d=6:r=30", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-an", str(out / "v.mp4"))

sr, bpm, secs = 22050, 120, 30
t = np.arange(sr * secs) / sr
x = 0.02 * np.sin(2 * np.pi * 110 * t)
click = np.sin(2 * np.pi * 900 * np.arange(int(0.03 * sr)) / sr) * np.hanning(int(0.03 * sr))
for b in np.arange(0.25, secs - 0.1, 60 / bpm):
    i = int(b * sr)
    x[i:i + len(click)] += 0.8 * click
with wave.open(str(out / "music.wav"), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(sr)
    w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())

with wave.open(str(out / "ding.wav"), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(sr)
    w.writeframes((0.5 * np.sin(2 * np.pi * 2500 * np.arange(int(0.6 * sr)) / sr) * 32767).astype("<i2").tobytes())

yy, xx = np.mgrid[0:300, 0:300]
far = np.hypot(xx - 149.5, yy - 149.5)
logo = np.zeros((300, 300, 4), np.uint8)
logo[far <= 140] = (20, 20, 20, 255)
logo[far <= 118] = (250, 210, 40, 255)
chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
(out / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 300, 300, 8, 6, 0, 0, 0))
                               + chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + row.tobytes() for row in logo))) + chunk(b"IEND", b""))

photo = np.zeros((1600, 1200, 3), np.uint8)            # RGB
photo[:800, :600], photo[:800, 600:] = (200, 70, 60), (60, 160, 200)
photo[800:, :600], photo[800:, 600:] = (90, 90, 90), (230, 190, 190)
photo[460:660, 740:940] = (0, 255, 0)
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1200x1600", "-i", "-", "-frames:v", "1", "-q:v", "2",
                str(out / "photo.jpg")], input=photo.tobytes(), check=True)

(out / "posts.csv").write_text(
    "sep=,\nPost ID,Description,Publish time,Permalink,Views,Reach,Likes,Comments,Saves,Shares,Follows,Average watch time\n"
    '1,"בוקר בים, קפה ראשון",2026-11-02 08:00,https://www.instagram.com/reel/aaa/,"12,340",9800,512,31,220,48,17,0:00:07\n'
    "2,רילז אחר,2026-11-05 19:30,https://www.instagram.com/reel/bbb/,3.2K,2100,80,2,10,1,,5.4\n", encoding="utf-8-sig")
print("media in", out.resolve())
