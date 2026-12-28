"""Edit one image with Antigravity CLI (agy) and collect the result."""
import argparse, io, os, re, shutil, subprocess, sys, time, uuid
from pathlib import Path
from PIL import Image, ImageChops, ImageFilter, ImageOps

HOME = Path.home()
BRAIN = HOME / ".gemini" / "antigravity-cli" / "brain"
EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def find_agy():
    found = shutil.which("agy")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    for p in ([Path(local) / "agy" / "bin" / "agy.exe"] if local else []) + [HOME / ".local" / "bin" / "agy"]:
        if p.exists():
            return str(p)
    sys.exit("agy not found. See README.md for installation.")


def generated(output, since):
    """The image agy named in its reply; otherwise the newest one it made during this run."""
    for text in re.findall(r"[^\s\[\]()`'\"]*brain[\\/][^\[\]()`'\"\n]*?\.(?:jpe?g|png|webp)", output):
        p = Path(re.sub(r"^file:/*(?=[A-Za-z]:)|^file://", "", text))
        if p.is_file() and p.stat().st_mtime >= since:
            return p
    new = [p for p in BRAIN.rglob("*")
           if p.suffix.lower() in EXTS and ".tempmediaStorage" not in p.parts and p.stat().st_mtime >= since]
    return max(new, key=lambda p: p.stat().st_mtime) if new else None


def merge(original, edited, threshold=24, max_changed=0.25):
    """Paste only the changed area of a smaller generated image onto the full-size original.

    Returns (image, share_changed). image is None when merging would be unsafe: a different shape,
    or so much changed that the generator probably moved or redrew the whole picture.
    """
    if abs(original.width / original.height - edited.width / edited.height) > 0.01:
        return None, 1.0
    big = edited.resize(original.size, Image.LANCZOS)
    soft = ImageFilter.GaussianBlur(3)  # ignore differences that come only from resampling
    r, g, b = ImageChops.difference(original.filter(soft), big.filter(soft)).split()
    diff = ImageChops.lighter(ImageChops.lighter(r, g), b)
    mask = diff.point(lambda v: 255 if v > threshold else 0).resize((512, 512), Image.BOX)
    mask = mask.point(lambda v: 255 if v > 64 else 0)  # drop isolated specks
    share = mask.histogram()[255] / (512 * 512)
    if share > max_changed:
        return None, share
    mask = mask.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(3))
    return Image.composite(big, original, mask.resize(original.size, Image.BILINEAR)), share


def save_jpg(im, out, max_kb):
    for quality in range(95, 45, -5):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality)
        if buf.tell() <= max_kb * 1000:
            break
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(buf.getvalue())
    return im.size, buf.tell()


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--image", required=True, type=Path)
    a.add_argument("--ref", action="append", default=[], type=Path)
    a.add_argument("--instruction", required=True)
    a.add_argument("--out", required=True, type=Path)
    a.add_argument("--work", type=Path, default=HOME / "Downloads" / "agy-work")
    a.add_argument("--size", type=int, default=2048, help="expected width and height")
    a.add_argument("--max-kb", type=int, default=500)
    a.add_argument("--timeout", type=int, default=8, help="minutes to give agy (default 8)")
    a.add_argument("--no-merge", action="store_true", help="keep agy's image as it is")
    a.add_argument("--dry-run", action="store_true", help="show the prompt without calling agy")
    args = a.parse_args()

    for p in [args.image, *args.ref]:
        if not p.is_file():
            sys.exit(f"Missing file: {p}")
    if args.out.exists():
        sys.exit(f"Output already exists, not overwriting: {args.out}")

    job = uuid.uuid4().hex[:6]
    args.work.mkdir(parents=True, exist_ok=True)
    names = []
    for p in [args.image, *args.ref]:
        name = f"{job}_{len(names)}_{p.name}"
        shutil.copy2(p, args.work / name)
        names.append(name)

    refs = f" Reference images, to copy the real details from: {', '.join(names[1:])}." if names[1:] else ""
    prompt = (
        "Use only your image generation tool. Do not run any shell or terminal command, and do not copy, "
        f"move or verify files. Edit the image {names[0]} in this folder.{refs} Change: {args.instruction} "
        "Change nothing else: keep the background, lighting and framing. "
        "After generating, reply with the full path of the generated file and stop."
    )
    if args.dry_run:
        print(prompt)
        return

    start = time.time()
    try:
        run = subprocess.run(
            [find_agy(), "--mode", "accept-edits", "--sandbox", "--print-timeout", f"{args.timeout}m", "-p", prompt],
            cwd=args.work, stdin=subprocess.DEVNULL, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=args.timeout * 60 + 120)
        output, timed_out = (run.stdout or "") + (run.stderr or ""), False
    except subprocess.TimeoutExpired:
        output, timed_out = "", True
    timed_out = timed_out or time.time() - start >= args.timeout * 60
    result = generated(output, start - 1)  # agy may have made the image before running out of time
    if not result:
        print(output[-2000:])
        if timed_out:
            sys.exit(f"Time ran out after {args.timeout} minutes and no image was made. "
                     f"Run again with a longer limit, e.g. --timeout {args.timeout * 2}.")
        sys.exit("No new image was made. If a permission was refused, show the command to the user.")
    if timed_out:
        print("WARNING: agy ran out of time. The image may be unfinished, so check it carefully.")

    image = Image.open(result).convert("RGB")
    original = ImageOps.exif_transpose(Image.open(args.image)).convert("RGB")
    if not args.no_merge and image.width < original.width:
        merged, share = merge(original, image)
        if merged is None:
            print(f"WARNING: {share:.0%} of the picture differs, so it was not merged into the original.")
        elif share == 0:
            print("WARNING: no visible change was found. Check that the edit really happened.")
            image = merged
        else:
            print(f"Merged the changed area ({share:.1%}) into the full-size original. "
                  "Check the edges, and that nothing agy changed is missing.")
            image = merged
    size, bytes_ = save_jpg(image, args.out, args.max_kb)
    print(f"Saved {args.out} ({size[0]}x{size[1]}, {bytes_ / 1000:.0f} KB)")
    if size != (args.size, args.size):
        print(f"WARNING: expected {args.size}x{args.size}.")
    if bytes_ > args.max_kb * 1000:
        print(f"WARNING: still over {args.max_kb} KB.")
    print("Now open the image and check it; agy finishing does not mean the change is right.")


if __name__ == "__main__":
    main()
