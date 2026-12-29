// Helpers every script gets. The Python side puts its values in the local table A,
// right after this file.

::NG <- {
    queue = [],
    t = 0.1,
    SOLID = 33636363,  // what blocks a player, bots included
    WORLD = 16395,     // world and props, without players or clips
    LADDER = 536870912
}

// The human player.
NG.human <- function() {
    local p = null
    while (p = Entities.FindByClassname(p, "player"))
        if (!IsPlayerABot(p))
            return p
    return null
}

NG.cmd <- function(c) {
    SendToServerConsole(c)
}

// Runs f dt seconds after the function scheduled before it.
NG.after <- function(dt, f) {
    NG.t += dt
    NG.queue.push(f)
    DoEntFire("worldspawn", "RunScriptCode", "NG.queue[" + (NG.queue.len() - 1) + "]()",
              NG.t, null, null)
}

NG.trace <- function(a, b, m) {
    local t = { start = a, end = b, mask = m, ignore = NG.human() }
    TraceLine(t)
    return t
}

// Whether a body can pass from a to b. Player clips block; glass, doors and loose
// objects do not, since a survivor breaks or pushes them.
NG.clear <- function(a, b) {
    local from = a, skip = NG.human()
    for (local i = 0; i < 6; i++) {
        local t = { start = from, end = b, mask = 65547, ignore = skip }
        TraceLine(t)
        if (!t.hit) return true
        local c = t.enthit.GetClassname()
        if (c.find("prop_physics") != 0 && c.find("func_breakable") != 0 &&
            c.find("prop_door") != 0) return false
        from = t.pos
        skip = t.enthit
    }
    return false
}

// Whether a body fits on the way from above p to above q, with its feet at height z.
NG.crossing <- function(p, q, z) {
    foreach (h in [20, 36, 56])
        if (!NG.clear(Vector(p.x, p.y, z + h), Vector(q.x, q.y, z + h))) return false
    return true
}

// The floor under p, or null.
NG.floor <- function(p) {
    local t = NG.trace(p + Vector(0, 0, 10), p - Vector(0, 0, 400), NG.SOLID)
    return (t.hit && !("startsolid" in t && t.startsolid)) ? t.pos : null
}

// Puts the player in noclip and stops it, ready to be moved around.
NG.hold <- function() {
    local p = NG.human()
    NetProps.SetPropInt(p, "movetype", 8)
    p.SetVelocity(Vector(0, 0, 0))
    return p
}

// The area at p, or null.
NG.area <- function(p) {
    local c = NG.floor(p)
    if (c == null) c = p
    local a = NavMesh.GetNearestNavArea(c + Vector(0, 0, 8), 120.0, false, false)
    if (a == null || abs(a.GetZ(c) - c.z) > 80) return null
    return a
}

// Every ladder of the navmesh, as an array.
NG.ladders <- function() {
    local l = {}, r = []
    NavMesh.GetAllLadders(l)
    foreach (k, x in l) r.push(x)
    return r
}
