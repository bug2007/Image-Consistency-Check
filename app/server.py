"""Local server for the review canvas. Listens on this computer only."""
import ctypes, hashlib, io, json, os, re, shutil, sys, threading, webbrowser
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from PIL import Image, ImageOps
import generate, match

STATIC = Path(__file__).parent / "static"
SETS = ("original", "mockup")
EARLIER = {"mockup": ("old", "new")}   # mockups were two sets before; their files and folders still count
ALL_SETS = SETS + ("extra",)     # extra: unsorted photos to be matched to products
EXTS = {".jpg", ".jpeg", ".png", ".webp"}
SIZES = (400, 2400)
MAX_UPLOAD = 50_000_000
BATCH = 4       # products in one Gemini message: 2 photos each and the flower stay within its 10 images
CODE = re.compile(r"(?<![A-Z])[A-Z]{3}(?:-[A-Z0-9]+?)*?-\d{3}(?!\d)", re.I)
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css"}


def product_code(name):
    """The product ID inside a file name, e.g. NEC-WOM-GLD18-004, or None."""
    m = CODE.search(Path(name).stem)
    return m.group(0).upper() if m else None


def version(path):
    st = path.stat()
    return f"{st.st_mtime_ns:x}-{st.st_size:x}"


def properties(path):
    """What File Explorer shows when the pointer rests on a photo."""
    with Image.open(path) as im:
        width, height = im.size
    return {"type": f"{path.suffix[1:].upper()} File", "width": width, "height": height, "bytes": path.stat().st_size}


def inside(path, folder):
    return path == folder or folder in path.parents


def as_jpeg(path):
    """A JPEG's own bytes, untouched; anything else converted at high quality."""
    data = path.read_bytes()
    with Image.open(io.BytesIO(data)) as im:
        if im.format == "JPEG":
            return data
        rgb = ImageOps.exif_transpose(im).convert("RGB")
    buf = io.BytesIO()
    rgb.save(buf, "JPEG", quality=97, subsampling=0)
    return buf.getvalue()


def recycle(path):
    """Moves a file to the Windows Recycle Bin. False if that was not possible."""
    if os.name != "nt":
        return False

    class Operation(ctypes.Structure):
        _fields_ = [("window", wintypes.HWND), ("action", wintypes.UINT), ("source", wintypes.LPCWSTR),
                    ("target", wintypes.LPCWSTR), ("flags", wintypes.WORD), ("aborted", wintypes.BOOL),
                    ("mappings", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]

    # 3 = delete; the flags mean: allow undo (Recycle Bin), no questions, no error boxes, no progress.
    operation = Operation(None, 3, f"{path}\0", None, 0x40 | 0x10 | 0x400 | 0x4, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(operation)) == 0 and not operation.aborted


class Library:
    """The folders, the images found in them and the review decisions."""

    def __init__(self, data, ask=match.ask_claude, draw=generate.draw, recycle=recycle):
        self.recycle = recycle
        self.ask, self.job, self.stop = ask, {"running": False}, threading.Event()
        self.draw, self.queue, self.halt = draw, [], threading.Event()
        self.making = {"running": False, "code": "", "step": "", "error": "", "done": 0}
        self.busy_wait = 60
        self.data = Path(data)
        self.lock = threading.RLock()
        for s in ALL_SETS:
            (self.data / "uploads" / s).mkdir(parents=True, exist_ok=True)
        (self.data / "cache").mkdir(exist_ok=True)
        (self.data / "generated").mkdir(exist_ok=True)
        self.state_file = self.data / "state.json"
        self.state = {"folders": {}, "output": str(self.data / "approved"), "reviews": {}, "codes": {},
                      "extra_folders": [], "photos": {}, "hashes": {},
                      "style": dict(generate.STYLE), "sheets": {}, "checks": {},
                      "removed": {}, "feedback": {}, "to_study": {}}
        if self.state_file.exists():
            self.state.update(json.loads(self.state_file.read_text(encoding="utf-8")))
        self.files = {}  # id -> (set, path)
        self.scan()
        for key, (s, path) in list(self.files.items()):     # rejected before rejecting removed them
            review = self.state["reviews"].get(str(path), {})
            if s == "mockup" and review.get("status") == "rejected" and review.get("v") == version(path):
                self.discard(key, review.get("comment", ""))

    def save_state(self):
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def scan(self):
        with self.lock:
            files = {}
            for s in ALL_SETS:
                names_for_set = (s, *EARLIER.get(s, ()))
                roots = [self.data / "uploads" / n for n in names_for_set]
                if s == "extra":
                    roots += [Path(f) for f in self.state["extra_folders"]]
                else:
                    if s == "mockup":
                        roots.append(self.data / "generated")
                    roots += [Path(self.state["folders"][n]) for n in names_for_set if self.state["folders"].get(n)]
                for root in roots:
                    for base, dirs, names in os.walk(root):
                        dirs[:] = [d for d in dirs if not d.startswith((".", "_"))]
                        for name in names:
                            if os.path.splitext(name)[1].lower() in EXTS:
                                path = Path(base) / name
                                key = hashlib.sha1(f"{s}|{path}".encode()).hexdigest()[:16]
                                files[key] = (s, path)
            self.files = files

    def content_hash(self, path):
        """Identifies a photo by its contents, so copies are only checked once."""
        v, known = version(path), self.state["hashes"].get(str(path))
        if not known or known[0] != v:
            known = self.state["hashes"][str(path)] = [v, hashlib.sha1(path.read_bytes()).hexdigest()]
            self.hashed = True
        return known[1]

    def items(self):
        """Every file as (set, path, item, product ID or None), sorted by name."""
        found = []
        for key, (s, path) in sorted(self.files.items(), key=lambda kv: (kv[1][1].name.lower(), str(kv[1][1]))):
            try:
                v = version(path)
            except OSError:
                continue
            if s == "mockup" and self.state["removed"].get(str(path)) == v:
                continue
            code = self.state["codes"].get(str(path)) or product_code(path.name)
            found.append((s, path, {"id": key, "name": path.name, "set": s, "v": v}, code))
        # A name in the extra folders only counts as a product ID if that product exists.
        known = {code for s, _, _, code in found if code and s != "extra"}
        return [(s, p, i, c if s != "extra" or c in known or str(p) in self.state["codes"] else None)
                for s, p, i, c in found]

    def unnamed(self, items):
        """Original and extra photos without a product ID, one per distinct content."""
        seen = set()
        named = {}      # size -> originals that already have a product ID
        for s, path, _, code in items:
            if code and s == "original":
                named.setdefault(path.stat().st_size, []).append(path)
        for s, path, item, code in items:
            if not code and s in ("original", "extra"):
                h = self.content_hash(path)
                # A copy of a named original needs no matching. Only same-sized files can be copies.
                if any(self.content_hash(p) == h for p in named.get(path.stat().st_size, [])):
                    continue
                if h not in seen:
                    seen.add(h)
                    yield h, path, item

    def to_check(self, items, cat):
        out = []
        for h, path, _ in self.unnamed(items):
            info = self.state["photos"].get(h, {})
            if cat not in info.get("checked", []) and match.worth_checking(info.get("kind"), cat):
                out.append((h, path))
        return out

    def view(self, cat=""):
        with self.lock:
            self.hashed = False
            items, products, unmatched, seen = self.items(), {}, [], set()
            product = lambda code: products.setdefault(code, {x: [] for x in SETS})
            for s, path, item, code in items:
                if not code:
                    if s == "mockup":
                        unmatched.append(item)
                    continue
                group = "original" if s == "extra" else s
                if group == "original":     # the same photo can sit in two folders
                    twin = (code, path.name.lower(), path.stat().st_size)
                    if twin in seen:
                        continue
                    seen.add(twin)
                if s == "mockup":
                    review = self.state["reviews"].get(str(path), {})
                    current = review.get("v") == item["v"]  # a changed file needs a new review
                    item["status"] = review.get("status", "pending") if current else "pending"
                    item["comment"] = review.get("comment", "")
                    item["differences"] = self.state["checks"].get(str(path))   # None: not compared
                product(code)[group].append(item)
            suggested = 0
            for h, path, item in self.unnamed(items):
                links = self.state["photos"].get(h, {}).get("links", {})
                placed = False
                for code, status in links.items():
                    if status != "no" and code in products:
                        entry = dict(item)
                        if status != "yes":
                            entry.update(suggest=True, sure=status == "sure")
                            suggested += 1
                        products[code]["original"].append(entry)
                        placed = True
                if not placed:
                    unmatched.append(item)
            pending = len(self.to_check(items, cat)) if cat else 0
            uploads = self.data / "uploads" / "extra"
            extras = [{"name": d.name, "source": d.name} for d in sorted(uploads.iterdir()) if d.is_dir()]
            extras += [{"name": Path(f).name, "source": f} for f in self.state["extra_folders"]]
            if self.hashed:
                self.save_state()
            folders = dict(self.state["folders"])
            folders.setdefault("mockup", folders.get("new") or folders.get("old") or "")
            return {"api": 8, "style": self.state["style"], "making": {**self.making, "waiting": len(self.queue)},
                    "folders": folders, "output": self.state["output"],
                    "extraFolders": self.state["extra_folders"], "extras": extras, "job": dict(self.job),
                    "pending": pending, "perRequest": match.PER_SHEET, "suggested": suggested,
                    "products": [{"code": c, **products[c]} for c in sorted(products)], "unmatched": unmatched}

    def start_matching(self, cat):
        with self.lock:
            if self.job["running"]:
                raise ValueError("Matching is already running")
            items = self.items()
            references = {}
            # One clear photo per product, preferring the full view (...-2) over close-ups.
            for s, path, _, code in sorted(items, key=lambda x: (not x[1].stem.endswith("-2"), x[0] != "original")):
                if code and s != "mockup" and match.category(code) == cat:
                    references.setdefault(code, path)
            todo = self.to_check(items, cat)
            if not references:
                raise ValueError(f"Add the {cat} original photos first")
            if not todo:
                raise ValueError("No new photos to check")
            self.stop.clear()
            self.job = {"running": True, "category": cat, "done": 0, "total": len(todo), "error": ""}
        thread = threading.Thread(target=self.run_matching, args=(cat, references, todo), daemon=True)
        thread.start()
        return thread

    def run_matching(self, cat, references, todo):
        matcher = None
        try:
            matcher = match.Matcher(references, self.ask)
            for i in range(0, len(todo), match.PER_SHEET):
                if self.stop.is_set():
                    break
                batch = todo[i:i + match.PER_SHEET]
                results = matcher.check([path for _, path in batch])
                with self.lock:
                    for (h, _), result in zip(batch, results):
                        if not result:
                            continue        # left out of the reply: check it again next time
                        info = self.state["photos"].setdefault(h, {"checked": [], "links": {}})
                        info["kind"] = result[0]
                        info["checked"].append(cat)
                        for code, sure in result[1].items():
                            info["links"].setdefault(code, "sure" if sure else "unsure")
                    self.save_state()
                    self.job["done"] += len(batch)
        except Exception as e:      # shown on screen; a background thread has nowhere else to report
            self.job["error"] = str(e)
        finally:
            if matcher:
                matcher.close()
            self.job["running"] = False

    def set_style(self, body):
        prop = body.get("prop", "").strip().strip('"')
        if prop:
            prop = str(Path(prop).resolve())
            if Path(prop).suffix.lower() not in EXTS or not Path(prop).is_file():
                raise ValueError(f"Flower photo not found: {prop}")
        if not body.get("surfaces", "").strip():
            raise ValueError("Give at least one surface")
        with self.lock:
            self.state["style"] = {"look": body.get("look", "").strip(), "surfaces": body["surfaces"].strip(), "prop": prop}
            self.save_state()

    def start_generating(self, codes):
        with self.lock:
            items = self.items()
            have = {p["code"] for p in self.view()["products"] if any(not i.get("suggest") for i in p["original"])}
            if self.making["running"] and self.halt.is_set():
                raise ValueError("Still cancelling, try again in a moment")
            new = [c for c in codes if c in have and c not in self.queue and c != self.making["code"]]
            if not new:
                raise ValueError("Those products have no confirmed original photos, or are already waiting")
            self.queue += new
            if self.making["running"]:
                return None
            self.halt.clear()
            self.making = {"running": True, "code": "", "step": "", "error": "", "done": 0}
        thread = threading.Thread(target=self.run_generating, daemon=True)
        thread.start()
        return thread

    def cancel_generating(self):
        with self.lock:
            self.halt.set()
            self.queue.clear()
            if self.making["running"]:
                self.making["step"] = "cancelling"
        generate.cancel()

    def run_generating(self):
        try:
            while True:
                with self.lock:
                    if self.halt.is_set() or not self.queue:
                        self.queue.clear()
                        self.making.update(running=False, code="", step="")
                        return
                    code = self.queue.pop(0)
                    self.making.update(code=code, step="starting")
                try:
                    self.make(code)
                except Exception:
                    if not self.halt.is_set():      # cancelling is not a failure
                        raise
                else:
                    self.making["done"] += 1
        except Exception as e:      # shown on screen; the rest of the queue is dropped
            with self.lock:
                left = len(self.queue)
                self.queue.clear()
                note = f" {left} more were not started." if left else ""
                self.making.update(running=False, error=f"{self.making['code']}: {e}{note}", code="", step="")

    def surface_for(self, code):
        """Products take the surfaces in turn by their ID number, so neighbours differ and a redo keeps its own."""
        surfaces = [x.strip() for x in self.state["style"]["surfaces"].splitlines() if x.strip()]
        number = re.search(r"(\d+)$", code)
        return surfaces[(int(number[1]) - 1 if number else 0) % len(surfaces)]

    def prepare(self, code, step=lambda text: None):
        """What is needed to draw one product: its originals, the photos to attach, the flower and the request."""
        with self.lock:
            product = next((p for p in self.view()["products"] if p["code"] == code), None)
            originals = [self.files[i["id"]][1] for i in product["original"] if not i.get("suggest")] if product else []
            if not originals:
                raise ValueError(f"{code} has no confirmed original photos")
        self.study_rejection(code, originals, step)         # asks Claude, so not while holding the lock
        with self.lock:
            comment = self.state["feedback"].get(code, "")
            style = dict(self.state["style"])
            surface = self.surface_for(code)
            key = " ".join(sorted(self.content_hash(p) for p in originals))
            saved = self.state["sheets"].get(code)
        prop = style["prop"] if style["prop"] and Path(style["prop"]).is_file() else ""
        limit = generate.MAX_IMAGES - (1 if prop else 0)
        if saved and saved["key"] == key and all(Path(p).is_file() for p in saved["use"]):
            sheet, use = saved["sheet"], [Path(p) for p in saved["use"]][:limit]
        else:                       # written once per product, then reused
            step("studying the original photos")
            sheet, use = generate.describe(originals, limit, self.ask)
            with self.lock:
                self.state["sheets"][code] = {"key": key, "sheet": sheet, "use": [str(p) for p in use]}
                self.save_state()
        text = generate.instruction({**style, "prop": prop}, surface, sheet, comment)
        return originals, use, prop, text

    def free_name(self, code):
        """Where the product's next mockup goes. Files here appear on the canvas."""
        out, n = self.data / "generated" / f"{code}_product.jpg", 2
        while out.exists():
            out = self.data / "generated" / f"{code}_product ({n}).jpg"
            n += 1
        return out

    def prompt(self, code):
        """The request for the Gemini app, and a folder holding just the photos to drop into it."""
        _, use, prop, text = self.prepare(code)
        folder = self.data / "for-gemini" / code
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():        # only this app's copies are in here
            old.unlink()
        for path in use:
            shutil.copy2(path, folder / path.name)
        if prop:
            shutil.copy2(prop, folder / f"flower{Path(prop).suffix}")
        out = self.free_name(code)
        return {"prompt": generate.app_prompt(text, prop, out), "files": sorted(p.name for p in folder.iterdir()),
                "folder": str(folder), "save_as": out.name, "surface": self.surface_for(code)}

    def prompt_many(self, codes):
        if not 0 < len(codes) <= BATCH:
            raise ValueError(f"Choose 1 to {BATCH} products")
        ready = [(code, *self.prepare(code)[1:]) for code in codes]    # all of them, before touching the folder
        folder = self.data / "for-gemini" / "batch"
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.iterdir():        # only this app's copies are in here
            old.unlink()
        products, prop = [], ""
        for code, use, flower, text in ready:
            prop = flower or prop
            for path in use[:2]:
                shutil.copy2(path, folder / path.name)
            products.append((code, [p.name for p in use[:2]], text, self.free_name(code)))
        if prop:
            shutil.copy2(prop, folder / f"flower{Path(prop).suffix}")
        return {"prompt": generate.batch_prompt(products, prop), "files": sorted(p.name for p in folder.iterdir()),
                "folder": str(folder)}

    def show_photos(self, code):
        if code != "batch" and code not in self.state["sheets"]:
            raise ValueError("Copy the prompt for this product first")
        os.startfile(self.data / "for-gemini" / code)

    def make(self, code):
        originals, use, prop, text = self.prepare(code, lambda step: self.making.update(step=step))
        out = self.free_name(code)
        if self.halt.is_set():
            return
        for attempt in (1, 2, 3):
            self.making["step"] = "drawing with agy"
            try:
                self.draw(use, prop, text, out)
                break
            except generate.ServiceBusy:
                if attempt == 3:
                    raise
                self.making["step"] = "waiting, the image service is busy"
                if self.halt.wait(self.busy_wait * attempt):
                    return
        with self.lock:
            self.state["feedback"].pop(code, None)
            self.forget_rejection(code)
            self.save_state()
            self.scan()
        self.making["step"] = "comparing with the originals"
        differences = generate.compare(originals, out, self.ask)
        with self.lock:
            self.state["checks"][str(out)] = differences
            self.save_state()

    def confirm(self, key, code, yes):
        with self.lock:
            links = self.state["photos"][self.content_hash(self.files[key][1])]["links"]
            if code not in links:
                raise KeyError(code)
            links[code] = "yes" if yes else "no"
            self.save_state()

    def confirm_sure(self, cat):
        with self.lock:
            for info in self.state["photos"].values():
                for code, status in info["links"].items():
                    if status == "sure" and match.category(code) == cat:
                        info["links"][code] = "yes"
            self.save_state()

    def remove_extra(self, source):
        with self.lock:
            if source in self.state["extra_folders"]:
                self.state["extra_folders"].remove(source)      # the person's folder is left alone
            else:
                uploads = self.data / "uploads" / "extra"
                folder = uploads / Path(source).name
                if not folder.is_dir() or folder.resolve().parent != uploads.resolve():
                    raise KeyError(source)
                shutil.rmtree(folder)                           # only the app's own copies
            self.save_state()
            self.scan()

    def set_folders(self, body):
        clean = lambda text: str(Path(text.strip().strip('"')).resolve())
        folders = {s: clean(body[s]) for s in SETS if body.get(s, "").strip()}
        extra = ([clean(line) for line in body["extra"].splitlines() if line.strip()]
                 if "extra" in body else self.state["extra_folders"])
        inputs = [*folders.values(), *extra]
        for folder in inputs:
            if not Path(folder).is_dir():
                raise ValueError(f"Folder not found: {folder}")
        output = Path((body.get("output") or "").strip().strip('"') or self.data / "approved").resolve()
        if any(inside(output, Path(f)) for f in inputs):
            raise ValueError("The save folder must not be inside an input folder.")
        with self.lock:
            self.state.update(folders=folders, extra_folders=list(dict.fromkeys(extra)), output=str(output))
            self.save_state()
            self.scan()

    def discard(self, key, comment):
        """Removes a rejected mockup. Only the app's own copies are recycled; a person's folders are not touched."""
        path = self.files[key][1]
        code = self.state["codes"].get(str(path)) or product_code(path.name)
        if code and comment:
            self.state["feedback"][code] = comment          # used the next time it is generated
        ours = any(inside(path.resolve(), (self.data / n).resolve()) for n in ("generated", "uploads"))
        v = version(path)
        if not (ours and self.recycle(path)):
            self.state["removed"][str(path)] = v            # gone from the canvas, the file is left as it is
        self.state["reviews"].pop(str(path), None)
        self.state["checks"].pop(str(path), None)
        del self.files[key]
        self.save_state()

    def remember_rejection(self, code, mockup, comment):
        """Keeps what is needed to word a correction later. Claude is only asked when the product is wanted again."""
        self.forget_rejection(code)
        if comment:
            self.state["feedback"][code] = comment          # used as it is if Claude cannot be asked
        else:
            found = self.state["checks"].get(str(mockup))   # already compared when it was generated
            if found:
                self.state["feedback"][code] = " ".join(found)
                return True
        folder = self.data / "rejected"
        folder.mkdir(exist_ok=True)
        copy = folder / f"{code}{mockup.suffix.lower()}"    # the mockup itself is about to be removed
        shutil.copy2(mockup, copy)
        self.state["to_study"][code] = {"file": str(copy), "comment": comment}
        return True

    def forget_rejection(self, code):
        old = self.state["to_study"].pop(code, None)
        if old:
            Path(old["file"]).unlink(missing_ok=True)       # this app's own copy

    def study_rejection(self, code, originals, step):
        waiting = self.state["to_study"].get(code)
        if not waiting or not Path(waiting["file"]).is_file():
            return
        step("working out what was wrong last time")
        comment, picture = waiting["comment"], Path(waiting["file"])
        try:
            better = generate.correction(originals, picture, comment, self.ask)
        except Exception as e:
            if not comment:
                raise ValueError(f"Claude could not look at the rejected mockup: {e}")
            better = ""                                     # the comment itself is used
        with self.lock:
            if self.state["to_study"].get(code) is waiting:     # not replaced by a newer rejection
                if better:
                    self.state["feedback"][code] = better
                self.forget_rejection(code)
                self.save_state()

    def review(self, key, status, comment):
        if status not in ("approved", "rejected", "pending"):
            raise ValueError("Unknown status")
        with self.lock:
            s, path = self.files[key]
            if s != "mockup":
                raise ValueError("Only mockups can be reviewed")
            old = self.state["reviews"].get(str(path), {})
            record = {"status": status, "comment": comment[:2000], "v": version(path),
                      "saved": old.get("saved"), "hash": old.get("hash")}
            saved = Path(record["saved"]) if record["saved"] else None
            # Only ever replace or remove a copy this app wrote and nobody has changed since.
            ours = bool(saved and saved.is_file()
                        and hashlib.sha256(saved.read_bytes()).hexdigest() == record["hash"])
            if status == "approved":
                data = as_jpeg(path)
                folder = Path(self.state["output"])
                folder.mkdir(parents=True, exist_ok=True)
                target = saved if ours and saved.parent == folder else folder / f"{path.stem}.jpg"
                n = 2
                while target.exists() and not (ours and target == saved):
                    target = folder / f"{path.stem} ({n}).jpg"
                    n += 1
                target.write_bytes(data)
                record["saved"], record["hash"] = str(target), hashlib.sha256(data).hexdigest()
            elif ours:
                saved.unlink()
                record["saved"] = record["hash"] = None
            self.state["reviews"][str(path)] = record
            learning = False
            if status == "rejected":
                code = self.state["codes"].get(str(path)) or product_code(path.name)
                if code:
                    learning = self.remember_rejection(code, path, record["comment"].strip())
                self.discard(key, record["comment"].strip())
            else:
                self.save_state()
            return {"status": status, "saved": record["saved"], "learning": learning}

    def assign(self, key, code):
        code = product_code(code)
        if not code:
            raise ValueError("That does not look like a product ID, e.g. NEC-WOM-GLD18-004")
        with self.lock:
            self.state["codes"][str(self.files[key][1])] = code
            self.save_state()

    def upload(self, s, name, data, source=""):
        name = Path(name).name
        if s not in ALL_SETS or Path(name).suffix.lower() not in EXTS:
            raise ValueError("Only JPG, PNG or WEBP images can be added")
        Image.open(io.BytesIO(data)).verify()
        folder = self.data / "uploads" / s
        if s == "extra":
            source = re.sub(r"[^\w .()'-]", "_", Path(source).name).strip(" .") or "Dropped photos"
            folder = folder / source
            folder.mkdir(exist_ok=True)
        target, n = folder / name, 2
        while target.exists() and target.read_bytes() != data:
            target = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        target.write_bytes(data)

    def preview(self, key, size):
        """A resized JPEG, made once and then read from the cache."""
        path = self.files[key][1]
        cached = self.data / "cache" / f"{key}-{version(path)}-{size}.jpg"
        if not cached.exists():
            with Image.open(path) as im:
                im.draft("RGB", (size, size))  # much faster for large camera JPEGs
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((size, size), Image.LANCZOS)
                tmp = cached.with_suffix(f".{threading.get_ident()}.tmp")
                im.save(tmp, "JPEG", quality=88)
            os.replace(tmp, cached)
        return cached.read_bytes()


def make_server(library, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, ctype="application/json", cache="no-store", filename=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            if filename:        # "Save image as" then offers the file's own name
                self.send_header("Content-Disposition", f"inline; filename*=UTF-8''{quote(filename)}")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            # Blocks websites that point their own domain at this computer.
            return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",
                                                f"localhost:{self.server.server_port}")

        def do_GET(self):
            if not self.local():
                return self.send(403, {"error": "forbidden"})
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            try:
                if url.path == "/api/state":
                    if "rescan" in query:
                        library.scan()
                    return self.send(200, library.view(query.get("category", [""])[0]))
                if url.path == "/api/info":
                    return self.send(200, properties(library.files[query["id"][0]][1]))
                if url.path == "/api/claude":
                    return self.send(200, {"status": match.claude_status()})
                if url.path.startswith("/img/"):
                    size = int(query.get("s", [SIZES[0]])[0])
                    if size == 0:       # the file itself, untouched
                        path = library.files[url.path[5:]][1]
                        kind = path.suffix.lower().lstrip(".").replace("jpg", "jpeg")
                        return self.send(200, path.read_bytes(), f"image/{kind}", "max-age=31536000, immutable", path.name)
                    if size not in SIZES:
                        raise ValueError("size")
                    return self.send(200, library.preview(url.path[5:], size), "image/jpeg",
                                     "max-age=31536000, immutable")
                name = url.path.lstrip("/") or "index.html"
                if name in ("index.html", "app.js", "style.css"):
                    return self.send(200, (STATIC / name).read_bytes(), TYPES[Path(name).suffix])
                self.send(404, {"error": "not found"})
            except (KeyError, FileNotFoundError):
                self.send(404, {"error": "not found"})
            except (ValueError, OSError) as e:
                self.send(400, {"error": str(e)})

        def change(self):
            # Other websites cannot send this header without permission, which is never given.
            if not self.local() or self.headers.get("X-Canvas") != "1":
                return self.send(403, {"error": "forbidden"})
            url = urlsplit(self.path)
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 <= length <= MAX_UPLOAD:
                    raise ValueError("File too large")
                data = self.rfile.read(length)
                if url.path == "/api/upload":
                    q = parse_qs(url.query)
                    library.upload(q["set"][0], q["name"][0], data, q.get("source", [""])[0])
                    return self.send(200, {})
                body = json.loads(data or b"{}")
                if url.path == "/api/rescan":
                    library.scan()
                elif url.path == "/api/folders":
                    library.set_folders(body)
                elif url.path == "/api/review":
                    return self.send(200, library.review(body["id"], body["status"], body.get("comment", "")))
                elif url.path == "/api/generate":
                    library.start_generating(body["codes"])
                elif url.path == "/api/prompt/batch":
                    return self.send(200, library.prompt_many(body["codes"]))
                elif url.path == "/api/prompt":
                    return self.send(200, library.prompt(body["code"]))
                elif url.path == "/api/prompt/photos":
                    library.show_photos(body["code"])
                elif url.path == "/api/generate/stop":
                    library.cancel_generating()
                elif url.path == "/api/style":
                    library.set_style(body)
                elif url.path == "/api/claude/login":
                    match.claude_login()
                elif url.path == "/api/match/start":
                    library.start_matching(body["category"])
                elif url.path == "/api/match/stop":
                    library.stop.set()
                elif url.path == "/api/match/confirm":
                    library.confirm(body["id"], body["code"], bool(body["yes"]))
                elif url.path == "/api/match/confirm-sure":
                    library.confirm_sure(body["category"])
                elif url.path == "/api/extra/remove":
                    library.remove_extra(body["source"])
                elif url.path == "/api/assign":
                    library.assign(body["id"], body["code"])
                else:
                    return self.send(404, {"error": "not found"})
                self.send(200, {})
            except KeyError:
                self.send(404, {"error": "not found"})
            except (ValueError, OSError, SyntaxError, RuntimeError) as e:
                self.send(400, {"error": str(e)})

        do_POST = do_PUT = change

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    port = int(os.environ.get("CANVAS_PORT", 3000))
    library = Library(os.environ.get("CANVAS_DATA") or Path.home() / "Downloads" / "image-canvas-data")
    try:
        server = make_server(library, port)
    except OSError:
        sys.exit(f"Port {port} is in use. Is the canvas already running?")
    url = f"http://127.0.0.1:{port}/"
    print(f"Canvas running at {url}  (press Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
