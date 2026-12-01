#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SegFormer-b0 建筑分割 -> 矢量 GeoJSON。

在集群上跑（CPU）: module load apps/PyTorch/1.10/dtk-22.04-py37
输入: <work>/model/*（含 model.safetensors）、<work>/tiles.zip
输出: <out>/buildings.geojson / summary.json / mask.png / mask_preview.png

transformers 4.19 不认 safetensors，这里自带极简解析器，勿引入额外依赖。
"""
import argparse
import json
import math
import os
import zipfile

import cv2
import numpy as np
import torch

A = 6378245.0
EE = 0.00669342162296594323


def _tlat(x, y):
    r = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    r += (160.0 * math.sin(y / 12.0 * math.pi) + 320 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return r


def _tlon(x, y):
    r = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    r += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    r += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    r += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return r


def gcj2wgs(lon, lat):
    dlat = _tlat(lon - 105.0, lat - 35.0)
    dlon = _tlon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = 1 - EE * math.sin(radlat) ** 2
    sm = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((A * (1 - EE)) / (magic * sm) * math.pi)
    dlon = (dlon * 180.0) / (A / sm * math.cos(radlat) * math.pi)
    return lon - dlon, lat - dlat


def px_to_lonlat(gx, gy, z):
    n = 256.0 * (2 ** z)
    lon = gx / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * gy / n))))
    return gcj2wgs(lon, lat)


def local_m(lon, lat, lon0, lat0):
    return ((lon - lon0) * 111320.0 * math.cos(math.radians(lat0)),
            (lat - lat0) * 110540.0)


def ring_area_m2(pts, lon0, lat0):
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = local_m(pts[i][0], pts[i][1], lon0, lat0)
        x2, y2 = local_m(pts[(i + 1) % n][0], pts[(i + 1) % n][1], lon0, lat0)
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def ring_perimeter_m(pts, lon0, lat0):
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = local_m(pts[i][0], pts[i][1], lon0, lat0)
        x2, y2 = local_m(pts[(i + 1) % n][0], pts[(i + 1) % n][1], lon0, lat0)
        s += math.hypot(x2 - x1, y2 - y1)
    return s


def read_safetensors(path):
    with open(path, 'rb') as f:
        hlen = int(np.frombuffer(f.read(8), dtype='<u8')[0])
        hdr = json.loads(f.read(hlen).decode('utf-8'))
        body = f.read()
    dmap = {'F32': np.float32, 'F16': np.float16, 'I64': np.int64, 'I32': np.int32}
    out = {}
    for k, v in hdr.items():
        if k == '__metadata__':
            continue
        s, e = v['data_offsets']
        out[k] = np.frombuffer(body[s:e], dtype=dmap[v['dtype']]).reshape(v['shape'])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--work', default='.')
    ap.add_argument('--out', default='out')
    ap.add_argument('--chip', type=int, default=512)
    ap.add_argument('--stride', type=int, default=384)
    ap.add_argument('--threshold', type=float, default=0.5)
    ap.add_argument('--min-area-px', type=int, default=60)
    ap.add_argument('--approx-eps', type=float, default=1.2)
    ap.add_argument('--min-area-m2', type=float, default=12.0)
    ap.add_argument('--tta', action='store_true', help='水平翻转平均')
    args = ap.parse_args()

    work = os.path.abspath(args.work)
    model_dir = os.path.join(work, 'model')
    if not os.path.isfile(os.path.join(model_dir, 'model.safetensors')):
        model_dir = work  # 平铺上传时模型文件与脚本同级
    zip_path = os.path.join(work, 'tiles.zip')
    out_dir = os.path.join(work, args.out)
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    zf = zipfile.ZipFile(zip_path)
    parsed = []
    zoom = None
    for n in zf.namelist():
        if not n.lower().endswith('.jpg'):
            continue
        try:
            z, x, y = [int(v) for v in os.path.basename(n)[:-4].split('_')]
        except Exception:
            continue
        zoom = z
        parsed.append((x, y, n))
    print('tiles: %d zoom=%s' % (len(parsed), zoom))
    if not parsed:
        raise SystemExit('no tiles')

    minx = min(p[0] for p in parsed)
    maxx = max(p[0] for p in parsed)
    miny = min(p[1] for p in parsed)
    maxy = max(p[1] for p in parsed)
    W = (maxx - minx + 1) * 256
    H = (maxy - miny + 1) * 256
    mosaic = np.zeros((H, W, 3), dtype=np.uint8)
    for x, y, n in parsed:
        arr = cv2.imdecode(np.frombuffer(zf.read(n), dtype=np.uint8), cv2.IMREAD_COLOR)
        if arr is None:
            continue
        mosaic[(y - miny) * 256:(y - miny) * 256 + 256,
               (x - minx) * 256:(x - minx) * 256 + 256] = arr
    print('mosaic: %dx%d' % (W, H))
    cv2.imwrite(os.path.join(out_dir, 'mosaic.png'), mosaic)

    from transformers import SegformerConfig, SegformerForSemanticSegmentation
    cfg = SegformerConfig.from_pretrained(model_dir)
    model = SegformerForSemanticSegmentation(cfg)
    sd = read_safetensors(os.path.join(model_dir, 'model.safetensors'))
    sd = {k: torch.from_numpy(np.ascontiguousarray(v)) for k, v in sd.items()}
    missing, unexpected = model.load_state_dict(sd, strict=False)
    print('missing=%d unexpected=%d' % (len(missing), len(unexpected)))
    if len(missing) > 4:
        print('WARN missing keys:', missing[:8])
    model.eval()
    torch.set_grad_enabled(False)

    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)

    CHIP, STRIDE = args.chip, args.stride
    full = np.zeros((H, W), dtype=np.float32)
    cnt = np.zeros((H, W), dtype=np.float32)
    ys = list(range(0, max(1, H - CHIP + 1), STRIDE))
    xs = list(range(0, max(1, W - CHIP + 1), STRIDE))
    if H >= CHIP and ys[-1] != H - CHIP:
        ys.append(H - CHIP)
    if W >= CHIP and xs[-1] != W - CHIP:
        xs.append(W - CHIP)
    total = len(ys) * len(xs)
    k = 0
    for y0 in ys:
        for x0 in xs:
            chip = mosaic[y0:y0 + CHIP, x0:x0 + CHIP]
            if chip.shape[0] != CHIP or chip.shape[1] != CHIP:
                continue
            k += 1
            img = cv2.cvtColor(chip, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
            img = (img - mean) / std
            t = torch.from_numpy(img.transpose(2, 0, 1)[None]).float()
            logits = model(pixel_values=t).logits
            prob = torch.softmax(logits, dim=1)[0, 1]
            if args.tta:
                t2 = torch.from_numpy(img[:, ::-1].copy().transpose(2, 0, 1)[None]).float()
                p2 = torch.softmax(model(pixel_values=t2).logits, dim=1)[0, 1]
                p2 = torch.flip(p2, dims=[2])
                prob = (prob + p2) / 2.0
            prob = torch.nn.functional.interpolate(
                prob[None, None], size=(CHIP, CHIP), mode='bilinear', align_corners=False)[0, 0]
            full[y0:y0 + CHIP, x0:x0 + CHIP] += prob.numpy()
            cnt[y0:y0 + CHIP, x0:x0 + CHIP] += 1.0
            if k % 5 == 0 or k == total:
                print('  chip %d/%d' % (k, total))

    prob_map = np.where(cnt > 0, full / np.maximum(cnt, 1e-6), 0)
    np.save(os.path.join(out_dir, 'prob.npy'), prob_map.astype(np.float16))
    mask = (prob_map > args.threshold).astype(np.uint8) * 255
    cv2.imwrite(os.path.join(out_dir, 'mask.png'), mask)
    prev = mosaic.copy()
    prev[mask > 0] = (prev[mask > 0] * 0.35 + np.array([0, 0, 255]) * 0.65).astype(np.uint8)
    cv2.imwrite(os.path.join(out_dir, 'mask_preview.png'), prev)

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    feats = []
    for c in contours:
        if cv2.contourArea(c) < args.min_area_px:
            continue
        ap_poly = cv2.approxPolyDP(c, args.approx_eps, True)
        if len(ap_poly) < 3:
            continue
        pts = []
        for p in ap_poly.reshape(-1, 2):
            lon, lat = px_to_lonlat(minx * 256 + float(p[0]), miny * 256 + float(p[1]), zoom)
            if not pts or abs(lon - pts[-1][0]) + abs(lat - pts[-1][1]) > 1e-8:
                pts.append([lon, lat])
        if len(pts) < 3:
            continue
        pts.append(pts[0])
        lon0 = sum(p[0] for p in pts[:-1]) / (len(pts) - 1)
        lat0 = sum(p[1] for p in pts[:-1]) / (len(pts) - 1)
        area = ring_area_m2(pts[:-1], lon0, lat0)
        if area < args.min_area_m2:
            continue
        feats.append({
            'type': 'Feature',
            'geometry': {'type': 'Polygon', 'coordinates': [pts]},
            'properties': {
                'area_m2': round(area, 1),
                'perimeter_m': round(ring_perimeter_m(pts[:-1], lon0, lat0), 1),
                'cx': round(lon0, 7), 'cy': round(lat0, 7),
                'vertices': len(pts) - 1,
                'source': 'segformer-b0-building-footprints',
            },
        })
    feats.sort(key=lambda f: -f['properties']['area_m2'])

    with open(os.path.join(out_dir, 'buildings.geojson'), 'w') as f:
        json.dump({'type': 'FeatureCollection',
                   'crs': {'type': 'name',
                           'properties': {'name': 'urn:ogc:def:crs:OGC:1.3:CRS84'}},
                   'features': feats}, f, ensure_ascii=False)

    areas = [f['properties']['area_m2'] for f in feats]
    summary = {
        'tiles': len(parsed), 'zoom': zoom, 'mosaic_px': [W, H],
        'threshold': args.threshold, 'tta': bool(args.tta),
        'min_area_px': args.min_area_px, 'chip': CHIP, 'stride': STRIDE,
        'buildings': len(feats),
        'total_area_m2': round(sum(areas), 1),
        'median_area_m2': round(float(np.median(areas)), 1) if areas else 0,
        'max_area_m2': max(areas) if areas else 0,
        'area_gt_100': len([a for a in areas if a > 100]),
        'area_gt_500': len([a for a in areas if a > 500]),
    }
    with open(os.path.join(out_dir, 'summary.json'), 'w') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print('DONE')


if __name__ == '__main__':
    main()
