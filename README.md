# building-footprint-seg

从卫星影像提取**矢量建筑轮廓**：高德瓦片 → SegFormer-b0 分割 → GeoJSON 多边形（WGS84），并在 SCNet CPU 队列上跑。附带一个本地查看页，拖入结果即可在地图上核对。

用于比 OSM 更准的中国区建筑轮廓，也用于验证分割链路本身的精度。

## 为什么不是现成数据集

- 微软 GlobalMLBuildingFootprints：中国区覆盖基本为空，且不可商用。
- GBA 中国区 `ODbLPolygon`：逐条都是 `source: osm`，等于换皮 OSM。
- 所以自建：影像分割出轮廓，百度逐栋抓取的结果当真值做校准。

## 需要什么

- 本机：Python 3.8+（只用标准库），能访问 `huggingface.co` 与高德瓦片。
- 集群：SCNet 账号。**不需要余额**——CPU 作业通道不卡余额，卡只在 GPU/DCU 通道上，那里认通用余额。

## 快速开始

```bash
# 1. 取权重（约 15MB）和瓦片
python scripts/fetch_inputs.py --bbox 120.0830,30.3010,120.0940,30.3120 --zoom 18 --out ./work

# 2. 传到集群共享池（目录必须先存在）
#    scnet_file_upload(destinationPath="/public/share/<池>", localPaths=[extract.py, model/*, tiles.zip])

# 3. 集群上跑
#    module load apps/PyTorch/1.10/dtk-22.04-py37
#    python3 extract.py --work . --out out --threshold 0.5

# 4. 算精度
python scripts/evaluate.py --truth truth.geojson --pred out/buildings.geojson --iou 0.5
```

## 查看页

本地：

```bash
node web/server.mjs      # http://127.0.0.1:4180
```

改 bbox 生成命令、拖入 `buildings.geojson` 叠加等高线一样看轮廓、看栋数与面积分布。页面只读，不连集群、不写库，不需要任何密钥。

页面按「先框范围，再看建筑」组织：

1. 点「框选范围」，在地图上拖出一个矩形；框可以整体拖动、拖四角改大小，标准差范围内的坐标会同步到精确输入框。
2. 框内立刻显示已有结果里的建筑，并按面积列出来，点某一行定位到那一栋；框外区域压暗。
3. 框内没有跑过结果时，页面直说没有，并给出这块范围对应的两条集群命令（bbox 已填好，可一键复制）。

线上（已部署，打开即用）：

- https://building-footprint-seg.onrender.com — Render Blueprint 部署，`render.yaml` 即部署契约，同域还提供 `/healthz`、`/SKILL.md`、`/config.json`。
- https://lililin0324.github.io/building-footprint-seg/ — GitHub Pages 静态版，不吃冷启动，适合贴给别人看。

重新部署的步骤见 `DEPLOY.txt`，形态与 `place-aoi-backfill` 一致。

### Render 免费实例的冷启动

闲置约 15 分钟后实例休眠。休眠后第一次访问要先等 30–60 秒（页面一直转圈、`/healthz` 也不回），这一次握手完成后就恢复正常，刷新即可。这是免费档的既定行为，不是部署坏了；要长期不睡就只能升级付费实例，或者直接用上面的 Pages 静态版。

## 精度口径

栋数不是准确率。必须和真值匹配后报：召回、几何 IoU、面积比。

首轮基线（紫金港，z=18，阈值 0.5）：176 个面、346,906 m²、中位数 948 m²、最大 19,636 m²。中位数接近 950 m² 说明相邻楼体被连片，这不是"提取成功"，是待修的过分割/欠分割问题。

## 已知约束

- 集群节点**无外网**，权重与瓦片必须本地上传。
- transformers 4.19 不认 safetensors，脚本自带极简解析器。
- sbatch 内存/核数比 ≤ 约 1900 MB/核。
- 瓦片是 GCJ-02 网格，脚本内部转 WGS-84 输出，别在外部再转一次；但**画到高德瓦片上要先转回 GCJ**，查看页已内置这一步。
- Render 免费实例会休眠，首次访问有 30–60 秒冷启动；要稳定对外就换 Pages 静态版或付费实例。

## 不做的事

- 不出栅格交付物，不用中心点或矩形代替轮廓。
- 不用 OSM 当中国区精度基准。
- 没跟真值对齐前不报准确率。
