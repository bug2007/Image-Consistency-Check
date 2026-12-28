# image-consistency-check

A Claude Code skill that compares generated or edited images with real reference photos, fixes them with Antigravity CLI (`agy`), and verifies the result.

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

## How to use it

Start a new Claude Code chat in the cloned folder and send this. **The folder paths are only examples**: your folders can be anywhere, so change them to yours.

```
Read SKILL.md in this folder and follow it.
The original photos are in: C:\Users\YOUR-NAME\Downloads\originals
The mockups to check are in: C:\Users\YOUR-NAME\Downloads\mockups
Don't change anything in those folders. Tell me what differs before fixing anything, and save any fix in C:\Users\YOUR-NAME\Downloads\fixed
```

## Sharing improvements

Pull the latest before changing anything. After your change, commit and push it. Pushing needs a GitHub account that the repo owner has added under **Settings → Collaborators**.

Never commit client images, passwords or keys.
