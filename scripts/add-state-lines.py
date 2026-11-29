"""US state lines (us-atlas states-10m topojson) -> a second path in the trip maps, under the coast stroke.
Same projection as make-caribbean-map.py: x=(lon-LON0)*K*S, y=(LAT1-lat)*S. Only borders two states
share are drawn (the coast is already the land outline). Run again to replace the lines.

  add-state-lines.py states-10m.json web/img/caribbean.svg
  add-state-lines.py states-10m.json web/img/north.svg
states-10m.json: https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/states-10m.json"""
import json, math, re, sys
LON0, LAT1 = -98.0, 33.0
K = math.cos(math.radians(22)); S = 30.0
topo = json.load(open(sys.argv[1]))
svg_file = sys.argv[2]
svg = open(svg_file).read()
x0, y0, w, h = map(float, re.search(r'viewBox="([^"]+)"', svg).group(1).split())
sc, tr = topo['transform']['scale'], topo['transform']['translate']

uses = {}
for g in topo['objects']['states']['geometries']:
    polys = [g['arcs']] if g['type'] == 'Polygon' else g['arcs']
    for poly in polys:
        for ring in poly:
            for i in ring:
                uses[i if i >= 0 else ~i] = uses.get(i if i >= 0 else ~i, 0) + 1


def rdp(pts, eps):
    keep = [False] * len(pts); keep[0] = keep[-1] = True; st = [(0, len(pts) - 1)]
    while st:
        a, b = st.pop(); (x1, y1), (x2, y2) = pts[a], pts[b]; dx, dy = x2 - x1, y2 - y1; L = math.hypot(dx, dy)
        dm, ix = 0, 0
        for i in range(a + 1, b):
            x, y = pts[i]; d = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / L if L else math.hypot(x - x1, y - y1)
            if d > dm: dm, ix = d, i
        if dm > eps: keep[ix] = True; st += [(a, ix), (ix, b)]
    return [p for p, k in zip(pts, keep) if k]


def seg_on_map(a, b, m=4):
    return (min(a[0], b[0]) <= x0 + w + m and max(a[0], b[0]) >= x0 - m and
            min(a[1], b[1]) <= y0 + h + m and max(a[1], b[1]) >= y0 - m)


d = []
for n, arc in enumerate(topo['arcs']):
    if uses.get(n) != 2:
        continue
    x = y = 0; xy = []
    for dx, dy in arc:
        x += dx; y += dy
        lon, lat = x * sc[0] + tr[0], y * sc[1] + tr[1]
        xy.append(((lon - LON0) * K * S, (LAT1 - lat) * S))
    # a segment is kept when its box overlaps the map, so a long straight border whose ends are
    # both off this map (or one end off it) still draws; the SVG's viewBox clips the overhang
    keep = [i for i in range(len(xy) - 1) if seg_on_map(xy[i], xy[i + 1])]
    runs = []
    for i in keep:
        if runs and runs[-1][-1] == i:
            runs[-1].append(i + 1)
        else:
            runs.append([i, i + 1])
    for r in runs:
        s = rdp([xy[i] for i in r], 0.25)
        d.append('M' + ' '.join('%.1f,%.1f' % q for q in s).replace('.0,', ',').replace('.0 ', ' '))
path = ''.join(d)
layer = (f'<path id="states" d="{path}" fill="none" stroke="#B9A57A" stroke-width="0.6" '
         f'stroke-dasharray="3 2" stroke-linejoin="round"/>')
svg = re.sub(r'<path id="states"[^>]*/>', '', svg)
svg = svg.replace('</svg>', layer + '</svg>')
open(svg_file, 'w').write(svg)
print(svg_file, len(d), 'lines', len(path), 'chars')
