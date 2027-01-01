// Lists every connection between areas: "NG_C area direction:area ...".

::CN <- []
local t = {}
NavMesh.GetAllAreas(t)
foreach (a in t) CN.push(a)
for (local i = 0; i < CN.len(); i += 100) {
    local from = i
    NG.after(0.04, function() {
        for (local j = from; j < from + 100 && j < CN.len(); j++) {
            local a = CN[j], line = "NG_C " + a.GetID()
            for (local d = 0; d < 4; d++) {
                local q = {}
                a.GetAdjacentAreas(d, q)
                foreach (b in q) line += " " + d + ":" + b.GetID()
            }
            printl(line)
        }
    })
}
NG.after(0.1, function() { printl("NG_CONNECTIONS " + CN.len()) })
