"""Run with QuickShell's Python to check geometry and palette sampling locally."""
from pathlib import Path
import random
import runpy
import tempfile
import cv2
import numpy as np

folder = Path(__file__).resolve().parents[1]/'dots/.config/quickshell/ii/scripts/images'
scan = runpy.run_path(str(folder/'find_regions.py'))
wall = runpy.run_path(str(folder/'least_busy_region.py'))
sample = runpy.run_path(str(folder/'text_color.py'))
randomizer = random.Random(2026)
rng = np.random.default_rng(27)


def reference(boxes, threshold):
    keep = []
    for box in sorted(boxes, key=lambda b:b['width']*b['height'], reverse=True):
        if all(scan['iou'](previous, box) < threshold for previous in keep):
            keep.append(box)
    return keep


for i in range(100):
    boxes = [dict(x=randomizer.randrange(80), y=randomizer.randrange(80),
                  width=randomizer.randrange(1,40), height=randomizer.randrange(1,40)) for _ in range(55)]
    boxes += boxes[:4]
    threshold = (0,.35,.7,1)[i%4]
    assert scan['non_max_suppression'](boxes, threshold) == reference(boxes,threshold)
print('PASS overlap, ties, duplicates and thresholds')

with tempfile.TemporaryDirectory() as td:
    image = str(Path(td)/'screen.png')
    for n in range(1,60):
        pixels = rng.integers(0,256,(n,2*n+1),dtype=np.uint8)
        assert cv2.imwrite(image,pixels)
        assert scan['find_regions'](image,200,100)[0] == []
        if n<10:
            continue
        # Exercise a clipped border and a partial final tile.
        args = dict(region_width=7,region_height=6,horizontal_padding=1,vertical_padding=2,stride=3)
        values = [(float(np.var(pixels[y:y+6,x:x+7])),(x,y))
                  for y in range(2,n-6,3) for x in range(1,2*n+1-7+1,3)]
        for busy in (False, True):
            best = (max if busy else min)(values, key=lambda pair:pair[0])
            point, score = wall['find_least_busy_region'](image,busiest=busy,**args)
            assert point == best[1] and abs(score-best[0]) < 1e-8
print('PASS tiny captures and wallpaper search against direct variance')

for n in range(1,251):
    img = rng.integers(0,256,(1+n%4,n,3),dtype=np.uint8)
    if n%3==0:
        img[:,:n*19//20]=30
    if n%11==0:
        img.fill(193)
    bg = np.median(img[[0,0,-1,-1],[0,-1,0,-1]],axis=0).astype(int)
    d = np.linalg.norm(img.astype(int)-bg, axis=2)
    fg = np.median(img[d>=np.percentile(d,95)],axis=0)
    assert sample['colors'](img)=={'background':sample['to_hex'](bg),'text':sample['to_hex'](fg)}
print('PASS percentile ties, uniform backgrounds and exact foreground medians')
