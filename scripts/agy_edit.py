"""Edit one image with Antigravity CLI (agy) and collect the result."""
import argparse, io, os, re, shutil, subprocess, sys, time, uuid
from pathlib import Path
from PIL import Image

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
    a.add_argument("--new-scene", action="store_true",
                   help="photograph the same item in a new setting; --instruction describes the setting")
    a.add_argument("--prop", action="append", default=[], type=Path,
                   help="with --new-scene: photo showing a prop to copy, such as the client's flower")
    a.add_argument("--dry-run", action="store_true", help="show the prompt without calling agy")
    args = a.parse_args()

    for p in [args.image, *args.ref, *args.prop]:
        if not p.is_file():
            sys.exit(f"Missing file: {p}")
    if 1 + len(args.ref) + len(args.prop) > 3:
        sys.exit("agy's image tool takes at most 3 photos: --image plus two --ref or --prop.")
    if args.out.exists():
        sys.exit(f"Output already exists, not overwriting: {args.out}")

    job = uuid.uuid4().hex[:6]
    args.work.mkdir(parents=True, exist_ok=True)
    names = []
    for p in [args.image, *args.ref, *args.prop]:
        name = f"{job}_{len(names)}_{p.name}"
        shutil.copy2(p, args.work / name)
        names.append(name)

    product, props = names[:len(args.ref) + 1], names[len(args.ref) + 1:]
    refs = f" Reference images, to copy the real details from: {', '.join(product[1:])}." if product[1:] else ""
    prompt = (
        "Use only your image generation tool. Do not run any shell or terminal command, and do not copy, "
        f"move or verify files. Edit the image {names[0]} in this folder.{refs} Change: {args.instruction} "
        "Change nothing else: keep the background, lighting and framing. "
        "After generating, reply with the full path of the generated file and stop."
    )
    if args.new_scene:
        prompt = (
            "Use only your image generation tool. Do not run any shell or terminal command, and do not copy, "
            f"move or verify files. {names[0]} is a real photo of a product.{refs} "
            f"{f'{chr(44).join(props)} show a prop, not the product: copy that exact flower, not the jewellery or skin in them. ' if props else ''}"
            f"Create a new, realistic square product photograph of exactly that product. Scene: {args.instruction} "
            "The product must be identical to the photos: same parts, the same number of each, same shapes, "
            "sizes relative to each other, order, stones, colour and clasp. Add nothing to it and remove nothing. "
            "It must look like an unretouched camera photograph, with natural shadows and slight imperfections, "
            "not a 3D render. After generating, reply with the full path of the generated file and stop."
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
    size, bytes_ = save_jpg(image, args.out, args.max_kb)
    print(f"Saved {args.out} ({size[0]}x{size[1]}, {bytes_ / 1000:.0f} KB)")
    if size != (args.size, args.size):
        print(f"WARNING: expected {args.size}x{args.size}. It was not enlarged.")
    if bytes_ > args.max_kb * 1000:
        print(f"WARNING: still over {args.max_kb} KB.")
    print("Now open the image and check it; agy finishing does not mean the change is right.")


if __name__ == "__main__":
    main()
