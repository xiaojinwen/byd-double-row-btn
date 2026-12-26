"""量一张爱车页截图里第一个车控卡片的真实包围盒（连通域），不靠猜列/猜行。"""
import sys
from collections import deque

import numpy as np
from PIL import Image


def first_card_box(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(int)
    white = (a[:, :, 0] > 228) & (a[:, :, 1] > 228) & (a[:, :, 2] > 228)
    h, w = white.shape

    # 找「一排 5 个卡片」的那一行：白色横向段数最多
    best_y, best_n = None, 0
    for y in range(600, 1100):
        row = white[y]
        segs, s = 0, None
        for x in range(w):
            if row[x] and s is None:
                s = x
            elif not row[x] and s is not None:
                if x - s > 40:
                    segs += 1
                s = None
        if s is not None and w - s > 40:
            segs += 1
        if segs > best_n:
            best_n, best_y = segs, y
    if best_y is None:
        return None

    # 从该行第一个白段里取种子点做连通域
    row = white[best_y]
    s = None
    for x in range(w):
        if row[x] and s is None:
            s = x
        elif not row[x] and s is not None:
            break
    seed = (best_y, s + 5)

    seen = np.zeros_like(white, dtype=bool)
    q = deque([seed])
    seen[seed] = True
    minx = maxx = seed[1]
    miny = maxy = seed[0]
    while q:
        y, x = q.popleft()
        minx, maxx = min(minx, x), max(maxx, x)
        miny, maxy = min(miny, y), max(maxy, y)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            ny, nx = y + dy, x + dx
            if 0 <= ny < h and 0 <= nx < w and white[ny, nx] and not seen[ny, nx]:
                seen[ny, nx] = True
                q.append((ny, nx))
    return minx, miny, maxx - minx + 1, maxy - miny + 1


if __name__ == "__main__":
    for p in sys.argv[1:]:
        box = first_card_box(p)
        if not box:
            print("%-22s 没找到卡片" % p)
            continue
        x, y, cw, ch = box
        print("%-22s 卡片 x=%d y=%d  %d x %d px  =  %.1f x %.1f dp"
              % (p, x, y, cw, ch, cw / 2.625, ch / 2.625))
