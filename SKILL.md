---
name: image-consistency-check
description: Check generated or edited images against real reference photos for any change to the subject itself (shape, parts, counts, pattern, colour, text), then fix wrong ones with Antigravity CLI (agy) or Gemini and verify the result. Use this whenever someone wants product mockups, AI-generated photos or edited images compared with originals, asks "do these look the same?", wants an image corrected to match a reference, or mentions product consistency, mockup QA or checking Gemini output, even if they don't say "consistency check".
---

# Image consistency check

The goal is that every image shows the subject exactly as the real reference does. A wrong product on a live store means refunds and complaints, so a quick look is not enough.

## Before starting

Ask for what can't be worked out from the files:

- Where are the real references, and where are the images to check?
- Is there a list (spreadsheet) that is the source of truth for names and variants?
- Required output: pixel size, format, maximum file size, file naming.
- What may differ? By default background, lighting, shadows, angle and placement don't count; anything about the subject does.

Reference and source folders are read-only. Work on copies.

## Which reference wins

Real photos of the object (especially worn or in use) beat studio shots, which can be low resolution, retouched or AI-made. Before saying there is no reference, search every folder, including photos without an ID in the name. A file in a "lifestyle" folder may itself be generated: check it against the originals before trusting it.

## Checking

Work in batches (one category at a time). Report a batch only after every item in it has been compared at full resolution, part by part. Then wait for the go-ahead before the next batch.

For each item:

- **Count** everything countable (links, stones, motifs, beads, rows), including plain ones. Count each side separately.
- **Shape and pattern** of each part, and proportions and scale between parts.
- **Colour, material and finish.**
- **Functional parts** (clasps, hinges, handles, straps, ports): present, the right type, and physically connected. Something threaded must actually be threaded.
- **Backs and ends**, not only the front.
- **Text and stamps:** look for nonsense lettering and invented marks.
- **Agreement between shots:** every image of one item must show the same item, including other products appearing alongside it.

If the highest count found in any real photo is higher than in the image, the image is wrong. Say plainly what could not be verified, and why.

Show differences as images: `python scripts/check_images.py compare --out sheet.jpg "real=a.jpg" "mockup=b.jpg"` (add `--crop 0.3,0.2,0.7,0.6` to zoom).

## Fixing with agy

```
python scripts/agy_edit.py --image wrong.jpg --ref real.jpg --instruction "..." --out fixed.jpg
```

The script copies the files into a work folder, runs `agy` there without switching off permission prompts, collects the new image and reports its size. agy usually returns a smaller image than the original. Tell the person; do not enlarge it or paste parts of it onto the original unless they ask. It never overwrites an existing output. One-time setup is in README.md.

Image files are sent to Google, so use only photos the person is allowed to share.

agy only makes 1024 px images (its image tool has no size setting, so asking for more does not help). When a larger size is required, write the instructions and have the person run them in the Gemini app, then verify the results here.

agy may change parts it was told to leave alone, so compare the whole image after every fix, not only the part you asked for.

Writing instructions that work:

- One image and one change at a time. Say exactly what must stay unchanged.
- Name the wrong result you don't want ("no hexagonal settings, no single centre hole"), not only the right one.
- Attach a large close-up crop of the real detail.
- If small edits keep failing: first remove the object completely, then add it again from the reference.
- If counts keep coming out wrong: start from the real photo and change only the background.
- Cap retries (about 3), then show the person the options.

The generator may report success when nothing changed. Always look at the new file.

## Verifying a fixed batch

```
python scripts/check_images.py verify --original OLD --fixed NEW --size 2048 --max-kb 500
```

Check that names are unchanged, only the intended files changed, and format and size are right. Then inspect each changed image up close for the requested change and for anything else that moved. The person approves before anything replaces live images.

## Learning from corrections

Pull the latest version of this repo, then read LESSONS.md before starting. When the person corrects you, add the lesson there: what went wrong, why, and what to do instead. Keep it general, with no client names, passwords or personal file paths. Offer to commit and push it so others get it, and let the person decide.
