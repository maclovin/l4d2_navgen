// Registers ladders. The game only registers a ladder that has been under the crosshair
// for a few frames, so the player is held in front of it, at several heights if needed.
// A: ladders, each {mn, mx (bounds), faces = [{c (center), n (normal)}]}.

NG.cmd("nb_stop 1")
NG.cmd("god 1")
NG.cmd("nav_edit 1")
NG.before <- NG.ladders().len()

// Whether the navmesh has a ladder within these bounds.
NG.known <- function(mn, mx) {
    foreach (x in NG.ladders()) {
        local a = x.GetBottomOrigin(), b = x.GetTopOrigin()
        if (a.x > mn.x - 24 && a.x < mx.x + 24 && a.y > mn.y - 24 && a.y < mx.y + 24 &&
            a.z < mx.z && b.z > mn.z) return true
    }
    return false
}

NG.failed <- ""
foreach (i, e in A.ladders) {
    local mn = e.mn, mx = e.mx, index = i, tries = []
    // Stand in front of each face that is climbable and has room before it.
    foreach (f in e.faces) {
        local out = f.c + f.n * 56
        local t = NG.trace(out, f.c - f.n * 2, NG.LADDER)
        local s = NG.trace(out, f.c + f.n * 6, NG.SOLID)
        if (!t.hit || ("startsolid" in s && s.startsolid) || s.hit) continue
        foreach (h in [0.5, 0.3, 0.7, 0.15, 0.85])
            tries.push({ n = f.n, p = Vector(f.c.x, f.c.y, mn.z + (mx.z - mn.z) * h) })
    }
    foreach (attempt in tries) {
        local a = attempt  // one copy per iteration: the closures below keep it
        for (local k = 0; k < 8; k++) NG.after(0.03, function() {
            if (NG.known(mn, mx)) return
            local h = NG.hold()
            local eye = h.EyePosition() - h.GetOrigin()
            h.SetOrigin(a.p + a.n * 56 - eye)
            h.SnapEyeAngles(QAngle(0, atan2(-a.n.y, -a.n.x) * 57.29578, 0))
        })
        NG.after(0.02, function() { if (!NG.known(mn, mx)) NG.cmd("nav_build_ladder") })
        NG.after(0.06, function() {})
    }
    NG.after(0.05, function() { if (!NG.known(mn, mx)) NG.failed += index + " " })
}

NG.after(0.1, function() {
    printl("NG_LADDERS " + (NG.ladders().len() - NG.before) + " |" + NG.failed)
})
