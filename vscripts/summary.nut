// Counts areas, ladders and start, saferoom and finale marks.

local t = {}, n = [0, 0, 0]
NavMesh.GetAllAreas(t)
foreach (a in t)
    foreach (i, b in [128, 2048, 64])
        if (a.GetSpawnAttributes() & b) n[i]++
printl("NG_TOTAL " + t.len() + " " + NG.ladders().len() + " " + n[0] + " " + n[1] + " " + n[2])
