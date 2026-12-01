#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""取模型权重与卫星瓦片。

模型: songhieng/segformer-b0-building-footprints (SegFormer-b0, 2 类: background/building)
瓦片: 高德卫星底图 (style=6), GCJ-02 网格

只依赖标准库。高端口/断点需求没有，重跑会跳过已存在文件。
"""
import argparse
import json
import math
import os
import sys
import urllib.request
import zipfile

MODEL_REPO = 'songhieng/segformer-b0-building-footprints'
MODEL_HOST = 'https://huggingface.co'
MODEL_FILES = ['config.json', 'preprocessor_config.json', 'model.safetensors']
TILE_TEMPLATES = [
    'https://webst0{s}.is.autonavi.com/appmaptile?style=6&x={x}&y={y}&z={z}',
]
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) building-footprint-seg/1.0'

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


def wgs2gcj(lon, lat):
    dlat = _tlat(lon - 105.0, lat - 35.0)
    dlon = _tlon(lon - 105.0, lat - 35.0)
    radlat = lat / 180.0 * math.pi
    magic = 1 - EE * math.sin(radlat) ** 2
    sm = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((A * (1 - EE)) / (magic * sm) * math.pi)
    dlon = (dlon * 180.0) / (A / sm * math.cos(radlat) * math.pi)
    return lon + dlon, lat + dlat


def lon2x(lon, z):
    return int(math.floor((lon + 180.0) / 360.0 * (2 ** z)))


def lat2y(lat, z):
    r = math.radians(lat)
    return int(math.floor((1.0 - math.log(math.tan(r) + 1.0 / math.cos(r)) / math.pi) / 2.0 * (2 ** z)))


def fetch(url, path, retries=2):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return os.path.getsize(path)
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    last = None
    for _ in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                data = r.read()
            with open(path, 'wb') as f:
                f.write(data)
            return len(data)
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError('%s -> %s' % (url, last))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--bbox', required=True, help='WGS84: minLon,minLat,maxLon,maxLat')
    ap.add_argument('--zoom', type=int, default=18)
    ap.add_argument('--out', default='./work')
    ap.add_argument('--margin', type=float, default=0.0006,
                    help='外围留边（度），默认约 60m，避免边缘建筑被切断')
    ap.add_argument('--skip-model', action='store_true')
    args = ap.parse_args()

    model_dir = os.path.join(args.out, 'model')
    tile_dir = os.path.join(args.out, 'tiles')
    for d in (model_dir, tile_dir):
        if not os.path.isdir(d):
            os.makedirs(d)

    if not args.skip_model:
        for name in MODEL_FILES:
            url = '%s/%s/resolve/main/%s' % (MODEL_HOST, MODEL_REPO, name)
            n = fetch(url, os.path.join(model_dir, name))
            print('model %-26s %8d B' % (name, n))

    lon1, lat1, lon2, lat2 = [float(v) for v in args.bbox.split(',')]
    glon1, glat1 = wgs2gcj(lon1 - args.margin, lat1 - args.margin)
    glon2, glat2 = wgs2gcj(lon2 + args.margin, lat2 + args.margin)
    x1, x2 = lon2x(glon1, args.zoom), lon2x(glon2, args.zoom)
    y1, y2 = lat2y(glat2, args.zoom), lat2y(glat1, args.zoom)
    total = (x2 - x1 + 1) * (y2 - y1 + 1)
    print('tiles x=%d..%d y=%d..%d  count=%d  zoom=%d' % (x1, x2, y1, y2, total, args.zoom))
    if total > 1200:
        print('WARN 瓦片数偏多，考虑缩小范围或降一档 zoom', file=sys.stderr)

    ok = fail = 0
    for i, x in enumerate(range(x1, x2 + 1)):
        for y in range(y1, y2 + 1):
            name = '%d_%d_%d.jpg' % (args.zoom, x, y)
            path = os.path.join(tile_dir, name)
            if os.path.exists(path) and os.path.getsize(path) > 0:
                ok += 1
                continue
            srv = (i + y) % 4 + 1
            url = TILE_TEMPLATES[0].format(s=srv, x=x, y=y, z=args.zoom)
            try:
                fetch(url, path, retries=1)
                ok += 1
            except Exception:  # noqa: BLE001
                fail += 1
                if os.path.exists(path):
                    os.remove(path)
    print('tiles ok=%d fail=%d' % (ok, fail))

    zip_path = os.path.join(args.out, 'tiles.zip')
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_STORED) as zf:
        for name in sorted(os.listdir(tile_dir)):
            if name.endswith('.jpg'):
                zf.write(os.path.join(tile_dir, name), name)
    print('zip %s  %d B' % (zip_path, os.path.getsize(zip_path)))

    meta = {'bbox_wgs84': [lon1, lat1, lon2, lat2], 'zoom': args.zoom,
            'tiles': ok, 'failed': fail, 'bbox_gcj': [glon1, glat1, glon2, glat2]}
    with open(os.path.join(args.out, 'inputs.json'), 'w') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == '__main__':
    main()
