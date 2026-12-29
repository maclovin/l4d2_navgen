// Looks around every area for floor that has no navmesh: the top of a vehicle, a crate
// or any model, judged only by its collision shape. Columns are traced from above, so
// every layer is found. A spot counts when it is flat for about 60 units each way (less
// gets no area from the generator), has room for a crouching survivor and can be seen
// from the area, which keeps out the inside of walls and the outside of the map. One
// seed per spot is enough: the generator spreads over the rest of the surface.
// A: step (grid spacing), reach (how far around an area), high (how far above it),
//    room (free height needed), width (narrowest surface).

local STEP = A.step, REACH = A.reach, HIGH = A.high, ROOM = A.room, WIDTH = A.width

::SC <- {
    areas = [], next = 0, cols = [], done = {}, seeds = {}, found = 0, MASK = 16395,
    around = [[0, 0], [24, 0], [-24, 0], [0, 24], [0, -24]]
}
local all = {}
NavMesh.GetAllAreas(all)
foreach (a in all) SC.areas.push(a)
SC.me <- NG.human()

SC.trace <- function(a, b) {
    local t = { start = a, end = b, mask = SC.MASK, ignore = SC.me }
    TraceLine(t)
    return t
}

// Whether navmesh already covers the floor at (x, y, z).
SC.covered <- function(x, y, z) {
    foreach (d in SC.around)
        if (NavMesh.GetNavArea(Vector(x + d[0], y + d[1], z + 20), 44.0) != null) return true
    return false
}

// Whether nothing stands between a and b.
SC.clear <- function(a, b) {
    local t = SC.trace(a, b)
    return !t.hit && !("startsolid" in t && t.startsolid)
}

// How far the surface goes on in one direction, up to 64 units.
SC.reach <- function(x, y, z, dx, dy) {
    local d = 0
    while (d < 64) {
        local e = d + 8,
            t = SC.trace(Vector(x + dx * e, y + dy * e, z + 18), Vector(x + dx * e, y + dy * e, z - 18))
        if (!t.hit || ("startsolid" in t && t.startsolid) || abs(t.pos.z - z) > 12) break
        d = e
    }
    return d
}

// Queues the grid columns around area a that were not looked at yet.
SC.prepare <- function(a) {
    local c = a.GetCenter(),
        hx = a.GetSizeX() / 2 + REACH,
        hy = a.GetSizeY() / 2 + REACH,
        level = (c.z / 64).tointeger() + 256
    for (local gx = ((c.x - hx) / STEP).tointeger(); gx <= ((c.x + hx) / STEP).tointeger(); gx++)
        for (local gy = ((c.y - hy) / STEP).tointeger(); gy <= ((c.y + hy) / STEP).tointeger(); gy++) {
            local key = ((gx + 600) * 1200 + gy + 600) * 512 + level
            if (key in SC.done) continue
            SC.cols.push([a, gx * STEP + STEP / 2, gy * STEP + STEP / 2, key])
        }
}

// Looks down one column for floor without navmesh and prints a seed for each spot.
SC.column <- function(col) {
    local a = col[0], x = col[1], y = col[2], c = a.GetCenter(),
        hx = a.GetSizeX() / 2, hy = a.GetSizeY() / 2
    if (col[3] in SC.done) return
    // The spot is looked at from the closest point of the area, below its ceiling. From
    // an area that something now stands on, it is left for the areas around.
    local px = x < c.x - hx ? c.x - hx : (x > c.x + hx ? c.x + hx : x),
        py = y < c.y - hy ? c.y - hy : (y > c.y + hy ? c.y + hy : y)
    local ground = a.GetZ(Vector(px, py, c.z)),
        up = SC.trace(Vector(px, py, ground + 20), Vector(px, py, ground + HIGH))
    if ("startsolid" in up && up.startsolid) return
    SC.done[col[3]] <- 1
    local top = up.hit ? up.pos.z - 2 : ground + HIGH, z = top
    for (local k = 0; k < 6 && z > ground - 48; k++) {
        local t = SC.trace(Vector(x, y, z), Vector(x, y, ground - 48))
        if (!t.hit || t.fraction <= 0) return
        local h = t.pos.z
        z = h - 1
        if (h + ROOM > top || SC.covered(x, y, h)) continue
        if (!SC.clear(Vector(x, y, h + 2), Vector(x, y, h + ROOM)) ||
            !SC.clear(Vector(px, py, h + ROOM), Vector(x, y, h + ROOM))) continue
        // The generator needs about 60 units of flat surface each way; the seed goes in
        // the middle.
        local r = SC.reach(x, y, h, 1, 0), l = SC.reach(x, y, h, -1, 0),
            n = SC.reach(x, y, h, 0, 1), s = SC.reach(x, y, h, 0, -1)
        if (r + l < WIDTH || n + s < WIDTH) continue
        local sx = x + (r - l) / 2, sy = y + (n - s) / 2
        local key = (((sx / 128).tointeger() + 200) * 400 + (sy / 128).tointeger() + 200) * 1024 +
                    (h / 48).tointeger() + 512
        if (key in SC.seeds) continue
        SC.seeds[key] <- 1
        SC.found++
        printl("NG_S " + sx + " " + sy + " " + h)
    }
}

// Small batches: the game aborts the whole sequence when one step takes too long.
SC.step <- function() {
    local n = 0
    while (n < 150) {
        n++
        if (SC.cols.len()) SC.column(SC.cols.pop())
        else if (SC.next < SC.areas.len()) SC.prepare(SC.areas[SC.next++])
        else {
            printl("NG_SCANNED " + SC.found)
            return
        }
    }
    DoEntFire("worldspawn", "RunScriptCode", "SC.step()", 0.01, null, null)
}

SC.step()
