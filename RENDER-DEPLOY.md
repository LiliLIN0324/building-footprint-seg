# building-footprint-seg 公网部署说明（Render）

> 这份文档可以直接全选复制给另一个 AI。目标是把本仓库的查看页部署到 Render，并完成可验证的验收；不是改业务代码，也不涉及任何密钥。

## 0. 先确认

- 仓库：`https://github.com/LiliLIN0324/building-footprint-seg`
- 分支：`main`
- 服务名：`building-footprint-seg`
- 页面标题：`影像建筑轮廓提取`
- 页面性质：**只读**。不连集群、不提交作业、不连数据库、不写任何数据。
- 部署凭据：**没有**。Render 账号与 GitHub App 授权只能由用户本人在 Render 侧完成，AI 无法代建。

如果 Render 上已有该服务且状态为 `Live`，不要重复新建，直接从第 5 节「验收」开始。

## 1. 硬约束

1. 这是 **Node 服务**，不是纯静态站。`/SKILL.md` 与 `/config.json` 由 `web/server.mjs` 运行时读取仓库根目录并返回，静态托管（GitHub Pages / 纯静态 Netlify / Vercel / 对象存储）拿不到这两个路由，页面上的「复制 Skill」和「Star」会失效。
2. **本服务不需要任何密钥。** 没有 Supabase、没有 service_role key、没有访问口令。任何要求你提供密钥的步骤都是错的，停下来核对。
3. `HOST` 必须是 `0.0.0.0`，否则 Render 健康检查打不进来。
4. **不要写死 `PORT`**，Render 会注入；`web/server.mjs` 读 `process.env.PORT`，默认 4180。
5. 页面依赖浏览器访问外网（Leaflet CDN + 高德卫星瓦片）。服务端自身不出网。
6. 服务器只是静态托管 + 两个只读路由，不要在上面加写操作、文件上传或命令执行。

## 2. 部署架构

```text
浏览器
  └─ https://<service>.onrender.com
       ├─ /              静态页面（web/public/index.html）
       ├─ /SKILL.md      运行态读取仓库根 SKILL.md
       ├─ /config.json   web/config.json（Star 跳转地址）
       └─ /healthz       健康检查，返回 {"ok":true,...}
```

- 拖进来的 `buildings.geojson` **只在浏览器内存里解析**，不上传服务器，也不落盘。
- Render 免费实例空闲后会休眠，首次访问可能需要 30–60 秒唤醒。

## 3. 前置条件

- GitHub 仓库已有 `render.yaml`，且在 `main` 分支。
- Render 账号已安装 GitHub App 并授权该仓库（`LiliLIN0324/place-aoi-backfill` 能部署过，说明多半已连）。
- 本机 Node ≥ 20（仅自检用）。

## 4. 部署路径

### 4.1 AI 先做的自检

```bash
node --version
node --check web/server.mjs
node web/server.mjs &
sleep 2
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:4180/
curl -sS http://127.0.0.1:4180/healthz
```

通过标准：

- `node --check` 无输出（语法 OK）；
- `/` 返回 `200`；
- `/healthz` 返回 `{"ok":true,"service":"building-footprint-seg","readonly":true}`。

确认 `render.yaml` 至少包含：

```yaml
services:
  - type: web
    name: building-footprint-seg
    runtime: node
    plan: free
    buildCommand: "npm install"
    startCommand: "node web/server.mjs"
    healthCheckPath: /healthz
    autoDeploy: true
    envVars:
      - key: HOST
        value: 0.0.0.0
```

### 4.2 用户最短路径：Blueprint 一键

把下面这段发给用户，然后停下等回复：

```text
打开这个链接，点 Deploy，等状态变成 Live：
https://render.com/deploy?repo=https://github.com/LiliLIN0324/building-footprint-seg

不需要填任何密钥。部署完成后，把 Render 服务页顶部的 URL 发我，我继续验收。
```

### 4.3 手动路径（没有 Blueprint 时）

Render Dashboard → **New** → **Web Service** → 连接仓库 `LiliLIN0324/building-footprint-seg`：

| 字段 | 值 |
|---|---|
| Runtime | Node |
| Branch | `main` |
| Build Command | `npm install` |
| Start Command | `node web/server.mjs` |
| Health Check Path | `/healthz` |
| Instance Type | Free |

Environment 只加一项：

```ini
HOST=0.0.0.0
```

不要设置 `PORT`；由 Render 注入。

### 4.4 拿 URL

- 以 Render 服务页顶部显示的地址为准，通常是 `https://building-footprint-seg.onrender.com`。
- 名字被占用时 Render 会加后缀，**不要自己猜 URL**，从 Dashboard 复制。

## 5. 验收（必须全过）

### 5.1 Bash

```bash
BASE='https://building-footprint-seg.onrender.com'

# 首页：200 + text/html
curl -sS -o /dev/null -w '%{http_code} %{content_type}\n' "$BASE/"

# 健康检查：200 + ok:true
curl -sS "$BASE/healthz"

# Skill 文本可复制：200 + text/markdown
curl -sS -o /dev/null -w '%{http_code} %{content_type}\n' "$BASE/SKILL.md"

# Star 配置：200 + application/json
curl -sS "$BASE/config.json"

# 不存在的路径：404
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/nope"
```

### 5.2 Windows PowerShell

```powershell
$base = 'https://building-footprint-seg.onrender.com'

(Invoke-WebRequest "$base/" -UseBasicParsing).StatusCode
Invoke-RestMethod "$base/healthz" | ConvertTo-Json
(Invoke-WebRequest "$base/SKILL.md" -UseBasicParsing).Headers['Content-Type']
Invoke-RestMethod "$base/config.json" | ConvertTo-Json
```

### 5.3 通过标准

| 检查 | 通过条件 |
|---|---|
| `GET /` | 200，`text/html`，正文含「影像建筑轮廓提取」 |
| `GET /healthz` | 200，JSON 且 `ok:true`、`readonly:true` |
| `GET /SKILL.md` | 200，`text/markdown`，内容非空 |
| `GET /config.json` | 200，含 `githubRepo` |
| 未知路径 | 404 |
| 页面交互 | 改 bbox 后左侧命令文本随之变化；拖入 `buildings.geojson` 后地图出现红色轮廓与栋数/面积统计 |
| 冷启动 | 休眠后首次访问 30–60 秒内恢复 200 |

页面交互这两条需要人工点一次；curl 验不到。

## 6. 常见故障

| 现象 | 判断 | 处理 |
|---|---|---|
| `404`，响应头 `x-render-routing: no-server` | 服务没创建或 URL 不对 | 回 Dashboard 看 Blueprint 是否部署；不要重复 curl |
| `502` / `503`，刚部署完 | 构建或启动未完成 | 看 Logs，等 1–2 分钟再试 |
| 健康检查一直不通过 | `HOST` 不是 `0.0.0.0`，或端口被写死 | 删掉固定 `PORT`，确认 `HOST=0.0.0.0` |
| 页面能开但「复制 Skill」报错 | 走成了纯静态托管，`/SKILL.md` 取不到 | 改回 Node 服务 |
| 地图空白但页面正常 | 浏览器拿不到 Leaflet CDN 或高德瓦片 | 换网络再试；服务端无关 |
| 首次访问很慢 | Render Free 休眠冷启动 | 先请求 `/healthz` 唤醒 |
| `EADDRINUSE` | 端口被写死或本地进程占用 | 删除固定 `PORT` |
| Blueprint 按钮灰 | 仓库没连或 `render.yaml` 解析失败 | 检查 GitHub App 授权与 yaml 缩进 |
| 推 GitHub 没部署 | `autoDeploy` 关闭或分支不对 | 确认 `main`；服务页点 **Manual Deploy** |

## 7. 更新、回滚

- 更新：推到 `main`，`autoDeploy: true` 自动部署；也可服务页 **Manual Deploy**。
- 回滚：服务页 → **Deploys** → 选上一个成功版本 → **Rollback**。
- 本服务无状态、无数据库，回滚不需要考虑数据兼容。

## 8. 最终汇报模板

```text
部署完成：https://<service>.onrender.com
状态：Render Web Service，Live
验收：
- GET /            200 text/html
- GET /healthz     200 ok=true readonly=true
- GET /SKILL.md    200 text/markdown
- GET /config.json 200 含 githubRepo
- 未知路径         404
- 页面交互         未点（需人工拖一次 geojson 确认）
凭据：本服务不需要任何密钥
未做：未连接集群、未提交作业、未写任何数据
```

## 9. 不要做

- 不要把它当纯静态站部署（`/SKILL.md`、`/config.json` 会 404）。
- 不要把 `HOST` 改成 `127.0.0.1`，Render 健康检查会失败。
- 不要把 `PORT` 写死。
- 不要为此服务添加任何密钥、登录、上传或写操作——它设计上就是只读的。
- 不要在没有用户确认的情况下重建已 Live 的服务。
