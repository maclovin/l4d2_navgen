// Deletes and marks areas, saves the navmesh and runs the last command.
// A: remove (area ids), marks ([area id, attributes]), quick (1 skips the analysis
//    on save), last_command.

NG.cmd("nav_edit 1")
NG.cmd("nav_quicksave " + A.quick)
NG.cmd("nav_unmark")
NG.cmd("nav_clear_selected_set")
::AP <- { remove = A.remove, marks = A.marks }

foreach (m in AP.marks) {
    local a = NavMesh.GetNavAreaByID(m[0])
    if (a) a.SetSpawnAttributes(a.GetSpawnAttributes() | m[1])
}

// Selected in batches, so the console command buffer does not overflow.
for (local i = 0; i < AP.remove.len(); i += 40) {
    local from = i
    NG.after(0.03, function() {
        for (local j = from; j < from + 40 && j < AP.remove.len(); j++)
            NG.cmd("nav_add_to_selected_set_by_id " + AP.remove[j])
    })
}
if (AP.remove.len()) NG.after(0.2, function() { NG.cmd("nav_delete") })

NG.after(0.5, function() {
    local t = {}
    NavMesh.GetAllAreas(t)
    printl("NG_REMAINING " + t.len())
    NG.cmd("nav_save")
})
NG.after(0.8, function() {
    printl("NG_SAVED")
    NG.cmd(A.last_command)
})
