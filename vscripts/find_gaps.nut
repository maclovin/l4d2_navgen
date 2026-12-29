// Reports the targets that have floor but no area, and how many areas there are.
// A: targets.

local s = ""
foreach (i, p in A.targets)
    if (NG.area(p) == null && NG.floor(p) != null) s += i + " "
local t = {}
NavMesh.GetAllAreas(t)
printl("NG_GAPS " + s)
printl("NG_AREAS " + t.len())
