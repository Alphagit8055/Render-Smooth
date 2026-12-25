from pathlib import Path

base = Path(__file__).parent
src = (base / "glrs.py").read_text(encoding="utf-8")
marker = "# --------------------------------------------------------------------------- theme"
idx = src.index(marker)
mid = src.index("\ndef main():", idx)
head = src[:idx]
tail = src[mid:]

parts = []
for i in range(1, 6):
    parts.append((base / f"ui_part{i}.py").read_text(encoding="utf-8").rstrip() + "\n")
ui = "\n".join(parts)
out = head + ui + tail
(base / "glrs_new.py").write_text(out, encoding="utf-8")
compile(out, "glrs_new.py", "exec")
print("assembled", len(out.splitlines()), "lines")
