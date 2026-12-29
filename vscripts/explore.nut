// Walks the navmesh as a survivor would: neighbouring areas and survivor ladders,
// stopping at player clips, which the game's generator ignores. Stage 1 starts from
// the map start only (what has a route); stage 2 adds every item.
// A: targets, starts, exact (targets whose own spot must be reached),
//    elevators (for each elevator, a point in the cabin at each stop).

::EX <- { seen = {}, queue = [], links = {}, stage = 1, targets = A.targets, near = [], all = [] }

// Queues area a, unless it was seen already.
EX.add <- function(a) {
    if (a == null) return
    local id = a.GetID()
    if (id in EX.seen) return
    EX.seen[id] <- EX.stage
    EX.queue.push(a)
}

// Whether a player clip stands between a and b, at body height.
EX.clip <- function(a, b) {
    local z = Vector(0, 0, 40)
    return NG.trace(a + z, b + z, 65536).hit
}

// v, kept within h of c.
EX.fit <- function(v, c, h) {
    return v < c - h ? c - h : (v > c + h ? c + h : v)
}

// How far apart two areas are, from their centers and half sizes; negative if they
// overlap.
EX.apart <- function(ca, ax, ay, cb, bx, by) {
    local dx = abs(ca.x - cb.x) - ax - bx, dy = abs(ca.y - cb.y) - ay - by
    return dx > dy ? dx : dy
}

// Records a way from area a to area b that is not an edge (ladders, elevators).
EX.link <- function(a, b) {
    local id = a.GetID()
    if (!(id in EX.links)) EX.links[id] <- []
    EX.links[id].push(b)
}

// Survivor ladders join the areas at their top and bottom.
foreach (l in NG.ladders()) {
    local usable = true
    try { usable = l.IsUsableByTeam(2) } catch (e) {}
    local b = l.GetBottomArea()
    if (!usable || b == null) continue
    foreach (d in [Vector(40, 0, 8), Vector(-40, 0, 8), Vector(0, 40, 8), Vector(0, -40, 8)]) {
        local a = NavMesh.GetNearestNavArea(l.GetTopOrigin() + d, 30.0, false, false)
        if (a) {
            EX.link(a, b)
            EX.link(b, a)
        }
    }
}

// Elevators join the cabin areas of all their stops.
local stopless = ""
foreach (i, stops in A.elevators) {
    local cabin = []
    foreach (j, p in stops) {
        local a = NavMesh.GetNearestNavArea(p - Vector(0, 0, 36), 60.0, false, false),
            c = a ? a.GetCenter() : p
        if (a == null || abs(c.x - p.x) > a.GetSizeX() / 2 + 1 || abs(c.y - p.y) > a.GetSizeY() / 2 + 1 ||
            abs(a.GetZ(p) - p.z + 44) > 30) stopless += i + ":" + j + " "
        else cabin.push(a)
    }
    foreach (a in cabin) foreach (b in cabin) if (a != b) EX.link(a, b)
}
printl("NG_STOPLESS " + stopless)

// A target counts as reachable from the floor around it (items on tables and shelves),
// except for marked objects, where the top itself has to be reachable.
local around = [Vector(0, 0, 0)]
foreach (d in [40, 80])
    for (local g = 0; g < 360; g += 45)
        around.push(Vector(cos(g * 0.0174533) * d, sin(g * 0.0174533) * d, 0))
local exact = A.exact
foreach (i, p in EX.targets) {
    local l = [], ids = {}, mine = exact.find(i) != null
    foreach (k, d in around) {
        if (mine && k) break
        local a = NG.area(p + d)
        if (a && !(a.GetID() in ids)) {
            ids[a.GetID()] <- 1
            l.push(a)
        }
    }
    EX.near.push(l)
}

foreach (p in A.starts) EX.add(NG.area(p))
printl("NG_START " + EX.queue.len())

EX.step <- function() {
    local k = 0
    while (EX.queue.len() && k < 150) {
        k++
        local a = EX.queue.pop(), ca = a.GetCenter(), ax = a.GetSizeX() / 2, ay = a.GetSizeY() / 2
        if (a.GetID() in EX.links) foreach (o in EX.links[a.GetID()]) EX.add(o)
        for (local d = 0; d < 4; d++) {
            local q = {}
            a.GetAdjacentAreas(d, q)
            foreach (b in q) {
                if (b.GetID() in EX.seen) continue
                // Cross at the middle of the edge both areas share: leave "a", move at the
                // height of the higher one, and only then drop to "b".
                local cb = b.GetCenter(), bx = b.GetSizeX() / 2, by = b.GetSizeY() / 2, m, pa, pb
                if (d == 0 || d == 2) {
                    m = ((ca.x - ax > cb.x - bx ? ca.x - ax : cb.x - bx) +
                         (ca.x + ax < cb.x + bx ? ca.x + ax : cb.x + bx)) / 2
                    pa = Vector(EX.fit(m, ca.x, ax), d == 0 ? ca.y - ay : ca.y + ay, 0)
                    pb = Vector(EX.fit(m, cb.x, bx), d == 0 ? cb.y + by : cb.y - by, 0)
                } else {
                    m = ((ca.y - ay > cb.y - by ? ca.y - ay : cb.y - by) +
                         (ca.y + ay < cb.y + by ? ca.y + ay : cb.y + by)) / 2
                    pa = Vector(d == 1 ? ca.x + ax : ca.x - ax, EX.fit(m, ca.y, ay), 0)
                    pb = Vector(d == 1 ? cb.x - bx : cb.x + bx, EX.fit(m, cb.y, by), 0)
                }
                pa.z = a.GetZ(pa)
                pb.z = b.GetZ(pb)
                // The generator also links walls that only infected can climb.
                if (pb.z - pa.z > 62) continue
                local top = pa.z > pb.z ? pa.z : pb.z, ua = Vector(pa.x, pa.y, top),
                    ub = Vector(pb.x, pb.y, top)
                if (EX.clip(ca, pa) || (top - pa.z > 1 && EX.clip(pa, ua)) || EX.clip(ua, ub) ||
                    (top - pb.z > 1 && EX.clip(ub, pb)) || EX.clip(pb, cb)) continue
                // Areas that do not touch are linked across a gap or over something
                // between them, which only infected may be able to climb.
                if (EX.apart(ca, ax, ay, cb, bx, by) > 1 && !NG.crossing(pa, pb, top)) continue
                EX.add(b)
            }
        }
    }
    if (!EX.queue.len()) {
        if (EX.stage == 2) {
            EX.finish()
            return
        }
        // End of stage 1: report the targets without floor or without a route.
        local floorless = "", routeless = ""
        foreach (i, l in EX.near) {
            local ok = false
            foreach (a in l) if (a.GetID() in EX.seen) ok = true
            if (!l.len()) floorless += i + " "
            else if (!ok) routeless += i + " "
        }
        printl("NG_FLOORLESS " + floorless)
        printl("NG_ROUTELESS " + routeless)
        EX.stage = 2
        foreach (p in EX.targets) EX.add(NG.area(p))
    }
    DoEntFire("worldspawn", "RunScriptCode", "EX.step()", 0.02, null, null)
}

// Prints every area. Small batches: the game aborts the whole sequence when one step
// takes too long.
EX.finish <- function() {
    local t = {}
    NavMesh.GetAllAreas(t)
    foreach (a in t) EX.all.push(a)
    NG.t = 0.1
    for (local i = 0; i < EX.all.len(); i += 100) {
        local from = i
        NG.after(0.04, function() {
            for (local j = from; j < from + 100 && j < EX.all.len(); j++) {
                local a = EX.all[j], c = a.GetCenter()
                printl("NG_A " + a.GetID() + " " + c.x + " " + c.y + " " + c.z + " " +
                       a.GetSizeX() + " " + a.GetSizeY() + " " +
                       ((a.GetID() in EX.seen) ? EX.seen[a.GetID()] : 0) + " " +
                       a.GetSpawnAttributes())
            }
        })
    }
    NG.after(0.1, function() { printl("NG_EXPLORED " + EX.all.len()) })
}

EX.step()
