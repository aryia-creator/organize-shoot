# /organize-shoot

A free Claude Code skill that turns one messy shoot folder into five clean ones.

Claude looks at pictures from every clip, works out what each one shows, then sorts and names copies of your files. Your originals stay where they are.

## Install it

Open Claude Code and paste this:

```
Install this skill so it works in every project: https://github.com/aryia-creator/organize-shoot
```

Then start a new chat. If `/organize-shoot` does not show up, type `/reload-skills`.

## Use it

Type this, with the path to your own folder:

```
/organize-shoot /path/to/your/shoot
```

On a Mac, right-click the folder, hold Option, and choose Copy as Pathname. On Windows, right-click it and choose Copy as path.

## What happens

1. **It watches every clip.** It pulls pictures from start to finish and looks at all of them.
2. **It shows you a plan.** If it is not sure about a file, it asks.
3. **You say yes.** Nothing is copied before that.
4. **It copies your files** into a new `Media` folder and checks that every copy matches.

```
Media/
  01 A-Roll          people talking
  02 B-Roll          other shots, drone
  03 Audio           mics, music
  04 Photos          photos, logos
  05 Final Exports   finished edits
Shot List.xlsx       what happens in each clip, and when
```

Now bring those five folders into Premiere. Each one becomes a bin.

## Good to know

- **Start with a small shoot.** Long shoots take longer and use more of your Claude plan.
- **You need free space.** It makes copies, so a 100 GB shoot needs about 100 GB free.
- **Run it on your own computer.** Pick Local in the Claude desktop app, not a cloud session. The cloud cannot see your folders.
- **It cannot hear.** Names come from what Claude sees, not from what people say.
- **It needs two free tools,** FFmpeg and Python (with Pillow). If one is missing, Claude asks before it installs anything.
- **Google Drive, Dropbox or LucidLink?** Use the folder on your computer, and make it available offline first.

## Install it by hand

Mac:

```bash
git clone https://github.com/aryia-creator/organize-shoot ~/.claude/skills/organize-shoot
```

Windows (PowerShell):

```powershell
git clone https://github.com/aryia-creator/organize-shoot "$HOME\.claude\skills\organize-shoot"
```
