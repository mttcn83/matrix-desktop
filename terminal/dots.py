"""Original Braille cell font for an evenly spaced 2x4 matrix in Ptyxis."""
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from pathlib import Path
from sys import argv

glyphs={'.notdef':TTGlyphPen(None).glyph()}
cmap={}
for mask in range(256):
    name='uni%04X'%(0x2800+mask)
    cmap[mask+0x2800]=name
    p=TTGlyphPen(None)
    for bit,(col,row) in enumerate([(0,0),(0,1),(0,2),(1,0),(1,1),(1,2),(0,3),(1,3)]):
        if not mask&(1<<bit):continue
        x=300+col*600
        y=1600-row*600
        r=188
        p.moveTo((x,y+r))
        p.qCurveTo((x+r,y+r),(x+r,y))
        p.qCurveTo((x+r,y-r),(x,y-r))
        p.qCurveTo((x-r,y-r),(x-r,y))
        p.qCurveTo((x-r,y+r),(x,y+r))
        p.closePath()
    glyphs[name]=p.glyph()
fb=FontBuilder(2048,isTTF=True)
fb.setupGlyphOrder(list(glyphs))
fb.setupCharacterMap(cmap)
fb.setupGlyf(glyphs)
fb.setupHorizontalMetrics({n:(1200,getattr(g,'xMin',0)) for n,g in glyphs.items()})
fb.setupHorizontalHeader(ascent=1900,descent=-480)
fb.setupNameTable({'familyName':'Matrix Dots','styleName':'Regular','fullName':'Matrix Dots Regular','psName':'MatrixDots-Regular','uniqueFontIdentifier':'MatrixDots-Regular-1.0','version':'Version 1.0'})
fb.setupOS2(sTypoAscender=1900,sTypoDescender=-480,usWinAscent=1900,usWinDescent=480)
fb.setupPost(isFixedPitch=1)
# Keep two installations of the same generated font byte-identical.
fb.font.recalcTimestamp = False
fb.font["head"].created = fb.font["head"].modified = 2082844800
fb.save(Path(argv[1]))
