---
name: building-footprint-seg
description: Extract vector building footprints from satellite imagery with SegFormer-b0 on SCNet CPU queues, then score them against known truth (从影像提取建筑矢量轮廓、自建 footprint、跑建筑分割、评估建筑精度). Use when the user needs building outlines that are more precise than OSM, when a venue needs building-level footprints, or when re-validating the segmentation pipeline's accuracy.
---

# 影像建筑轮廓提取

给一个场地 bbox，抓卫星瓦片，用 SegFormer-b0 建筑模型分割，矢量化成 WGS84 的 GeoJSON 多边形，再和真值算精度。脚本在本 skill 的 `scripts/`，路径相对本文件所在目录。

产出只会是**矢量面**，不出栅格交付物。

## 先检查

```bash
python scripts/fetch_inputs.py --help
```

需要本机 Python 3.8+（只用标准库，无第三方依赖）能访问 `huggingface.co` 与 `ditu.amap.com` 瓦片。集群侧只需要 SCNet 账号，不需要余额。

## 环境事实（2026-12 实测，别再重复探测）

| 事实 | 结论 |
|---|---|
| 作业队列 | `Agent1` / `kshctest` / `kshdtest01`，**纯 CPU** |
| GPU / DCU | 脚本作业提交带 accelerator 必失败：「没有同时满足存储要求和 N 张卡的可用队列」 |
| 余额 | 账户 balance=0 也能提交并跑完，作业通道不卡余额 |
| 卡在哪 | 真正的加速卡只能走控制台「人工智能 → 模型训练」，那里认通用余额，赠送的专项额度不抵扣 |
| 节点外网 | **没有**。`huggingface.co` / `pypi.org` 均 DNS 解析失败，权重和瓦片必须本地上传 |
| 深度学习环境 | `module load apps/PyTorch/1.10/dtk-22.04-py37` → Python 3.7.13 + torch 1.10(dtk) + transformers 4.19.4 + timm + opencv |
| safetensors | transformers 4.19 不认，必须用 `scripts/extract.py` 内置的极简解析器 |
| sbatch 限制 | 内存/核数比不得超过约 1900 MB/核，否则直接报错退出 |
| 上传 | `scnet_file_upload` 的 `destinationPath` **必须已存在**；`/public/share/lililin` 可写，新建子目录会失败 |

推荐提交参数：`nprocs=4`、`memoryMb=7600`、`wallTime=00:40:00`、队列 `Agent1`。

## 流程

### 1. 取权重和影像

```bash
python scripts/fetch_inputs.py --bbox 120.0830,30.3010,120.0940,30.3120 --zoom 18 --out ./work
```

产出 `work/model/`（config + preprocessor + model.safetensors，约 15MB）与 `work/tiles.zip`（`18_x_y.jpg`）。z=18 在长三角约 0.52 m/px；需要更细的边界再上 z=19，代价是瓦片数翻四倍。

### 2. 传到集群

先确认目标目录存在（`/public/share/<共享池>`），再上传：

```text
scnet_file_upload(clusterId, destinationPath="/public/share/lililin",
                  localPaths=[extract.py, config.json, preprocessor_config.json,
                              model.safetensors, tiles.zip])
```

上传回执 `status=completed` 且字节数对得上才算传上去；节点内网拿不到这些文件。

### 3. 提交作业

命令固定三步，缺一不可：

```bash
cd /public/share/lililin && module load apps/PyTorch/1.10/dtk-22.04-py37 && \
  export OMP_NUM_THREADS=4 && python3 extract.py --work /public/share/lililin --out out
```

`scnet_script_job_prepare` → `scnet_job_submit_prepare`。output 走 `SCNET_PHASE=script-run` 包裹，末尾出现 `SCNET_PHASE=completed` 才算跑完。

### 4. 取回结果

`out/` 下四件：`buildings.geojson`、`summary.json`、`mask.png`、`mask_preview.png`。用 `scnet_file_download` 取回，核对 `status=completed` 与字节数。

`mask_preview.png` 是原图叠红色掩膜，肉眼先看有没有整片漏检或把马路当房子。

### 5. 算精度

```bash
python scripts/evaluate.py --truth truth.geojson --pred work/out/buildings.geojson --iou 0.5
```

给三组数：召回（真值里有几个被匹配上）、几何贴合（匹配对的平均 IoU）、面积误差（预测/真值的比值分布）。IoU 用 0.25 m 网格栅格化近似，够用但不是解析解，报数时说清是栅格近似。

## 可视化页面

给用户看轮廓、逐块核对时：

```bash
node web/server.mjs      # http://127.0.0.1:4180
```

页面以地图为主：框选一块范围，立刻看这块的建筑。

1. 点「框选范围」，在地图上拖矩形；框可整体拖动、拖四角改大小，坐标同步到精确输入框。
2. 框内立即显示已有结果（`web/public/results/index.json` 索引的成果）里的建筑，按面积列出，点行可定位；框外压暗。
3. 框内无结果时直说没跑过，并给出该范围的两条命令（bbox 已填好、可复制）。
4. 拖入 `buildings.geojson` 可临时替换当前图层，不影响索引数据。

**坐标系**：geojson、索引 bbox、命令参数都是 WGS84；页面上画到高德瓦片前必须先 `wgs2gcj`，否则整体偏约 +460 m 东 / −250 m 南（杭州一带），看着就是「框对了但楼全错位」。页面里 `swapBox` / `unswapBox` 一对函数负责这件事：`st.sel` 始终存 WGS84，只在渲染和 fitBounds 时换 GCJ。

顶部仍有「一键复制 Skill」与「Star」。页面只读：不连集群、不提交作业、不写库。`web/config.json` 的 `githubRepo` 决定 Star 跳转地址，改仓库时一起改。新增一批成果时，把 geojson 放 `web/public/results/` 并在 `results/index.json` 里加一条（含 bbox、z、阈值、栋数、面积），页面会按框自动挑出来。部署见 `DEPLOY.txt`，形态与 `place-aoi-backfill` 相同（`render.yaml` + `node web/server.mjs`）。

## 精度口径

- **别用栋数当准确率。** 一个校区提取出 176 栋，不代表对了 176 栋；必须和真值匹配后再说召回。
- 首轮基线（2026-12-02，紫金港 z=18，阈值 0.5，最小面积 60 px）：176 个面、合计 346,906 m²、中位数 948 m²、最大 19,636 m²。**这组数还没和真值对齐过**，只作为回归起点，不要当作精度结论。
- 中位数接近 950 m²、最大值近 2 万 m² 是危险信号：多半是相邻楼体被连成一片。先降阈值前先查连通性，必要时加形态学开运算或按面积/长宽比拆分。
- 真值来源优先级：官方测绘 > 百度逐栋抓取（`preview/zijingang.json`，25 栋 / 579,764 m²）> OSM。OSM 在中国区等同开源集，不能当精度基准。**用百度数据当真值前先确认它的坐标系已转成 WGS84**：BD-09/GCJ-02 直接拿来比 WGS84 结果，会凭空多出几百米「误差」。

调参一次只动一处，方便归因：概率阈值（0.35/0.45/0.5/0.55）→ 翻转 TTA → 最小面积 → 形态学 → 多边形简化容差。

## 配准排查（轮廓「对不上」时按这个顺序）

先分清是**数据错位**还是**叠加错位**，别直接怀疑模型：

1. mask 连通块质心 → `px_to_lonlat` → 与 `buildings.geojson` 面质心比。中位数应在几米内；如果上千，问题在拼接顺序/瓦片原点/轮廓提取，不在坐标换算。
2. 把 `mask`（或 `mask_preview.png`）按**原生瓦片坐标**（`minx*256`、`miny*256`）贴成 imageOverlay，盖到在线高德瓦片上。压得住屋顶，说明数据与瓦片是同一帧；压不住或整体平移，就是坐标系没说清。
3. 只有在上面两步都过了，才去调阈值、最小面积、形态学。

2026-12-02 实测：第 1 步中位差 2.8 m（98% 在 20 m 内），第 2 步 mask 严丝合缝压在屋顶上；错位全部来自查看页把 WGS84 直接画到 GCJ 瓦片上。

## 失败处理

- `sbatch: too much memory relative to CPUs`：降 `memoryMb`，保持 ≤1900 MB/核。
- `no tiles`：瓦片没传上去或解压失败，先 `ls` 集群目录确认。
- `missing keys > 4`：safetensors 键名与 config 不匹配，多半是换了模型版本，别硬跑。
- 上传 `目录不存在`：先建目录或用已存在的共享池路径，不要重复重试同一目标。
- 作业 `statQ` 长时间不动：队列排队（`Agent1` 常态几十个在跑），不是失败，等。

## 不做的事

- 不用 OSM / 微软 GlobalMLBuildingFootprints 当中国区的精度基准或替代品。
- 不出栅格交付、不用中心点或矩形代替真实轮廓。
- 不修改仓库里的渲染与几何基线文件；这个 skill 只在 `.agents/skills/` 与本地工作目录里活动。
- 不把「跑出结果」说成「精度达标」，没跟真值对齐就不报准确率。
