# FireSafe · AI 消防逃生智能推演系统

FireSafe 是用于教学演示的图纸建模与疏散推演系统。Vue 负责 CAD 预览、二维平面图与 Three.js 渲染。FastAPI 负责 DXF 结构识别与建筑资产管理，MySQL 记录建筑信息，MinIO 保存原始 DXF 和生成的模型 JS。

## 目录结构

```text
firesafe/
├── frontend/                 # Vue 3 + TypeScript + Vite
│   ├── src/
│   ├── public/
│   ├── generated/
│   └── package.json
├── backend/                  # FastAPI
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── models.py
│   ├── schemas.py
│   ├── routers/
│   ├── services/
│   ├── alembic/
│   └── requirements.txt
├── docker-compose.yml        # MySQL 与 MinIO
├── .env                      # 本机配置，不提交版本库
└── .env.example              # 配置模板
```

## 当前基础设施

- MySQL 8.4.13：`127.0.0.1:3306`
- MinIO API：`127.0.0.1:9000`
- MinIO 控制台：`127.0.0.1:9001`
- FastAPI：`127.0.0.1:8000`
- Vue：`127.0.0.1:5173`

MySQL 和 MinIO 镜像均锁定到已验证的多架构镜像摘要。Compose 只管理这两项基础服务，不包含前端或后端应用容器。

## 1. 启动基础服务

确认 Docker Desktop 已启动。首次配置时，在项目根目录用 `.env.example` 创建 `.env`，再填写本机 MySQL 和 MinIO 凭据。已有 `.env` 时直接沿用。

```bash
# 仅首次配置，并保留已有配置
test -f .env || cp .env.example .env

docker compose up -d
docker compose ps
```

首次启动会创建持久化 Volume。MinIO 的 `firesafe` 私有 Bucket 由 FastAPI 启动时检查并创建。

## 2. 数据库迁移

在项目根目录进入 `backend`。首次安装时创建 Python 3.12 环境并安装依赖，有现成的 `.venv` 可从迁移命令开始。等 MySQL 容器变为 healthy 后执行迁移。

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/alembic upgrade head
```

初始迁移仅创建 `building_models` 一张业务表。

## 3. 启动 FastAPI

```bash
cd backend
.venv/bin/python -m uvicorn main:app --reload --port 8000
```

- Swagger：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/api/health>
- DXF 三维转换：`POST /api/conversion/dxf`，支持查询参数 `scale`（1 绘图单位 = X 米，留空自动推断）、`auto_scale`、`wall_height`、`wall_thickness`
- 建筑资产：
  - `GET /api/buildings?skip=&limit=` 列表、`POST /api/buildings` 创建并上传 DXF（multipart：`name`、`description`、`dxf_file`）
  - `GET /api/buildings/{id}` 详情、`PUT /api/buildings/{id}` 更新、`DELETE /api/buildings/{id}` 删除（同时清理 MinIO 对象）
  - `POST /api/buildings/{id}/model` 上传生成的 JS 三维模型（multipart：`model_file`）
  - `GET /api/buildings/{id}/dxf`、`GET /api/buildings/{id}/model` 下载原始图纸与模型文件

当 MySQL 或 MinIO 未启动时，FastAPI 仍可启动，但健康检查会返回 `degraded` 并显示不可用组件。

## 4. 启动 Vue 前端

```bash
cd ~/Desktop/pythonproject/firesafe/frontend
npm ci
npm run dev
```

浏览器访问 <http://127.0.0.1:5173>。

## 从上传到展示

| 页面 | 数据来源和处理 |
| --- | --- |
| 图纸解析 `/blueprint` | DXF 先提交给 FastAPI。浏览器用 dxf-render 读取图纸，dxf-vuer 提供交互预览。天正兼容结果附带可读取的预览 DXF。转换失败时提示原因，并尝试本地矢量预览。矢量 PDF 使用 PDF.js，仅提取第一页。 |
| 二维平面图 `/plan` | 后端从墙体和门窗构建 `firesafe-plan@1`，包含墙体多边形、墙端点、边和开口。前端用 PlanCanvas 展示识别结果。 |
| 三维建筑 `/building` | Three.js 读取米制语义模型 `firesafe-semantic-model@2`，显示墙体、门窗、地面和简化家具。有语义数据时使用构件尺寸，无语义数据时使用浏览器矢量模型。 |
| 疏散推演 `/simulation` 和报告 `/report` | 当前页面仍使用内置演示场景和样例报告。导入图纸的墙体拓扑尚未接入导航计算，最终出口仍待人工标记功能。 |

识别参数的优先级依次为手动比例、DXF 的 `$INSUNITS`、按图幅推断。未启用自动推断且无图纸单位时使用 1:1。墙高用于生成模型，默认墙厚用于缺少可靠厚度的标准线墙。

## 模型如何保存

- 浏览器把当前模型保存在 IndexedDB。刷新后恢复已保存的模型和矢量预览。
- Vite 开发模式会同步生成 `frontend/generated/current-building-model.js`。解析页也可以下载模型 JS。
- DXF 上传后，前端先调用建筑创建接口保存原图，再上传生成的模型 JS。原文件和模型对应 MinIO 中的 `buildings/<prefix>/source.dxf` 和 `buildings/<prefix>/model.js`。数据库只用 `building_models` 一张业务表关联两项资产。兼容预览的 DXF 文本仅用于当次预览，保存的原图仍是上传文件。
- PDF 当前走本地模型保存。后端转换、浏览器保存、工程文件同步和云端上传各有独立状态。

## 天正图纸兼容范围

在 `120户型图(1).dxf` 中，模型空间包含 130 个标准 LINE 和 203 个天正自定义对象。天正对象的代理图形为空，普通 DXF 预览最初只能得到约 127 条归一化线段。

当前兼容层从天正的直墙、门窗记录和内嵌块引用中提取几何。如果部分原始墙体端点重合，转换器会核对 `DOTE` 图层的连续实线与可读的天正墙体，沿有几何依据且未被覆盖的区段补墙。补建墙段使用解析参数中的默认墙厚。

该样例得到 91 段墙体、21 扇门、14 扇窗和 76 个块引用。两扇推拉门的宿主墙由原墙端点、相连墙体及门洞尺寸恢复，补建范围截至门洞边缘。矩形楼梯尚未恢复。解析页会显示诊断信息。要保留更多构件，请在原绘图环境中另存一份转换为标准 CAD 实体的 DXF 后再上传。

默认优先读取天正墙体记录中的墙高，无有效值时使用 3 米。可在解析页关闭「优先使用图纸墙高」并指定覆盖值。普通 DXF 可识别墙体图层上的狭长矩形闭合多段线和单边界墙体填充。

## 验证命令

```bash
docker compose config --quiet

cd backend
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/alembic upgrade head --sql

cd ../frontend
npm run build
```
