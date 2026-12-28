"""Original overhead koi. Paint in dot coordinates at build time only."""
import cairo
from math import sin, cos, pi, hypot

def pond(phase, width=92, height=76):
    surface=cairo.ImageSurface(cairo.FORMAT_A8,width,height)
    p=cairo.Context(surface)
    p.scale(width/92,height/76)
    p.set_antialias(cairo.ANTIALIAS_NONE)
    p.set_operator(cairo.OPERATOR_SOURCE)
    p.set_line_cap(cairo.LINE_CAP_ROUND)
    p.set_line_join(cairo.LINE_JOIN_ROUND)
    def paint(c):p.set_source_rgba(1,1,1,c/255)
    def path(data,fill=0,stroke=None,pen=1):
        p.new_path()
        for e in data:
            if len(e)==2:
                if p.has_current_point():p.line_to(*e)
                else:p.move_to(*e)
            else:p.curve_to(*e)
        if fill is not None:paint(fill);p.fill_preserve()
        if stroke is not None:
            paint(stroke);p.set_line_width(pen);p.stroke()
        else:p.new_path()
    def line(d,c=0,pen=1):path(d,None,c,pen)
    def dot(x,y,r,c):
        p.new_path();p.arc(x,y,r,0,2*pi);paint(c);p.fill()
    phi=2*pi*phase
    a,b=sin(phi),sin(phi-.94)
    # A few breaks of reflected light on the water.
    for x,y,l in [(13,59,19),(35,59,6),(19,63,24),(10,63,6),(7,67,14),(25,67,9)]:
        x+=1.4*sin(phi+y)
        line([(x,y),(x+l,y)],5,1.26)
    # The fins follow the spine with a slight delay.
    tail=sin(phi-1.3)
    for edge,weight in [(0,5.2),(1,1.2)]:
        path([(35,44),(45,51,55,42+b*4,65,47+tail*5),(73,51+b,73,49+tail*6,83,44+tail*6),
            (80,53+tail*5,71,58+tail*5,59,56+tail*3),(69,61+b*4,70,71,81,70),
            (63,78+tail,54,68,49,59+b*3),(44,53+b*3,36,54,35,44)],1,edge,weight)
        path([(36,17),(23,7+a*3,14,11,5,6+a*3),(7,17,18,24+a*3,32,23),(36,17)],1,edge,weight)
        path([(46,30),(43,39,52+b*4,42,51+b*5,46),(64+b*4,41,62+b*3,29,56,24),(46,30)],1,edge,weight)
        path([(36,46),(27,53,17,49,11,56+a*3),(12,50,14,44,24,41),(36,46)],1,edge,weight)
    for i in range(3):
        line([(33,20+i*.6),(24,19-i*2,17,19-i*2+a,10+i*3,12+a*3)],0,1)
        line([(49+i*2,30),(47+i*4,33,54+i+b*4,35,52+i*2+b*4,42-i*2)],0,1)
        line([(18+i*3,49-i*.5),(22,45+i*2,25,47+i*.8,27,46)],0,1)
    for i in range(3):
        line([(43,49+b),(53,48+i*1.5+b*3,62,48+tail*5+i*3,75-i*4,51+tail*5+i*2)],0,1.15)
        line([(44,50+b),(55,53+i*3+b*2,59-i*2,64+i,72-i*4,69-i*2+tail)],0,1.15)
    body=[(81,13),(79,6,66,2,45,9),(29,13,16,23,17,35),
          (18,49,34,54,46,53+b*2),(49,53+b*2,49,49+b*2,45,48+b*2),
          (32,44,31,37,42,33),(51,30,64,30,74,23),(79,20,82,16,81,13)]
    path(body,1,0,4)
    path(body,1)
    line([(42,50+b*2),(51,51+b*2)],1,4)
    # Lacquer markings. Work within the silhouette so the flank stays legible.
    dot(61,14,5.25,2)
    path([(43,12),(46,12,49,10,51,13),(54,17,48,18,50,21),
          (51,24,46,28,40,27),(38,23,33,25,35,20),(37,18,37,13,43,12)],2)
    path([(23,27),(29,24,32,28,30,34),(27,37,33,40,29,43),
          (25,44,20,39,20,34),(21,30,24,31,23,27)],2)
    path([(35,47),(37,44,43,48+b,42,51+b),(37,53+b,32,49,35,47)],2)
    # Gills, eyes, whiskers and dorsal ridge.
    line([(54,12),(53,16,55,21,58,23)],0,1.25)
    dot(71.5,13.5,1.99,0);dot(72.5,12.5,.7,1)
    line([(78,17),(81,18,82,20,82,22+a*.6)],1,1.18)
    line([(79,16),(83,16,85,18,86,19+a*.6)],1,1)
    line([(41,20),(30,22,23,37,37,46)],0,1.7)
    line([(38,21),(29,26,27,37,37,43)],1,1.3)
    line([(45,25),(36,27,31,31,30,35)],0,1)
    for x,y in [(31,18),(28,21),(37,28),(34,31),(25,25),(50,26),(43,30),(29,42)]:
        dot(x,y,.88,0)
    # Paired bubbles drift a few pixels without crossing the silhouette.
    for i,(x,y,r) in enumerate([(9.5,33,3.2),(6,25,1.35),(78,33,2.9),(84,28,1.4)]):
        p.new_path();p.arc(x+.75*sin(phi+i),y+cos(phi+i),r,0,2*pi)
        paint(6 if i%2 else 9)
        p.set_line_width(1.15);p.stroke()
    surface.flush()
    data=bytes(surface.get_data());stride=surface.get_stride()
    return lambda x,y:data[y*stride+x]
