#!/usr/bin/env python3
"""Assemble the V2 cut: python video/assemble.py <clips_dir> [-o out.mp4] [--font <ttf>]"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

DEFAULT_FONT = Path("/home/laphat/.local/share/fonts/th-sarabun/THSarabunNew.ttf")
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm")
AUDIO_EXT = (".m4a", ".mp3", ".wav")
ROWS, MAX_S = 20, 300.0


def find(folder, stem, exts):
    return next((p for e in exts if (p := folder / (stem + e)).exists()), None)


def scan(folder):
    """One (row, video, caption, audio) tuple per row; missing rows are skipped with a warning."""
    items = []
    for row in range(1, ROWS + 1):
        stem = f"{row:02d}"
        video = find(folder, stem, VIDEO_EXT)
        if not video:
            print(f"warning: row {row} has no clip, skipped", file=sys.stderr)
            continue
        items.append((row, video, find(folder, stem, (".txt",)), find(folder, stem, AUDIO_EXT)))
    return items


def probe(path, *args):
    return subprocess.run(["ffprobe", "-v", "error", *args, "-of", "csv=p=0", str(path)],
                          check=True, capture_output=True, text=True).stdout.strip()


def esc(path):  # escape a path for an ffmpeg filter option value
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def render(item, font, dur, out):
    _, video, caption, audio = item
    vf = "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30"
    if caption:
        vf += (f",drawtext=fontfile='{esc(font)}':textfile='{esc(caption)}':fontsize=64:fontcolor=white"
               ":box=1:boxcolor=black@0.6:boxborderw=12:x=(w-text_w)/2:y=h-text_h-60")
    # input 1 is the audio source: the narration file, the clip itself, or silence
    if audio:
        a_in = ["-i", str(audio)]
    elif probe(video, "-select_streams", "a", "-show_entries", "stream=index"):
        a_in = ["-i", str(video)]
    else:
        a_in = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    # apad + -t pins audio to the video length (pads short narration, trims long)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), *a_in, "-map", "0:v:0", "-map", "1:a:0",
                    "-vf", vf, "-af", "aresample=48000,apad", "-ac", "2", "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "192k",
                    str(out)], check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips_dir", type=Path)
    ap.add_argument("-o", "--output", type=Path, default=Path("out.mp4"))
    ap.add_argument("--font", type=Path, default=DEFAULT_FONT)
    args = ap.parse_args()
    items = scan(args.clips_dir)
    if not items:
        sys.exit("error: no clips found")
    if any(i[2] for i in items) and not args.font.exists():
        sys.exit(f"error: font not found: {args.font}")
    total = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        segs = []
        for item in items:
            dur = float(probe(item[1], "-show_entries", "format=duration"))
            total += dur
            print(f"row {item[0]:02d}  {dur:7.2f} s  {item[1].name}")
            seg = Path(tmp) / f"{item[0]:02d}.mp4"
            render(item, args.font, dur, seg)
            segs.append(seg)
        lst = Path(tmp) / "list.txt"
        lst.write_text("".join(f"file '{s}'\n" for s in segs))
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-c", "copy", "-movflags", "+faststart", str(args.output)], check=True)
    print(f"total    {total:7.2f} s  -> {args.output}")
    if total > MAX_S:
        sys.exit(f"error: over the limit by {total - MAX_S:.2f} s")


if __name__ == "__main__":
    main()
