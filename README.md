# Soyogi

English | [日本語](docs/README.ja.md)

A Windows app that sets the speeds of case, CPU and GPU fans, either fixed or following temperatures with curves, saves them as presets, and switches them all at once.

<img src="docs/images/screenshot.png" width="839" alt="The Soyogi window: the list of fans on the left, and the two temperature curves of the case fans on the right">

## Requirements

- Windows 11 and [uv](https://docs.astral.sh/uv/), which takes care of Python 3.15 and the libraries
- The [PawnIO](https://pawnio.eu/) driver, needed to control the fans connected to the motherboard
- Administrator rights, for the resident app only. Commands such as `soyogi apply` do not need them

Turn off fan control in other software, such as AI Suite 3, Fan Control or MSI Afterburner. They would compete for the same fans.

**Use it at your own risk.** Fans that run too slowly can let your hardware overheat. Watch the temperatures after changing the settings. So far, Soyogi has been used on one PC only. Which fans can be controlled depends on what LibreHardwareMonitor supports.

## Usage

Download this repository and run the following in its folder.

```powershell
uv sync
.venv\Scripts\soyogi.exe             # Open the window (asks for administrator rights)
.venv\Scripts\soyogi-gui.exe --demo  # Try it with simulated fans, without touching the hardware
```

After `uv sync`, double-click `make-shortcut.bat` to create a shortcut in this folder that starts Soyogi without a console window. It asks whether to create one on the desktop and in the Start menu too. Run it again after moving the folder.

### Setting the speeds

Click a fan or group in the list on the left to change its settings in the edit pane on the right. Changes apply at once. The button at the top right opens and closes the edit pane.

- **Fixed**: drag the line in the graph up or down, or enter a number.
- **Curve**: the speed follows the temperature.
  - Drag points to move them, double-click to add one, and right-click to delete one. The arrow keys move the selected point by 1 (by 5 with Shift), and Delete deletes it.
  - Right-click the line between two points to choose how the speed goes from one to the other: linear, step, slow start and end, fast start, fast end or smooth. "Whole curve" in the same menu changes all the lines of the curve at once. "Step" keeps the speed until the temperature of the next point. No shape goes beyond the speeds of the two points.
  - The arrow on the button next to "Follow" chooses the temperatures to follow, such as those of the CPU, the GPU or a disk. With more than one, the highest counts.
  - The + button adds curves, up to four per fan. Each follows its own temperatures, and the one that asks for the highest speed is used. Select the curve to edit by clicking its button or its line.
  - The yellow dots in the graph show the speed each curve is asking for now, and the dotted horizontal line shows the actual speed.
  - The speed goes up when a higher temperature lasts for two readings (about 4 seconds). It goes down little by little, after the time set in "Hold speed for" (10 seconds by default) has passed. If the temperature rises again meanwhile, the time starts over. Each curve has its own time.
- **BIOS control / Driver control**: Soyogi does not control the fan.

The buttons below the graph, or Ctrl+Z and Ctrl+Y, undo and redo edits. The button to their right returns just the fans being edited to the settings saved in the preset. To return all fans, click the selected preset again. None of these affect fans whose settings stay the same. Switching to another preset clears the undo history.

Settings are restored at the next start even if you have not saved them in a preset.

### Fans, groups and presets

- Right-click a fan or a preset to rename it, among other things.
- Drag the names of fans or groups to reorder them. Dropping between rows moves them to where the line appears.
- Drop a fan on the middle of another one to make a group, whose fans are set together. You can name groups as you like.
- ▸ in a group's header opens it, so that you can set its fans one by one or drag them to other groups. Fans added to a group take over its settings.
- Headers with nothing connected are hidden automatically the first time. You can hide other fans from their right-click menu too. This only leaves them out of the list: their settings stay in effect, in the presets too. "Show hidden fans" in the menu of the icon at the top left lists them again.

### Icon menu and tray

- "Choose temperatures to show..." in the menu of the icon at the top left chooses the temperatures to show, from the CPU, GPU, motherboard and disks. Four or more are placed below the fans. Disk temperatures are updated about every 30 seconds.
- "Restart" is in the same menu and in the tray. The fans return to their original control for a moment and are set again after the start.
- Closing the window leaves Soyogi running in the tray. "Quit" in the tray returns the fans to the control they had before the start.

### Command line

```powershell
.venv\Scripts\soyogi.exe list             # List the presets
.venv\Scripts\soyogi.exe apply Busy       # Switch to a preset
.venv\Scripts\soyogi.exe status [--json]  # Show the current state
.venv\Scripts\soyogi.exe run Busy -- python render.py  # Switch only while a command runs
```

`run` restores the previous speeds when the command ends, and also when it is interrupted, for example by closing the terminal. If you change the settings by hand meanwhile, those are kept. It returns the exit code of the command.

If you turn on "Start when signing in to Windows" in the menu, `soyogi apply` can start the app without asking for administrator rights when it is not running.

Exit codes: 0 = success, 1 = failure, 2 = wrong arguments, 3 = the app is not running

## Languages

The app is in English by default. Choose another language under "Language" in the menu of the icon at the top left; it applies from the next start. The command line uses the same language. A Japanese translation is included.

Translations are in `src/soyogi/translations/<language code>.json`, with the English text as the key and the name of the language in `_language`. A new file shows up in the menu by itself.

```powershell
uv run python -m soyogi.translation_check                # report missing and unused entries, and mismatched {}
uv run python -m soyogi.translation_check --missing fr   # print the missing entries as JSON
```

## Safety

- CPU fans do not go below 30%, and pumps not below 50%. For GPU fans, the minimum is that of the driver, often 30%. To raise a minimum, quit the app and change `minimum` in `data/config.json`.
- If a speed no longer matches its setting, for example after the PC wakes from sleep, it is set again in about 10 seconds. If that does not help, ⚠ appears in the window.
- If a curve's temperature cannot be read for about 10 seconds, the curve goes to its highest speed. A ⚠ in the edit pane and yellow text in the list tell you so. For a curve that follows several temperatures, one unreadable temperature is enough.
- If the app is killed, the fans stay at the last speed that was set. Fans with curves no longer follow the temperature either.

## Where files are stored

Settings and logs are stored in `data/` in this folder. The app creates no files elsewhere, except for the shortcuts you ask for. Starting at sign-in registers a task named `Soyogi` in the Windows Task Scheduler, which goes away when you turn it off.

After moving the folder, recreate `.venv` with `uv sync` and turn starting at sign-in on again.

## Development

```powershell
uv run pytest
```

The tests use simulated fans and do not touch the hardware. Access to the hardware goes through [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor), by way of the [HardwareMonitor](https://pypi.org/project/HardwareMonitor/) package.

## License

[MIT License](LICENSE)

See [docs/THIRD_PARTY_NOTICES.md](docs/THIRD_PARTY_NOTICES.md) for the source of the colors and the licenses of the libraries installed separately.
