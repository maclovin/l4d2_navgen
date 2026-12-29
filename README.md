# l4d2_navgen

Generates the navigation mesh (`.nav`) of a Left 4 Dead 2 map from its `.vmf`.

Without a navmesh, survivor bots and infected cannot move. Building one by hand means
typing console commands and aiming at the floor and at every ladder. This script does
that work and tells you what is left to check.

## Requirements

- Windows
- Python 3.8 or newer (no external packages)
- Left 4 Dead 2 and the Left 4 Dead 2 Authoring Tools

Steam must be running and the game must be closed.

Keep the `vscripts` folder next to `l4d2_navgen.py`: it holds the scripts (Squirrel)
that run inside the game.

## Settings

On a normal Steam install nothing needs to be set. If your game, maps or compilers are
somewhere else, copy `l4d2_navgen.example.ini` to `l4d2_navgen.ini`, next to the script,
and change only what is different. Every key is optional.

| Key | Default | What it is |
|---|---|---|
| `[game] folder` | found through Steam | Left 4 Dead 2 folder |
| `[game] launch_options` | `-novid -windowed -w 1024 -h 576` | Extra options to open the game |
| `[game] timeout` | `300` | Seconds without progress before giving up |
| `[maps] sources` | `sdk_content/mapsrc` | Folders where a map given by name is looked for, one per line |
| `[maps] compiled` | `left4dead2/maps` | Where the `.bsp` is looked for and the `.nav` is written |
| `[compile] vbsp`, `vvis`, `vrad` | `bin/<name>.exe` | Compilers. Empty `vvis` or `vrad` skips that step |
| `[compile] vbsp_options`, ... | as in Hammer's fast compile | Options of each compiler |

Relative paths start at the game folder. Paths may use `~` and variables such as
`%USERPROFILE%`. A wrong section or key name is reported, not ignored. To use another
file, pass `--config FILE`. `--game-dir` and `--timeout` override the file.

## Usage

```powershell
python l4d2_navgen.py mymap --fast
```

A bare name is looked up in the current folder and then in the game's
`sdk_content\mapsrc` (or the `sources` in the settings). You can also pass a path and
choose the output file:

```powershell
python l4d2_navgen.py C:\maps\mymap.vmf -o C:\maps\mymap.nav
```

By default the result goes to `left4dead2\maps\mymap.nav`, where the game looks for it.
If a different `.nav` is already there, it is kept as a `.bak` file.

If that `.nav` already exists, the script loads it and only adds what is missing: floor
without navmesh, ladders, elevator stops, jump and climb links, and marks. Areas already in the file
are kept as they are, including your manual edits. If nothing is missing, the file is not
touched. To build everything again from scratch, use `--regenerate`:

```powershell
python l4d2_navgen.py mymap --regenerate
```

The game opens and closes by itself. Leave its window alone while it runs.

### Recommended workflow

1. Compile the map in Hammer (F9).
2. Close the game.
3. Run the script.

The script uses the `.bsp` in `left4dead2\maps` if it is newer than the `.vmf`.
Otherwise it compiles a temporary copy, which is deleted at the end. It only produces the
`.nav`: to play the map you still need to compile it yourself.

Run it again whenever you add floors, objects or ladders. If you removed or moved
floors, walls or objects, use `--regenerate`, because adding never deletes areas that
are already there.

### Options

| Option | Description |
|---|---|
| `-o`, `--output FILE` | Output `.nav` file. Default: the game's maps folder |
| `--regenerate` | Ignores the existing `.nav` and builds everything from scratch |
| `--fast` | Skips the final full analysis (maps with elevators still get a short one). Good while the map is still changing |
| `--margin UNITS` | How much to keep around the playable space. `0` keeps everything. Default: `1500` |
| `--dry-run` | Only analyzes the map, without opening the game or writing the `.nav` |
| `--game-dir DIR` | Left 4 Dead 2 folder. Default: from the settings, or found through Steam |
| `--timeout SECONDS` | Gives up when the game shows no progress for this long. Default: from the settings, or `300` |
| `--config FILE` | Settings file. Default: `l4d2_navgen.ini` next to the script, if there is one |

### Walkable surfaces on objects

Valve's generator only covers floor it can walk to, so the top of a vehicle or a tall
crate stays empty. The script looks for those surfaces by itself, whatever the object
is, including models you made: it traces the collision shape from above, around the
whole navmesh, and generates navmesh on every surface that is flat for about 60 units
each way (the generator makes no area on anything narrower), leaves room for a crouching
survivor and can be seen from the navmesh beside it.
Then it links those tops to what is around them (see step 5 below): survivors can jump
onto what is up to 56 units high, and the common infected and the Tank climb up to 180.

To make sure a given object is reachable by survivors, place an `info_target` just above
it in Hammer and name it `nav_walkable` (or anything starting with that, such as
`nav_walkable_table`). The script then warns you if survivors cannot get up there.

## How it works

1. Reads the compiled map to find the start, items, ladders, elevators, saferooms and
   finale.
2. Opens the game on a temporary copy of the map, with the existing `.nav` if there is
   one, and runs Valve's own generator from those points. Then it looks for items
   without floor and surfaces without navmesh, and generates again only there, until
   nothing is missing.
3. Registers ladders made of `toolsinvisibleladder` brushes. The game registers
   `func_simpleladder` entities by itself.
4. Sends each elevator to every stop, adds navmesh to the cabin there and connects it to
   the landing.
5. Links areas side by side (up to 50 units apart) that the generator left unlinked,
   whatever object they are on. For each pair it measures how high a body has to get to
   cross (the top of the higher area, or of a fence or wall between them) and checks
   that a body fits on the way. Each direction then gets:
   - a jump, if it goes up to 56 units (survivors and infected);
   - a climb, if it goes up to 180 units against a wall (common infected and the Tank);
   - a drop, from the higher side down.

   Areas at the same level are only linked across a hole or over an obstacle. The
   heights come from the Valve Developer Community (Dimensions/Left 4 Dead and Level
   Standards).
6. Walks the navmesh as a survivor would, including ladders, elevators and the jumps
   above, but not the climbs. Then it deletes areas far from the playable space.
7. Marks the special areas:
   - `CHECKPOINT`: starting and exit saferooms
   - `PLAYER_START`: the start area, when the map does not begin in a saferoom
   - `FINALE`: everything outside the saferoom, on maps with a `trigger_finale`
8. Saves the navmesh and lists anything survivors cannot reach.

## Messages

| Message | What to do |
|---|---|
| `CHECK: ... no floor` | There is no navmesh near that item. Go to the coordinates and look |
| `CHECK: ... no route from the start` | Survivors may be unable to get there. It can be a false alarm |
| `WARNING: no info_player_start` | Add one in Hammer. Until then the start is a guess |
| `WARNING: no info_director` | Add one, or hordes and common infected will not spawn |
| `WARNING: the map has a leak` | Fix the leak in Hammer and compile again |
| `ERROR: the map uses instances that do not exist` | The `.vmf` was probably copied or moved away from the folder of its instances. Use the original, or copy the instances along with it |
| `ERROR: the game crashed while ...` | The game itself failed at that step. The end of its console is in `navgen_error.log`; try again with `--regenerate` |
| `ERROR: vbsp could not compile the map` | The lines shown tell why; the whole vbsp output is in `navgen_error.log` |
| `WARNING: no floor at the elevator stop` | The cabin has no navmesh at that stop, so bots cannot use it there |
| `WARNING: could not register the ladder` | Aim at it in game and use `nav_edit 1`, `nav_build_ladder`, `nav_save` |

If the compiler or something inside the game fails, its output (for the game, the end of
its console) is saved to `navgen_error.log` in the current folder.

To go to reported coordinates, use the game console:

```text
sv_cheats 1
noclip
setpos X Y Z
```

## Limitations

- The result is a good starting point, not a replacement for play testing.
- On large maps it keeps more area than Valve would. Lower `--margin` to trim it, but
  too low a value can remove places where infected spawn.
- Without `--fast`, large maps can take well over ten minutes.
- A `func_elevator` wider than 400 units is treated as moving scenery and ignored.
- Areas behind scripted events (walls that break, bridges that lower) are only connected
  if they are open when the map loads.
- Manual navmesh edits are kept when adding to an existing file, and lost with
  `--regenerate`.
- Adding to a file never deletes or moves areas, so it does not notice floors or objects
  that were removed or moved. Use `--regenerate` for that.
- Without `--fast`, adding areas also runs the final full analysis, which takes as long
  as in a new file.
- Navmeshes of official maps in the game folder are never replaced.
