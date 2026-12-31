# Mockup Canvas

A local app for making product mockups from real photos and reviewing them side by side, plus a Claude Code skill that checks mockups for product consistency.

- **Claude** describes each product from its photos, sorts unnamed photos and lists differences in a mockup.
- **Antigravity CLI (`agy`)** or the **Gemini app** draws the mockup.
- **You** compare, then approve or reject. Nothing is approved automatically.

It was built for jewellery: the product descriptions and photo matching are worded for it.

## One-time setup (Windows)

Run every command below in **PowerShell** (open the Start menu, type `PowerShell`, press Enter). Any folder is fine unless a step says otherwise. You don't need to run it as administrator.

1. Install Git:

   ```powershell
   winget install --id Git.Git -e
   ```

2. Install Python 3:

   ```powershell
   winget install --id Python.Python.3.13 -e
   ```

3. Close PowerShell, open it again, then install Pillow:

   ```powershell
   python -m pip install pillow
   ```

4. Clone the repo:

   ```powershell
   git clone https://github.com/bug2007/Image-Consistency-Check.git
   ```

5. Install `agy`:

   ```powershell
   irm https://antigravity.google/cli/install.ps1 | iex
   ```

6. Close PowerShell, open it again, then make the work folder and start `agy` in it:

   ```powershell
   mkdir "$HOME\Downloads\agy-work"; cd "$HOME\Downloads\agy-work"; agy
   ```

   Sign in, answer yes to trusting **this folder**, and leave permissions on the default. Type `/exit` to close `agy`.

7. Install Claude Code, needed by the app and the skill, then run `claude` once and type `/login`:

   ```powershell
   winget install --id Anthropic.ClaudeCode -e
   ```

The app uses your own Claude and Google plans and their limits.

## Start the app

In the cloned folder, double-click `start.bat`, or run:

```powershell
.\start.bat
```

A terminal window opens and your browser shows the canvas. Keep the window open; press **Ctrl+C** in it to stop. The app only listens on your own computer.

## Add your photos

Click **Choose folders** to give folder paths, or use the three boxes (drop folders or files; clicking picks files):

| Box | What goes in |
|---|---|
| **Original photos** | Real photos named with the product ID, such as `ABC-RING-001-1.jpg` |
| **Mockups** | Pictures to review, named with the product ID, such as `ABC-RING-001_product.jpg` |
| **Extra photos** | Photos without IDs. Choose a category, click **Find matching photos** and confirm each suggestion |

Products are grouped by category, taken from the first two parts of the ID.

## Make mockups

**With `agy`:** tick products and click **Generate selected**. Claude writes a description of only what the photos show, `agy` draws a 1024 x 1024 picture and Claude lists differences it sees. **Cancel** stops it. It stops by itself when the image quota runs out.

**With the Gemini app:** click **Copy prompt** beside a product, or tick products and click **Copy prompts for selected** (up to 4 at a time). Click **Open photos folder**, drag the photos into Gemini and paste the prompt. The prompt asks Gemini to save the picture where the canvas picks it up; if it cannot, download it, name it with the product ID and drop it on **Mockups**.

**Style** sets the look, the surfaces (each product ID gets its own) and an optional flower or prop photo.

## Review

Click a picture to compare it with the originals at full size.

- **Approve and save** writes a JPG to your save folder.
- **Reject and remove** takes it off the canvas. The app's own copies go to the Recycle Bin; files in folders you pointed it at are not touched. The next prompt for that product includes a correction, from your comment or from Claude.

Settings, descriptions and generated pictures are kept in `Downloads\image-canvas-data`. Your original photos are never changed.

## Use the consistency check without the app

Start a new Claude Code chat in the cloned folder and send this, with your own paths:

```
Read SKILL.md in this folder and follow it.
The original photos are in: C:\Users\YOUR-NAME\Downloads\originals
The mockups to check are in: C:\Users\YOUR-NAME\Downloads\mockups
Don't change anything in those folders. Tell me what differs before fixing anything, and save any fix in C:\Users\YOUR-NAME\Downloads\fixed
```

## Tests

```powershell
python -B app/test_server.py
```

## Sharing improvements

Pull the latest before changing anything. After your change, commit and push it. Pushing needs a GitHub account that the repo owner has added under **Settings → Collaborators**.

Never commit client images, passwords or keys.
