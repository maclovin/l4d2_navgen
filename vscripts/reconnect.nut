// Puts back the connections that are missing.
// A: links, each [area, area it leads to, direction].

NG.cmd("nav_edit 1")
::RC <- A.links
for (local i = 0; i < RC.len(); i += 100) {
    local from = i
    NG.after(0.04, function() {
        for (local j = from; j < from + 100 && j < RC.len(); j++) {
            local v = RC[j], a = NavMesh.GetNavAreaByID(v[0]), b = NavMesh.GetNavAreaByID(v[1])
            if (a != null && b != null && !a.IsConnected(b, v[2])) a.ConnectTo(b, v[2])
        }
    })
}
NG.after(0.1, function() { printl("NG_RECONNECTED") })
