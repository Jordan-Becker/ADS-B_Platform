"""Render an offline graticule or local Natural Earth GeoJSON in nautical miles."""
from html import escape
import json
import math


def render(site, earth=None):
    lat0, lon0 = map(math.radians, (site['lat'], site['lon']))
    south, north = max(-90, site['lat']-13), min(90, site['lat']+13)
    def xy(point):
        lon,lat=map(math.radians, point[:2])
        delta=lon-lon0
        x=math.cos(lat)*math.sin(delta)
        y=math.cos(lat0)*math.sin(lat)-math.sin(lat0)*math.cos(lat)*math.cos(delta)
        dot=math.sin(lat0)*math.sin(lat)+math.cos(lat0)*math.cos(lat)*math.cos(delta)
        r=math.hypot(x,y)
        if r < 1e-12:
            return (0,0) if dot>0 else (99999,99999)
        k=3440.065*math.atan2(r,dot)/r
        return x*k,-y*k

    def path(points,closed=False):
        if not points or not any(south<=p[1]<=north for p in points):
            return ''
        pts=[xy(p) for p in points]
        if not any(abs(x)<=620 and abs(y)<=520 for x,y in pts):
            return ''
        if closed:
            return 'M'+' '.join(f'{x:.2f},{y:.2f}' for x,y in pts)+'Z'
        result=[]
        moving=False
        for x,y in pts:
            if abs(x)>810 or abs(y)>680:
                moving=False
                continue
            result.append(('L' if moving else 'M')+f'{x:.2f},{y:.2f}')
            moving=True
        return ''.join(result)

    svg=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="-540 -440 1080 880">',
         '<title>Station projection in nautical miles</title>',
         '<rect x="-540" y="-440" width="1080" height="880" fill="#1d1d1b"/>']
    if not earth:
        # Geographic parallels and meridians. Normalize across the date line.
        step=2 if abs(site['lat']) < 70 else 10
        lines=[path([(x, y/4) for y in range(-360,361)]) for x in range(-180,180,step)]
        lines+=[path([(site['lon']+x/4,y) for x in range(-720,721)]) for y in range(-88,89,2)]
        svg.append('<g fill="none" stroke="#46433d" stroke-width="0.7"><path d="'+''.join(lines)+'"/></g>')
    else:
        def features(layer):
            return json.loads((earth/('ne_'+layer+'.geojson')).read_text(encoding='utf-8'))['features']
        def geometry(g):
            if not g: return ''
            t,c=g.get('type'),g.get('coordinates')
            if t=='LineString': return path(c)
            if t=='MultiLineString': return ''.join(path(p) for p in c)
            if t=='Polygon': return ''.join(path(p,True) for p in c)
            if t=='MultiPolygon': return ''.join(path(p,True) for polygon in c for p in polygon)
            return ''
        for layer,fill,stroke,width in [('50m_lakes','#343331','#7b756d',0.55),
                                        ('50m_rivers_lake_centerlines','none','#625e56',0.65),
                                        ('50m_admin_1_states_provinces_lines','none','#706b62',0.95)]:
            svg.append(f'<g fill="{fill}" stroke="{stroke}" stroke-width="{width}" stroke-linejoin="round">')
            for f in features(layer):
                d=geometry(f['geometry'])
                if d:svg.append(f'<path d="{d}"/>')
            svg.append('</g>')
        choices=[]
        for f in features('10m_populated_places_simple'):
            if not f.get('geometry'): continue
            point=f['geometry']['coordinates']
            if not south<=point[1]<=north: continue
            x,y=xy(point)
            name=f['properties']['name']
            pop=f['properties'].get('pop_max') or 0
            if name and -505<x<490 and -425<y<425 and (pop>=120000 or math.hypot(x,y)<105):
                choices.append((pop,name,x,y))
        placed=[(0,0)]
        for _,name,x,y in sorted(choices,reverse=True):
            if any(abs(x-a)<42 and abs(y-b)<15 for a,b in placed):continue
            placed.append((x,y))
            svg.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="1.6" fill="#b1aaa0"/><text x="{x+3:.1f}" y="{y-2:.1f}" fill="#c9c3ba" font-family="sans-serif" font-size="7" stroke="#1d1d1b" stroke-width="1.8" paint-order="stroke">{escape(name)}</text>')
    svg.append('</svg>')
    return ('\n'.join(svg)+'\n').encode()
