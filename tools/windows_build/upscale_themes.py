"""Re-encode the 8 theme videos for the Home background.

Sources are 736x414. This upscales each to 1920x1080 with Lanczos (better than the
browser's bilinear scaling at full-window size) and encodes H.264 High at CRF 21 so
the scaling does not add blocking. The originals in assets/ are not modified.
Run from the repo root:  python tools/windows_build/upscale_themes.py [name ...]
"""
import sys, pathlib
from fractions import Fraction
import av

ASSETS = pathlib.Path(__file__).resolve().parents[2] / "assets"
OUT = ASSETS / "hd"
W, H = 1920, 1080
SRC = ["main.mp4", "video.mp4", "video 2.mp4", "video 3.mp4", "video 4.mp4",
       "video 5.mp4", "video 6.mp4", "video 7.mp4", "video 8.mp4"]


def convert(name):
    src = ASSETS / name
    dst = OUT / (name.replace(" ", "_").replace(".mp4", "_hd.mp4"))
    inp = av.open(str(src))
    ist = inp.streams.video[0]
    rate = ist.average_rate or 30
    outp = av.open(str(dst), mode="w", options={"movflags": "+faststart"})
    ost = outp.add_stream("libx264", rate=rate)
    tb = Fraction(1, 1) / Fraction(rate)
    ost.codec_context.time_base = tb
    ost.width, ost.height, ost.pix_fmt = W, H, "yuv420p"
    ost.options = {"crf": "21", "preset": "slow", "profile": "high", "tune": "film"}
    i = 0
    for frame in inp.decode(video=0):
        nf = frame.reformat(width=W, height=H, format="yuv420p", interpolation="LANCZOS")
        nf.pts = i
        nf.time_base = tb
        i += 1
        for pkt in ost.encode(nf):
            outp.mux(pkt)
    for pkt in ost.encode(None):
        outp.mux(pkt)
    outp.close(); inp.close()
    print(name, "->", dst.name, dst.stat().st_size, "bytes")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    names = sys.argv[1:] or SRC
    for n in names:
        convert(n)
