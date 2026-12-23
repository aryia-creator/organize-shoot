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

**To copy the path on a Mac:** right-click the folder, hold Option, and choose Copy as Pathname.
**On Windows:** hold Shift, right-click the folder, and choose Copy as path.

The first time, Claude asks to download a few free tools. Say yes. It takes about a minute.

## What happens

1. **It watches every clip it can open.** It pulls pictures from start to finish and looks at all of them. It tells you about any file it could not open.
2. **It shows you a plan.** If it is not sure about a file, it asks.
3. **You say yes.** Nothing is copied before that.
4. **It copies your files** into a new `Media` folder and checks every copy against its original.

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
- **It needs free tools,** Python and FFmpeg. If one is missing, Claude asks before it installs anything.
- **Raw camera files** (BRAW, R3D) are not opened. Claude lists them and asks you where they go.
- **It can stop and carry on.** If your computer goes to sleep, type `/organize-shoot` with the same folder again. It finds its notes and carries on.
- **Keep your originals** until the project is done and backed up.
- **Google Drive, Dropbox or LucidLink?** Use the folder on your computer, make it available offline first, and pause syncing while it copies. Nothing else should change the folder during the copy. The final check cannot see changes made after it. Not sure? Ask Claude to check the copies again.

## If the install does not work

1. Click the green **Code** button at the top of this page, then **Download ZIP**, and unzip it.
2. Rename the unzipped folder to `organize-shoot`.
3. Put it in the `.claude/skills` folder inside your home folder. Make the `skills` folder if it is not there. On a Mac, press Command + Shift + Period to see hidden folders.
4. Check that `SKILL.md` sits right inside `.claude/skills/organize-shoot`.
5. Start a new chat.

## For Claude: how to install this

Put this whole repo in the user's personal skills folder, so that this file exists:

- Mac: `~/.claude/skills/organize-shoot/SKILL.md`
- Windows: `%USERPROFILE%\.claude\skills\organize-shoot\SKILL.md`

Use `git clone`. If git is missing, download `https://github.com/aryia-creator/organize-shoot/archive/refs/heads/main.zip`, unzip it, and rename `organize-shoot-main` to `organize-shoot`. Do not copy only `SKILL.md`: the `scripts` folder must be there too. If an older copy is already there, update it. If the user changed files in it, ask first. Check that `scripts` holds five files: `common.py`, `setup.py`, `frames.py`, `copy_files.py` and `shot_list.py`. Do not run the skill yet. Then tell the user to start a new chat and type `/organize-shoot` with their folder path.
