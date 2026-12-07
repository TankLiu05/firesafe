# FireSafe · AI 消防逃生智能推演系统

FireSafe 当前采用前后端分离结构。Vue 前端负责 DXF/PDF 二维解析、CAD 展示和 Three.js 渲染；FastAPI 负责 FloorViz 风格的 DXF 建筑结构识别，以及后续的建筑记录、MySQL 数据访问和 MinIO 文件存储。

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

确认 Docker Desktop 已启动，然后在项目根目录执行：

```bash
docker compose up -d
docker compose ps
```

首次启动会创建持久化 Volume。MinIO 的 `firesafe` 私有 Bucket 由 FastAPI 启动时检查并创建。

## 2. 数据库迁移

后端依赖已经安装在 `backend/.venv`。启动 MySQL 后执行：

```bash
cd backend
source .venv/bin/activate
alembic upgrade head
```

初始迁移仅创建 `building_models` 一张业务表。

## 3. 启动 FastAPI

```bash
cd backend
source .venv/bin/activate
uvicorn main:app --reload --port 8000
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
cd frontend
npm install
npm run dev
```

浏览器访问 <http://127.0.0.1:5173>。

## 数据边界

- 当前只定义 `building_models` 一张业务表，记录建筑名称、备注以及 DXF / JS 模型的 MinIO 对象键。
- DXF 与生成的 JS 模型统一保存到 MinIO 的 `firesafe` Bucket（`buildings/<prefix>/source.dxf`、`buildings/<prefix>/model.js`）；前端上传 DXF 成功后会自动创建建筑记录并同步两个文件，失败时仅保留浏览器本地数据。
- 前端继续执行二维 CAD 解析和 Three.js 渲染；三维模型按真实米制渲染，相机按建筑尺寸自适应，导入时可在图纸解析页校准比例、墙高与墙厚。
- FastAPI 使用 `ezdxf` 与 Shapely 将 DXF 识别为墙体、门窗、房间、地面与家具轮廓，输出 `firesafe-semantic-model@2` JSON；支持显式比例校准、墙交点切分、转角延伸与门弧识别（出口判定仍未实现）。
- 转换服务不执行用户上传的 JS，也不承担疏散算法。
- FastAPI 不可用时，前端自动退回原有的本地矢量拉伸预览。

## DXF 到三维模型流程

```text
DXF → dxf-vuer 二维预览
    → FastAPI /api/conversion/dxf
    → 墙体配对、门窗投影、封闭房间识别
    → firesafe-semantic-model@1 JSON
    → Vue + Three.js 三维渲染
```

当前只接入 FloorViz 所代表的 DXF 语义建模思路，没有引入其图片识别、PDF 转换、VR 漫游和独立前端。

## 验证命令

```bash
docker compose config --quiet

cd backend
.venv/bin/python -m compileall -q .
.venv/bin/alembic upgrade head --sql

cd ../frontend
npm run build
```
