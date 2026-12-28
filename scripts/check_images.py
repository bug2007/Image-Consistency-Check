"""compare: labelled side-by-side sheet. verify: check a fixed folder against the original."""
import argparse, hashlib, sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageOps

EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def compare(args):
    cells = []
    for item in args.images:
        label, sep, path = item.partition("=")
        path = path if sep else item
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        if args.crop:
            x0, y0, x1, y1 = (float(v) for v in args.crop.split(","))
            im = im.crop((int(x0 * im.width), int(y0 * im.height), int(x1 * im.width), int(y1 * im.height)))
        im = ImageOps.contain(im, (900, 900), Image.LANCZOS)
        cells.append((label if sep else Path(path).name, im))
    sheet = Image.new("RGB", (910 * len(cells), 950), "white")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=30)
    for i, (label, im) in enumerate(cells):
        draw.text((910 * i + 8, 8), label, fill="black", font=font)
        sheet.paste(im, (910 * i, 50))
    sheet.save(args.out, quality=92)
    print(args.out)


def files(folder):
    return {p.relative_to(folder).as_posix(): p for p in folder.rglob("*") if p.suffix.lower() in EXTS}


def verify(args):
    old, new = files(args.original), files(args.fixed)
    digest = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    changed = [n for n in sorted(old.keys() & new.keys()) if digest(old[n]) != digest(new[n])]
    problems = [f"missing: {n}" for n in sorted(old.keys() - new.keys())]
    problems += [f"unexpected: {n}" for n in sorted(new.keys() - old.keys())]
    for name, path in sorted(new.items()):
        with Image.open(path) as im:
            if args.size and im.size != (args.size, args.size):
                problems.append(f"size {im.width}x{im.height}: {name}")
            if im.format != "JPEG":
                problems.append(f"not JPEG ({im.format}): {name}")
        if args.max_kb and path.stat().st_size > args.max_kb * 1000:
            problems.append(f"over {args.max_kb} KB: {name}")
    print(f"original {len(old)}, fixed {len(new)}, changed {len(changed)}")
    for name in changed:
        print("  changed:", name)
    for p in problems:
        print("  PROBLEM", p)
    sys.exit(1 if problems else 0)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    sub = a.add_subparsers(required=True)
    c = sub.add_parser("compare")
    c.add_argument("images", nargs="+", help="path or label=path")
    c.add_argument("--out", required=True)
    c.add_argument("--crop", help="x0,y0,x1,y1 as fractions")
    c.set_defaults(run=compare)
    v = sub.add_parser("verify")
    v.add_argument("--original", required=True, type=Path)
    v.add_argument("--fixed", required=True, type=Path)
    v.add_argument("--size", type=int)
    v.add_argument("--max-kb", type=int)
    v.set_defaults(run=verify)
    args = a.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
