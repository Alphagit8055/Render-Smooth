import av, io, json, zipfile, pathlib
from PIL import Image
ASSETS = pathlib.Path(__file__).resolve().parents[2] / "assets"
OUT = pathlib.Path("/tmp/build_rs31/themes.pak")
FPS, W, H = 20, 640, 360
VIDEOS = {  # theme id -> source video
    "shadow": "video.mp4", "six_eyes": "video 2.mp4", "venom": "video 3.mp4",
    "crimson": "video 4.mp4", "violet": "video 5.mp4", "golden": "video 6.mp4",
    "void": "video 7.mp4", "ember": "video 8.mp4",
}
manifest = {"fps": FPS, "width": W, "height": H, "frames": {}}
with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_STORED) as zf:
    for tid, src in VIDEOS.items():
        c = av.open(str(ASSETS / src))
        n = 0
        for frame in c.decode(video=0):
            k = int(frame.time * FPS + 1e-6)
            if k < n:
                continue
            while n <= k:
                im = frame.to_image().convert("RGB").resize((W, H), Image.Resampling.BILINEAR)
                buf = io.BytesIO()
                im.save(buf, format="JPEG", quality=70, optimize=False)
                zf.writestr(f"{tid}/{n:05d}.jpg", buf.getvalue())
                n += 1
        c.close()
        manifest["frames"][tid] = n
        print(tid, src, n, "frames")
    zf.writestr("manifest.json", json.dumps(manifest))
print("pak", OUT.stat().st_size, "bytes")
