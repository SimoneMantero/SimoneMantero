"""Turn tools/photo.jpg into a grid of square brightness levels (data/portrait.json).

Run once, locally (needs ffmpeg). The daily GitHub Action only reads the JSON.

    python3 tools/make_portrait.py [path/to/photo.jpg]

The photo itself is git-ignored: only the square grid is published.
"""
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PHOTO = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "tools" / "photo.jpg"
OUT = ROOT / "data" / "portrait.json"

N = 44                      # grid is N x N squares
CROP = "933:933:133:440"    # w:h:x:y of the head-and-shoulders square in the photo
LEVELS = 5                  # 0 = empty, 1..4 = darker to brighter red, -1 = faint
CHIN = 33                   # first grid row below the chin


def main():
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(PHOTO),
         "-vf", f"crop={CROP},scale={N}:{N}:flags=area",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        check=True, capture_output=True).stdout
    px = [raw[i:i + 3] for i in range(0, len(raw), 3)]

    # Background colour = average of the top-left and top-right corners.
    corners = [px[0], px[N - 1], px[N], px[2 * N - 1]]
    bg = [sum(c[k] for c in corners) / len(corners) for k in range(3)]
    bg_lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]

    ink, lums = [], []
    for r, g, b in px:
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        dark = max(0.0, 1 - lum / bg_lum)          # hair, glasses, shadows
        warm = max(0.0, (r - b) - (bg[0] - bg[2])) / 90  # skin tone
        ink.append(dark * 1.6 + warm * 0.5)
        lums.append(lum)

    # Cells that differ enough from the background form the figure. Inside it
    # the shade follows brightness, like a lit face: skin glows, hair and
    # glasses stay dark. Levels are split by quantile so each shade is used.
    # Shades are measured on the head only; the shoulders below CHIN fade out
    # so the light-coloured sweater does not outshine the face.
    figure = [v > 0.10 for v in ink]
    on = sorted(lums[i] for i in range(CHIN * N) if figure[i])
    cuts = [on[int(len(on) * q)] for q in (0.22, 0.45, 0.70)]
    grid = []
    for y in range(N):
        row = []
        for x in range(N):
            i = y * N + x
            v = 1 + sum(lums[i] > c for c in cuts) if figure[i] else 0
            if y >= CHIN and v:
                v = -1          # shoulders: drawn faint in both themes
            row.append(v)
        grid.append(row)

    OUT.write_text(json.dumps({"size": N, "grid": grid}))
    for row in grid:
        print("".join(" .:o#"[v] for v in row))


if __name__ == "__main__":
    main()
