<p align="center"><img src="docs/logo.png" width="140" alt="L4d2 Navgen logo"></p>

<h1 align="center">L4d2 Navgen</h1>

<p align="center">Generates the navigation mesh of Left 4 Dead 2 maps.</p>

<p align="center"><img src="docs/screenshot_main.png" width="600" alt="The L4D2 Navgen GUI"></p>

Without a navmesh, bots and infected cannot move. L4d2 Navgen builds it with Valve's own
generator, adds what the generator misses (ladders, elevators, tops of objects, jumps)
and lists what is left to check.

## Requirements

- Windows 10 or 11, Left 4 Dead 2 and the Left 4 Dead 2 Authoring Tools
- Steam running and the game closed. The game opens and closes by itself while the
  program works: leave its window alone.
- Python 3.8 or newer, only to run the Python scripts

## Download

Each version is a zip on the [Releases](https://github.com/maclovin/l4d2_navgen/releases)
page. Unzip it anywhere you can write, not Program Files.

| File | |
|---|---|
| `L4D2 Navgen GUI.exe` | The GUI |
| `l4d2_navgen.exe` | The command line (CLI) |
| `l4d2_navgen.ini` | The settings, read by both |
| `scripts\create_shortcut.cmd` | Adds the GUI to the Desktop and the Start menu |

The programs are not signed, so Windows may warn the first time: *More info*, *Run
anyway*. The GUI shows its version at the bottom; the CLI, with `--version`.

## Building it yourself

`scripts\build_exe.cmd` makes `bin\L4d2 Navgen\` and a zip of it, like a release.
`python -m unittest discover tests` checks the scripts without the game.

On GitHub (`.github/workflows/build.yml`), pushing a tag builds the zip and publishes it
as the release of that tag, which is the version the programs show. Pull requests are
only checked: the tests, the build, and the tests again on the programs built.

## GUI

1. In **Map**, choose the `.vmf` or the `.bsp`, or type the name of a map.
2. Choose the options:
   - **Fast** skips the final full analysis, good while the map is still changing.
   - **Regenerate from scratch** rebuilds instead of adding to the existing `.nav`.
   - **Analyze only** reports what the map has, without opening the game.
3. Click **Generate** and follow the log. **Stop** ends it; close the game if it is open.

**Settings...** edits `l4d2_navgen.ini`. *Save* keeps the file's comments and refuses
what the script would not accept, *Reset* fills in the defaults, *Cancel* discards.

<p align="center"><img src="docs/screenshot_settings.png" width="440" alt="Settings in the GUI"></p>

## CLI

```powershell
.\l4d2_navgen.exe mymap --fast
.\l4d2_navgen.exe C:\maps\mymap.vmf -o C:\maps\mymap.nav
.\l4d2_navgen.exe C:\downloads\theirmap.bsp
```

The map is a `.vmf`, a `.bsp`, or a name: its `.vmf` in the map sources, or else its
`.bsp` in `left4dead2\maps`.

| Option | |
|---|---|
| `-o FILE` | Output `.nav`. Default: next to the `.bsp` (`left4dead2\maps` for a `.vmf`) |
| `--regenerate` | Build from scratch instead of adding |
| `--fast` | Skip the final full analysis (maps with elevators still get a short one) |
| `--dry-run` | Only analyze the map |
| `--margin UNITS` | Space kept around the playable area; `0` keeps everything. Default: `1500` |
| `--game-dir DIR`, `--timeout SECONDS` | Override the settings |
| `--config FILE` | Use another settings file |
| `--version` | Show the version |

The exit code is 0 on success. `-o`, `--margin` and `--game-dir` are not in the GUI.

## Python scripts

The same programs, from this repository, using only the standard library:

```powershell
pythonw l4d2_navgen_gui.pyw            # the GUI
python l4d2_navgen.py mymap --fast     # the command line, same options
```

`scripts\create_shortcut.cmd` adds a shortcut to the GUI. Keep `vscripts\` next to
`l4d2_navgen.py`.

## Settings

`l4d2_navgen.ini` is next to the programs, or next to `l4d2_navgen.py`. Its values fit a
normal Steam install: change only what differs, in *Settings...* or a text editor.

| Key | Default |
|---|---|
| `[game] folder` | Empty: found through Steam |
| `[game] launch_options` | `-novid -windowed -w 1024 -h 576` |
| `[game] timeout` | `300` seconds without progress |
| `[maps] sources` | `sdk_content/mapsrc`: where map names are looked up first, one folder per line |
| `[maps] compiled` | `left4dead2/maps`: where the `.bsp` of a `.vmf` is read and the `.nav` written |
| `[compile] vbsp`, `vvis`, `vrad` | `bin/<name>.exe`. An empty `vvis` or `vrad` skips it |
| `[compile] <name>_options` | As in Hammer's fast compile |

Relative paths start at the game folder; `folder` itself starts at the `.ini`. Building
again replaces the `.ini` in `bin` with the repository's.

## Workflow

1. Compile the map in Hammer and close the game.
2. Run L4d2 Navgen on the `.vmf`. It uses the `.bsp` in `left4dead2\maps` if it is
   newer than the `.vmf`, or else compiles a temporary copy. It only writes the `.nav`:
   compile the map yourself to play it.
3. The `.nav` goes to `left4dead2\maps`; a different one already there is kept as `.bak`.

A `.bsp` is used as it is, with no compiling, and its `.nav` goes next to it. Outside
`left4dead2\maps`, the game only uses them after you copy both there.

If a `.nav` already exists, only what is missing is added, and your manual edits stay.
After removing or moving floors, walls or objects, regenerate: adding never deletes areas.

### Walkable surfaces on objects

Valve's generator only covers floor it can walk to, so the tops of vehicles and crates
stay empty. L4d2 Navgen traces every collision shape from above, adds navmesh on surfaces
flat for about 60 units with room for a crouching survivor, and links them to their
surroundings. To be warned when survivors cannot reach an object, place an `info_target`
just above it with a name starting with `nav_walkable`, such as `nav_walkable_table`.

## How it works

1. Reads the compiled map: start, items, ladders, elevators, saferooms and finale.
2. Opens the game on a temporary copy and runs Valve's generator from those points,
   again wherever items or surfaces still lack navmesh.
3. Registers `toolsinvisibleladder` ladders; `func_simpleladder` registers itself.
4. Sends each elevator to every stop and connects the cabin to each landing.
5. Links neighbor areas up to 50 units apart that the generator left apart: a jump up to
   56 units, a climb up to 180 against a wall (common infected and the Tank only), and a
   drop down. Heights from the Valve Developer Community.
6. Walks the navmesh as a survivor and deletes areas far from the playable space.
7. Marks `CHECKPOINT` (saferooms), `PLAYER_START` (a start outside a saferoom) and
   `FINALE` (maps with a `trigger_finale`).
8. Saves, and lists what survivors cannot reach.

## Messages

| Message | What to do |
|---|---|
| `CHECK: ... no floor` | No navmesh near that item: go and look |
| `CHECK: ... no route from the start` | Survivors may not reach it. Can be a false alarm |
| `WARNING: no info_player_start` / `no info_director` | Add it in Hammer |
| `WARNING: the map has a leak` | Fix it and compile again |
| `WARNING: no floor at the elevator stop` | Bots cannot use the elevator there |
| `WARNING: could not register the ladder` | In game: `nav_edit 1`, aim at it, `nav_build_ladder`, `nav_save` |
| `ERROR: the map uses instances that do not exist` | The `.vmf` was moved away from its instances |
| `ERROR: vbsp could not compile the map`, `the game crashed ...` | Details in `navgen_error.log`. After a crash, try regenerating |

`navgen_error.log` is written next to the GUI, or in the current folder for the command
line. To visit reported coordinates: `sv_cheats 1`, `noclip`, `setpos X Y Z`.

## Limitations

- A good starting point, not a replacement for play testing.
- Large maps keep more area than Valve would. A lower `--margin` trims it, but too low
  removes places where infected spawn. Without *Fast* they can take over ten minutes.
- A `func_elevator` wider than 400 units is ignored, and areas behind scripted events
  (breakable walls, lowering bridges) are only linked if open when the map loads.
- Navmeshes of official maps in the game folder are never replaced.
