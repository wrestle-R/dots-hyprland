#!/usr/bin/env python3
"""Estimate overlay colors from one PNG on stdin or a batch of screenshot regions."""
import json
import sys

import cv2
import numpy as np


def to_hex(bgr):
    return "#{:02x}{:02x}{:02x}".format(*map(int, reversed(bgr)))


def colors(image):
    corners = image[[0, 0, -1, -1], [0, -1, 0, -1]]
    background = np.median(corners, axis=0).astype(np.int16)
    # Squared distances have the same order. Widen before multiplying since
    # three squared channel differences can sum to 195075.
    delta = image.astype(np.int16)
    delta -= background
    distances = np.einsum("ijk,ijk->ij", delta, delta, dtype=np.int32)
    del delta
    # >= the linear 95th percentile selects the upper rank and all its ties.
    rank = (95 * (distances.size - 1) + 99) // 100
    threshold = np.partition(distances, rank, axis=None)[rank]
    mask = (distances >= threshold).view(np.uint8)
    count = cv2.countNonZero(mask)
    ranks = [(count - 1) // 2, count // 2]
    text = []
    for channel in range(3):
        # OpenCV histogram counts are exact through 2**24. Use integer bins
        # beyond that bound, even for a uniform image where every pixel ties.
        if count <= 2**24:
            hist = cv2.calcHist([image], [channel], mask, [256], [0, 256]).ravel()
        else:
            hist = np.bincount(image[:, :, channel][mask != 0], minlength=256)
        middle = hist.cumsum().searchsorted(ranks, side="right")
        text.append(middle.sum() // 2)
    return {"background": to_hex(background), "text": to_hex(text)}


def region_colors(image, rect):
    if not isinstance(rect, list) or len(rect) != 4 or not all(type(v) is int for v in rect):
        return None
    x, y, w, h = rect
    if w <= 0 or h <= 0:
        return None
    crop = image[max(y, 0):max(y+h, 0), max(x, 0):max(x+w, 0)]
    return colors(crop) if crop.size else None


def get_color_from_stdin():
    data = sys.stdin.buffer.read()
    if not data:
        return {"error": "No data received via stdin"}
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return {"error": "Could not decode image data"}
    return colors(image)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--regions":
        regions = json.load(sys.stdin)
        image = cv2.imread(sys.argv[2], cv2.IMREAD_COLOR)
        result = [region_colors(image, rect) for rect in regions] if image is not None else []
    else:
        result = get_color_from_stdin()
    print(json.dumps(result))
