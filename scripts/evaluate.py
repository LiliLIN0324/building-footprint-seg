#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""建筑轮廓精度评估：召回 / 精确率 / IoU / 面积误差。

    python scripts/evaluate.py --truth truth.geojson --pred out/buildings.geojson --iou 0.5

只依赖标准库。IoU 用 0.5 m 网格扫描线栅格化近似（不是解析解），
报数时说明是栅格近似；对建筑这种尺度，误差通常 <2%。
"""
import argparse
import json
import math

STEP = 0.5  # 网格边长（米）

def load(path):
    with open(path, encoding='utf-8') as f:
        gj = json.load(f)
    out = []
    for feat in gj.get('features', []):
        geom = feat.get('geometry') or {}
        if geom.get('type') == 'Polygon':
            rings = [geom['coordinates'][0]]
        elif geom.get('type') == 'MultiPolygon':
            rings = [p[0] for p in geom['coordinates']]
        else:
            continue
        for r in rings:
            if len(r) >= 3:
                out.append([[float(x), float(y)] for x, y in r])
    return out


def shoelace_m2(ring):
    lat0 = sum(p[1] for p in ring) / len(ring)
    k = math.cos(math.radians(lat0)) * 111320.0
    s = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0] * k, ring[i][1] * 110540.0
        x2, y2 = ring[(i + 1) % n][0] * k, ring[(i + 1) % n][1] * 110540.0
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def rasterize(ring, box, step=STEP):
    """扫描线填充，返回格元集合 (i, j)。"""
    minx, miny, maxx, maxy = box
    nx = int(math.ceil((maxx - minx) / step)) + 1
    ny = int(math.ceil((maxy - miny) / step)) + 1
    cells = set()
    edges = []
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i]
        x2, y2 = ring[(i + 1) % n]
        if y1 != y2:
            edges.append((x1, y1, x2, y2))
    for j in range(ny):
        y = miny + (j + 0.5) * step
        xs = []
        for x1, y1, x2, y2 in edges:
            if (y1 <= y < y2) or (y2 <= y < y1):
                t = (y - y1) / (y2 - y1)
                xs.append(x1 + t * (x2 - x1))
        xs.sort()
        for k in range(0, len(xs) - 1, 2):
            ia = int(math.floor((xs[k] - minx) / step))
            ib = int(math.floor((xs[k + 1] - minx) / step))
            for i in range(max(0, ia), min(nx, ib + 1)):
                cells.add((i, j))
    return cells


def bbox(ring):
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def iou(a, b):
    ba, bb = bbox(a), bbox(b)
    box = (min(ba[0], bb[0]), min(ba[1], bb[1]), max(ba[2], bb[2]), max(ba[3], bb[3]))
    sa, sb = rasterize(a, box), rasterize(b, box)
    inter = len(sa & sb)
    union = len(sa | sb)
    return (inter / union) if union else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--truth', required=True)
    ap.add_argument('--pred', required=True)
    ap.add_argument('--iou', type=float, default=0.5)
    ap.add_argument('--out', default='')
    args = ap.parse_args()

    truth, pred = load(args.truth), load(args.pred)
    print('truth=%d pred=%d  IoU 阈值=%.2f' % (len(truth), len(pred), args.iou))

    used = set()
    matched = []
    for ti, t in enumerate(truth):
        tb = bbox(t)
        best, best_iou, best_j = None, 0.0, -1
        for pj, p in enumerate(pred):
            if pj in used:
                continue
            pb = bbox(p)
            if pb[2] < tb[0] or pb[0] > tb[2] or pb[3] < tb[1] or pb[1] > tb[3]:
                continue
            v = iou(t, p)
            if v > best_iou:
                best, best_iou, best_j = p, v, pj
        if best is not None and best_iou >= args.iou:
            used.add(best_j)
            ta, pa = shoelace_m2(t), shoelace_m2(best)
            matched.append({'truth_idx': ti, 'pred_idx': best_j, 'iou': round(best_iou, 3),
                            'truth_m2': round(ta, 1), 'pred_m2': round(pa, 1),
                            'area_ratio': round(pa / ta, 3) if ta else None})

    tp = len(matched)
    recall = tp / len(truth) if truth else 0.0
    precision = tp / len(pred) if pred else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    ious = sorted(m['iou'] for m in matched)
    ratios = sorted(m['area_ratio'] for m in matched if m['area_ratio'])

    def pct(v, q):
        if not v:
            return None
        return round(v[min(len(v) - 1, int(q * len(v)))], 3)

    report = {
        'truth': len(truth), 'pred': len(pred), 'matched': tp,
        'recall': round(recall, 3), 'precision': round(precision, 3), 'f1': round(f1, 3),
        'iou_threshold': args.iou,
        'iou_mean': round(sum(ious) / len(ious), 3) if ious else None,
        'iou_p10': pct(ious, 0.1), 'iou_median': pct(ious, 0.5),
        'area_ratio_median': pct(ratios, 0.5),
        'area_ratio_p10': pct(ratios, 0.1), 'area_ratio_p90': pct(ratios, 0.9),
        'unmatched_truth': len(truth) - tp,
        'unmatched_pred': len(pred) - tp,
        'matches': matched[:50],
    }
    print(json.dumps({k: v for k, v in report.items() if k != 'matches'},
                     ensure_ascii=False, indent=2))
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print('saved', args.out)


if __name__ == '__main__':
    main()
