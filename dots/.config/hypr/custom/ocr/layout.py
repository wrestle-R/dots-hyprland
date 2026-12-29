"""Plain-text reconstruction from text-box geometry, without rewriting recognized text."""
from bisect import insort
from dataclasses import dataclass
from statistics import median

@dataclass
class Region:
    left: float
    top: float
    right: float
    bottom: float
    text: str
    @property
    def height(self): return max(1.0,self.bottom-self.top)
    @property
    def center(self): return (self.top+self.bottom)/2


def _middle(ordered):
    n = len(ordered)
    if n % 2:
        return ordered[n // 2]
    return (ordered[n // 2 - 1] + ordered[n // 2]) / 2


class _Row:
    def __init__(self, item):
        self.items = [item]
        self.top, self.bottom = item.top, item.bottom
        self.heights = [item.height]
        self.centers = [item.center]
        self.center = item.center
        self.height = item.height

    def append(self, item):
        self.top = min(self.top, item.top)
        self.bottom = max(self.bottom, item.bottom)
        # Regions arrive in center order, but heights can vary within a row.
        self.items.append(item)
        self.centers.append(item.center)
        self.center = _middle(self.centers)
        insort(self.heights, item.height)
        self.height = _middle(self.heights)


def reconstruct(boxes,texts,edges=None):
    regions=[]
    for index,(box,text) in enumerate(zip(boxes,texts)):
        text=text.strip()
        if not text:continue
        xs=[float(p[0]) for p in box];ys=[float(p[1]) for p in box]
        left,right=edges[index] if edges else (min(xs),max(xs))
        regions.append(Region(left,min(ys),right,max(ys),text))
    if not regions:return ''
    # Cluster by vertical overlap, with a center-distance guard for adjacent lines.
    lines = []
    for item in sorted(regions, key=lambda r: (r.center, r.left)):
        best = None
        nearest = float('inf')
        center, height = item.center, item.height
        for line in lines[-4:]:
            overlap = min(item.bottom, line.bottom) - max(item.top, line.top)
            distance = abs(center - line.center)
            if (distance < nearest and overlap >= 0.40 * min(height, line.height)
                    and distance < 0.65 * max(height, line.height)):
                best, nearest = line, distance
        if best is None:
            lines.append(_Row(item))
        else:
            best.append(item)
    lines.sort(key=lambda line: line.center)
    centers = [line.center for line in lines]
    rows = [line.items for line in lines]
    for row in rows:
        row.sort(key=lambda r: r.left)
    anchor=min(row[0].left for row in rows)
    pitches=[(r.right-r.left)/len(r.text) for r in regions if len(r.text)>=15 and r.right>r.left]
    if not pitches:pitches=[(r.right-r.left)/len(r.text) for r in regions if len(r.text)>=5 and r.right>r.left]
    pitch=median(pitches) if pitches else median(r.height for r in regions)*0.55
    pitch=max(2.0,pitch)
    gaps=sorted(b-a for a,b in zip(centers,centers[1:]) if b>a)
    normal_gap=median(gaps[:max(1,(len(gaps)+1)//2)]) if gaps else 1
    result=[]
    for i,row in enumerate(rows):
        if i:
            blank=min(3,max(0,round((centers[i]-centers[i-1])/max(1,normal_gap))-1))
            result.extend(['']*blank)
        indent=min(120,max(0,round((row[0].left-anchor)/pitch)))
        line=' '*indent+row[0].text
        for left,right in zip(row,row[1:]):
            spaces=min(120,max(1,round((right.left-left.right)/pitch)))
            line+=' '*spaces+right.text
        result.append(line.rstrip())
    return '\n'.join(result)+'\n'
