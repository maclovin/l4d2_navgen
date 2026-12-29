// The generator only covers a cabin where it stands, and Valve's navmeshes have an area
// in the cabin at every stop. So move the elevator to each stop, draw that area with
// the editing commands and connect it to the landings, looking through closed doors.
// A: elevators, each {model, p (point in the cabin), stops (heights), hx, hy (half size
//    of the area to draw), ox, oy (half size of the cabin)}.

NG.cmd("nb_stop 1")
NG.cmd("god 1")
NG.cmd("nav_edit 1")
NG.cmd("nav_snap_to_grid 0")
NG.cmd("nav_unmark")
NG.drawn <- 0

// The area right under (x, y, z), or null.
NG.over <- function(x, y, z) {
    local a = NavMesh.GetNearestNavArea(Vector(x, y, z + 8), 40.0, false, false)
    if (a == null) return null
    local c = a.GetCenter()
    return (abs(c.x - x) <= a.GetSizeX() / 2 + 1 && abs(c.y - y) <= a.GetSizeY() / 2 + 1 &&
            abs(a.GetZ(Vector(x, y, z)) - z) < 20) ? a : null
}

// Whether the world leaves the way from a to b open; entities such as doors do not count.
NG.open <- function(a, b) {
    local d = b - a, n = d.Length()
    d.Norm()
    for (local k = 0; k < 8; k++) {
        local t = NG.trace(a, b, 131083)
        if (!t.hit) return true
        if (!("enthit" in t) || t.enthit == null || t.enthit.GetEntityIndex() == 0) return false
        a = t.pos + d * 6
        if ((b - a).Dot(d) <= 0) return true
    }
    return false
}

foreach (entry in A.elevators) {
    local e = entry, lift = null, l = null
    while (l = Entities.FindByClassname(l, "func_elevator"))
        if (l.GetModelName() == e.model) lift = l
    if (lift == null) continue
    local home = lift.GetOrigin(), t = NG.trace(e.p, e.p - Vector(0, 0, 90), 131083)
    if (!t.hit) continue
    local floor = t.pos.z, x = e.p.x, y = e.p.y
    foreach (stop in e.stops) {
        local z = floor + stop, up = stop, skip = { yes = false }
        // Move the cabin to the stop; if it already has an area there, leave it alone.
        NG.after(0.05, function() {
            lift.SetOrigin(home + Vector(0, 0, up))
            skip.yes = NG.over(x, y, z) != null
        })
        // Draw the area, aiming at one corner and then at the opposite one.
        foreach (corner in [-1, 1]) {
            local side = corner
            for (local k = 0; k < 8; k++) NG.after(0.03, function() {
                if (skip.yes) return
                local h = NG.hold(), eye = h.EyePosition() - h.GetOrigin(),
                    dx = side * e.hx, dy = side * e.hy
                h.SetOrigin(Vector(x, y, z + 64) - eye)
                h.SnapEyeAngles(QAngle(atan2(64.0, sqrt(dx * dx + dy * dy)) * 57.29578,
                                       atan2(dy, dx) * 57.29578, 0))
            })
            NG.after(0.02, function() {
                if (!skip.yes) NG.cmd(side < 0 ? "nav_begin_area" : "nav_end_area")
            })
        }
        // Connect the area in the cabin to the landings around it.
        NG.after(0.1, function() {
            local a = NG.over(x, y, z)
            if (a == null) return
            if (!skip.yes) NG.drawn++
            // Directions: 0 north (-y), 1 east (+x), 2 south (+y), 3 west (-x).
            foreach (d, o in [Vector(0, -e.oy, 0), Vector(e.ox, 0, 0), Vector(0, e.oy, 0),
                              Vector(-e.ox, 0, 0)]) {
                local n = o * 1.0
                n.Norm()
                foreach (gap in [12, 30, 50]) {
                    local p = Vector(x, y, z) + o + n * gap, b = NG.over(p.x, p.y, z)
                    if (b == null || b.GetID() == a.GetID()) continue
                    if (NG.open(Vector(x, y, z + 40), p + Vector(0, 0, 40))) {
                        a.ConnectTo(b, d)
                        b.ConnectTo(a, (d + 2) % 4)
                        break
                    }
                }
            }
        })
    }
    NG.after(0.05, function() { lift.SetOrigin(home) })
}

NG.after(0.1, function() {
    NG.cmd("nav_unmark")
    printl("NG_DRAWN " + NG.drawn)
})
