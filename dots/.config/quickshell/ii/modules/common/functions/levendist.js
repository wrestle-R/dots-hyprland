// Original code from https://github.com/koeqaife/hyprland-material-you
// Original code license: GPLv3
// Translated to Js from Cython with an LLM and reviewed

// Compare one pattern against a full string and all its windows without
// copying substrings. Like the original scorer, count UTF-16 code units.
function distanceReader(pattern) {
    const n = pattern.length;
    if (n === 0) return (text, start, end) => end - start;

    if (n <= 31) {
        // Myers' bit-vector edit distance. One bit per pattern position,
        // with the highest pattern bit tracking the last row of the matrix.
        const masks = Object.create(null);
        for (let i = 0; i < n; ++i) {
            const ch = pattern.charCodeAt(i);
            masks[ch] = (masks[ch] | 0) | (1 << i);
        }
        const high = 1 << (n - 1);
        return (text, start, end) => {
            let positive = -1, negative = 0, distance = n;
            for (let i = start; i < end; ++i) {
                const equal = masks[text.charCodeAt(i)] | 0;
                const vertical = equal | negative;
                const horizontal = (((equal & positive) + positive) ^ positive) | equal;
                let plus = negative | ~(horizontal | positive);
                let minus = positive & horizontal;
                if (plus & high) ++distance;
                if (minus & high) --distance;
                plus = (plus << 1) | 1;
                minus <<= 1;
                positive = minus | ~(vertical | plus);
                negative = plus & vertical;
            }
            return distance;
        };
    }

    // Longer patterns need more bits than one JS integer. Reuse one row.
    const row = new Array(n + 1);
    return (text, start, end) => {
        for (let j = 0; j <= n; ++j) row[j] = j;
        for (let i = start; i < end; ++i) {
            const ch = text.charCodeAt(i);
            let diagonal = row[0]++;
            for (let j = 1; j <= n; ++j) {
                const above = row[j];
                const cost = pattern.charCodeAt(j - 1) === ch ? 0 : 1;
                row[j] = Math.min(above + 1, row[j - 1] + 1, diagonal + cost);
                diagonal = above;
            }
        }
        return row[n];
    };
}

function levenshteinDistance(a, b) {
    if (a.length > b.length) return levenshteinDistance(b, a);
    if (b.includes(a)) return b.length - a.length;
    return distanceReader(a)(b, 0, b.length);
}

// Called after excluding an exact substring, so a one-edit match is optimal.
function bestPartial(read, text, size) {
    let best = size;
    for (let i = 0; i <= text.length - size && best > 1; ++i)
        best = Math.min(best, read(text, i, i + size));
    return 1 - best / size;
}

function partialRatio(pattern, text) {
    if (text.includes(pattern)) return 1;
    if (pattern.length > text.length) return 0;
    return bestPartial(distanceReader(pattern), text, pattern.length);
}

function scorePair(pattern, text, textMode) {
    if (pattern === text) return 1;
    if (pattern.length > text.length) return scorePair(text, pattern, textMode);

    const size = pattern.length;
    const length = text.length;
    const diff = length - size;
    const exact = text.includes(pattern);
    let full, part;
    if (exact) {
        full = 1 - diff / length;
        part = 1;
    } else {
        // A missing single UTF-16 code unit gives zero similarity and no prefix bonus.
        if (size === 1) return 0;
        const read = distanceReader(pattern);
        full = 1 - read(text, 0, length) / length;
        part = diff ? bestPartial(read, text, size) : full;
    }

    let prefix = 0;
    while (prefix < size && pattern[prefix] === text[prefix]) ++prefix;
    let score;
    if (textMode) {
        score = 0.4 * full + 0.6 * part;
        if (diff >= 10) score -= 0.02 * diff / length;
        score += 0.01 * prefix;
        if (exact) score += 0.2;
    } else {
        score = 0.85 * full + 0.15 * part;
        if (size && !prefix) score -= 0.05;
        if (diff >= 3) score -= 0.05 * diff / length;
        score += 0.02 * prefix;
        if (exact) score += 0.06;
    }
    return Math.max(0, Math.min(1, score));
}

function computeScore(a, b) {
    return scorePair(a, b, false);
}

function computeTextMatchScore(a, b) {
    return scorePair(a, b, true);
}
