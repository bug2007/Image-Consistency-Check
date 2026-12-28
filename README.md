# image-consistency-check

A Claude Code skill that compares generated or edited images with real reference photos, fixes them with Antigravity CLI (`agy`), and verifies the result.

## One-time setup (Windows, PowerShell)

1. Install Git, Python 3 and Pillow:

   ```powershell
   pip install pillow
   ```

2. Clone this repo with GitHub Desktop: **File → Clone repository → URL**, paste `https://github.com/bug2007/Image-Consistency-Check.git`, and set **Local path** to this folder, so Claude Code finds the skill (use your own Windows user name):

   ```
   C:\Users\YOUR-NAME\.claude\skills\image-consistency-check
   ```

3. Install `agy`, then open a new terminal:

   ```powershell
   irm https://antigravity.google/cli/install.ps1 | iex
   ```

4. Make the work folder, start `agy` in it, sign in, answer yes to trusting **this folder**, and leave permissions on the default:

   ```powershell
   mkdir "$HOME\agy-work"; cd "$HOME\agy-work"; agy
   ```

## Sharing improvements

Before changing anything, click **Fetch origin**, then **Pull origin**, in GitHub Desktop. After your change, commit it and click **Push origin**. Pushing needs a GitHub account that the repo owner has added under **Settings → Collaborators**.

Never commit client images, passwords or keys.
