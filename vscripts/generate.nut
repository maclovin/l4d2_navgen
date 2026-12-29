// Marks the seeds as walkable and runs the generator from them.
// A: points (seeds), stops (elevator landings), command, tolerance.

NG.cmd("nb_stop 1")
NG.cmd("god 1")
NG.cmd("nav_edit 0")
NG.cmd("nav_quicksave 1")
NG.cmd("nav_clear_walkable_marks")
NG.cmd("nav_generate_incremental_tolerance " + A.tolerance)

NG.after(0.3, function() {
    local floors = [], valid = 0, command = A.command
    NG.t = 0.1
    foreach (p in A.points) floors.push(NG.floor(p))
    // Shafts are often filled with clip brushes, which only a brush-only trace ignores.
    foreach (p in A.stops) {
        local t = NG.trace(p, p - Vector(0, 0, 90), 131083)
        if (t.hit) floors.push(t.pos)
    }
    foreach (f in floors) {
        local c = f
        if (c == null) continue
        valid++
        NG.after(0.06, function() {
            local h = NG.hold()
            h.SetOrigin(c + Vector(0, 0, 1))
            NG.cmd("nav_mark_walkable")
        })
    }
    printl("NG_POINTS " + valid)
    // Adding to a navmesh without any seed would fail, so it is skipped.
    if (valid || command == "nav_generate") NG.after(0.3, function() { NG.cmd(command) })
})
