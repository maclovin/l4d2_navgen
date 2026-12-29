// Links areas side by side that survivors or infected can jump or climb between.
//
// For each pair, the way across is measured first: the height a body has to get over
// (the top of the higher area, or of whatever stands between the two, such as a fence)
// and whether a body fits on the way. Then each direction is linked when it fits:
//   jump:  up to A.jump above where it starts (survivors and infected);
//   climb: up to A.climb, with a wall to climb (common infected and the Tank);
// in both cases dropping at most A.climb on the other side. Two areas at the same
// level are only linked across a hole or over an obstacle: anywhere else, the
// generator already found that a player does not fit.
// A: pairs, each [area a, area b, a x, a y, b x, b y, direction from a to b];
//    step, jump, climb (heights).

local STEP = A.step, JUMP = A.jump, CLIMB = A.climb
NG.cmd("nav_edit 1")
NG.added <- { climbs = 0, jumps = 0, drops = 0 }

// The highest surface under the way from p to q, looking down from height z to
// bottom; null if the way starts inside something.
NG.below <- function(p, q, z, bottom) {
    local top = bottom
    foreach (f in [0.25, 0.5, 0.75]) {
        local x = p.x + (q.x - p.x) * f, y = p.y + (q.y - p.y) * f
        local t = NG.trace(Vector(x, y, z), Vector(x, y, bottom), NG.WORLD)
        if ("startsolid" in t && t.startsolid) return null
        if (t.hit && t.pos.z > top) top = t.pos.z
    }
    return top
}

// Links area a to area b, from s to e, when a body gets there over height over.
NG.link <- function(a, b, s, e, over, dir) {
    if (a.IsConnected(b, -1) || over - e.z > CLIMB) return
    local up = over - s.z, kind = null
    if (up <= JUMP) {
        kind = e.z < s.z - STEP ? "drops" : "jumps"
    } else if (up <= CLIMB) {
        // Something to climb: a wall between the two, halfway up.
        local z = s.z + up / 2
        if (NG.trace(Vector(s.x, s.y, z), Vector(e.x, e.y, z), NG.WORLD).hit) kind = "climbs"
    }
    if (kind == null) return
    a.ConnectTo(b, dir)
    // Only links the game kept count.
    if (a.IsConnected(b, -1)) NG.added[kind]++
}

// Measures the way between the areas of one pair and links them.
NG.pair <- function(v) {
    local a = NavMesh.GetNavAreaByID(v[0]), b = NavMesh.GetNavAreaByID(v[1])
    if (a == null || b == null || (a.IsConnected(b, -1) && b.IsConnected(a, -1))) return
    local p = Vector(v[2], v[3], 0), q = Vector(v[4], v[5], 0)
    p.z = a.GetZ(p)
    q.z = b.GetZ(q)
    local low = p.z < q.z ? p.z : q.z, high = p.z > q.z ? p.z : q.z
    // A height at which a body gets across: just above the higher area or, if
    // something stands in the way, as high as anything can climb.
    local cross = high
    if (!NG.crossing(p, q, cross)) {
        cross = low + CLIMB
        if (cross <= high || !NG.crossing(p, q, cross)) return
    }
    // What the body has to get over.
    local top = NG.below(p, q, cross + 20, low - 64)
    if (top == null) return
    if (high - low <= STEP && top >= low - STEP && top <= high + STEP) return  // flat floor
    local over = top > high ? top : high
    if (over != cross && !NG.crossing(p, q, over)) return
    // Room to go up or down beside each area.
    if (!NG.clear(p + Vector(0, 0, 20), Vector(p.x, p.y, over + 56)) ||
        !NG.clear(q + Vector(0, 0, 20), Vector(q.x, q.y, over + 56))) return
    NG.link(a, b, p, q, over, v[6])
    NG.link(b, a, q, p, over, (v[6] + 2) % 4)
}

// In batches: the game aborts the whole sequence when one step takes too long.
::LK <- A.pairs
for (local i = 0; i < LK.len(); i += 40) {
    local from = i
    NG.after(0.04, function() {
        for (local j = from; j < from + 40 && j < LK.len(); j++) NG.pair(LK[j])
    })
}

NG.after(0.1, function() {
    printl("NG_LINKED " + NG.added.climbs + " " + NG.added.jumps + " " + NG.added.drops)
})
