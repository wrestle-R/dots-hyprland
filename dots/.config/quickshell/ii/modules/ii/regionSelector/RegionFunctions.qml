pragma Singleton
import Quickshell

Singleton {
    id: root

    function layerTargets(layers, x, y) {
        const result = [];
        for (const layer of layers) {
            const name = layer.namespace;
            if (name.includes(":bar") || name.includes(":verticalBar") || name.includes(":dock")) continue;
            result.push({at: [layer.x - x, layer.y - y], size: [layer.w, layer.h], namespace: name});
        }
        return result;
    }

    function windowTargets(windows, workspace, x, y, layers) {
        const floating = [], tiled = [];
        for (const win of windows) {
            if (win.workspace?.id !== workspace || !win.at || !win.size) continue;
            // Compare both rectangles in coordinates local to this output.
            const region = {at: [win.at[0] - x, win.at[1] - y], size: win.size,
                            class: win.class, title: win.title};
            if (layers.some(layer => overlaps(region, layer))) continue;
            (win.floating ? floating : tiled).push(region);
        }
        return floating.concat(tiled);
    }

    function targetAt(regions, x, y) {
        for (const region of regions) {
            const dx = x - region.at[0], dy = y - region.at[1];
            if (dx >= 0 && dy >= 0 && dx <= region.size[0] && dy <= region.size[1]) return region;
        }
        return null;
    }

    function circleBounds(points, padding, x, y) {
        let left = points.length ? points[0].x : x, right = left;
        let top = points.length ? points[0].y : y, bottom = top;
        for (let i = 1; i < points.length; ++i) {
            const p = points[i];
            left = Math.min(left, p.x);
            right = Math.max(right, p.x);
            top = Math.min(top, p.y);
            bottom = Math.max(bottom, p.y);
        }
        return {x: left - padding, y: top - padding,
                width: right - left + 2 * padding, height: bottom - top + 2 * padding};
    }

    function overlaps(a, b) {
        return a.size[0] > 0 && a.size[1] > 0 && b.size[0] > 0 && b.size[1] > 0
            && a.at[0] < b.at[0] + b.size[0] && b.at[0] < a.at[0] + a.size[0]
            && a.at[1] < b.at[1] + b.size[1] && b.at[1] < a.at[1] + a.size[1];
    }

    function intersectionOverUnion(regionA, regionB) {
        // region: { at: [x, y], size: [w, h] }
        const ax1 = regionA.at[0], ay1 = regionA.at[1];
        const ax2 = ax1 + regionA.size[0], ay2 = ay1 + regionA.size[1];
        const bx1 = regionB.at[0], by1 = regionB.at[1];
        const bx2 = bx1 + regionB.size[0], by2 = by1 + regionB.size[1];

        const interX1 = Math.max(ax1, bx1);
        const interY1 = Math.max(ay1, by1);
        const interX2 = Math.min(ax2, bx2);
        const interY2 = Math.min(ay2, by2);

        const interArea = Math.max(0, interX2 - interX1) * Math.max(0, interY2 - interY1);
        const areaA = (ax2 - ax1) * (ay2 - ay1);
        const areaB = (bx2 - bx1) * (by2 - by1);
        const unionArea = areaA + areaB - interArea;

        return unionArea > 0 ? interArea / unionArea : 0;
    }

    function filterOverlappingImageRegions(regions) {
        let keep = [];
        let removed = new Set();
        for (let i = 0; i < regions.length; ++i) {
            if (removed.has(i)) continue;
            let regionA = regions[i];
            for (let j = i + 1; j < regions.length; ++j) {
                if (removed.has(j)) continue;
                let regionB = regions[j];
                if (overlaps(regionA, regionB)) {
                    // Compare areas
                    let areaA = regionA.size[0] * regionA.size[1];
                    let areaB = regionB.size[0] * regionB.size[1];
                    if (areaA <= areaB) {
                        removed.add(j);
                    } else {
                        removed.add(i);
                    }
                }
            }
        }
        for (let i = 0; i < regions.length; ++i) {
            if (!removed.has(i)) keep.push(regions[i]);
        }
        return keep;
    }

    function filterImageRegions(regions, windowRegions, threshold = 0.1) {
        // Remove image regions that overlap too much with any window region
        let filtered = regions.filter(region => {
            for (let i = 0; i < windowRegions.length; ++i) {
                if (intersectionOverUnion(region, windowRegions[i]) > threshold)
                    return false;
            }
            return true;
        });
        // Remove overlapping image regions, keep only the smaller one
        return filterOverlappingImageRegions(filtered);
    }
}
