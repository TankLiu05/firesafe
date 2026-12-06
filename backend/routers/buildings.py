from fastapi import APIRouter


router = APIRouter(prefix="/buildings", tags=["建筑模型"])

# 建筑文件上传、模型更新和 CRUD 接口将在下一阶段基于此路由实现。
