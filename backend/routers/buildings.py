from __future__ import annotations

import urllib.parse

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from minio.error import S3Error
from sqlalchemy import select
from sqlalchemy.orm import Session

from database import get_db
from models import BuildingModel
from schemas import BuildingRead, BuildingUpdate
from services.asset_keys import (
    MAX_DXF_BYTES,
    MAX_MODEL_BYTES,
    dxf_object_key,
    model_object_key,
    new_asset_prefix,
    sanitize_filename,
    suffix_of,
)
from services.storage import storage_service


router = APIRouter(prefix="/buildings", tags=["建筑模型"])

DXF_MEDIA_TYPE = "application/dxf"
MODEL_MEDIA_TYPE = "application/javascript; charset=utf-8"


def _get_building_or_404(db: Session, building_id: int) -> BuildingModel:
    building = db.get(BuildingModel, building_id)
    if building is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="建筑记录不存在")
    return building


def _download_response(data: bytes, filename: str, media_type: str) -> Response:
    quoted = urllib.parse.quote(filename)
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
    )


def _delete_objects_quietly(keys: list[str | None]) -> None:
    for key in keys:
        if not key:
            continue
        try:
            storage_service.delete_object(key)
        except Exception:
            continue


def _storage_unavailable(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=f"对象存储不可用：{exc}",
    )


def _read_missing_object(exc: S3Error, message: str) -> HTTPException:
    if exc.code in {"NoSuchKey", "NoSuchBucket"}:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=message)
    return _storage_unavailable(exc)


@router.get("", response_model=list[BuildingRead], summary="列出建筑模型")
def list_buildings(
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[BuildingModel]:
    statement = select(BuildingModel).order_by(BuildingModel.id.desc()).offset(skip).limit(limit)
    return list(db.scalars(statement))


@router.post(
    "",
    response_model=BuildingRead,
    status_code=status.HTTP_201_CREATED,
    summary="创建建筑并上传 DXF 图纸",
)
async def create_building(
    name: str = Form(..., description="建筑名称"),
    description: str | None = Form(default=None, description="备注"),
    dxf_file: UploadFile = File(..., description="AutoCAD DXF 图纸"),
    db: Session = Depends(get_db),
) -> BuildingModel:
    building_name = (name or "").strip()
    if not building_name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="建筑名称不能为空")
    if len(building_name) > 255:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="建筑名称不能超过 255 字")

    file_name = dxf_file.filename or "building.dxf"
    if suffix_of(file_name) != ".dxf":
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="仅支持 DXF 文件")
    content = await dxf_file.read(MAX_DXF_BYTES + 1)
    await dxf_file.close()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="DXF 文件为空")
    if len(content) > MAX_DXF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="DXF 文件不能超过 25 MB",
        )

    object_key = dxf_object_key(new_asset_prefix())
    try:
        storage_service.put_bytes(object_key, content, DXF_MEDIA_TYPE)
    except Exception as exc:
        raise _storage_unavailable(exc) from exc

    building = BuildingModel(
        name=building_name,
        description=(description or "").strip() or None,
        dxf_filename=sanitize_filename(file_name, "building.dxf"),
        dxf_object_key=object_key,
        js_filename=None,
        js_object_key=None,
    )
    try:
        db.add(building)
        db.commit()
        db.refresh(building)
    except Exception as exc:
        db.rollback()
        _delete_objects_quietly([object_key])
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"建筑信息保存失败：{exc}",
        ) from exc
    return building


@router.get("/{building_id}", response_model=BuildingRead, summary="获取建筑模型详情")
def get_building(building_id: int, db: Session = Depends(get_db)) -> BuildingModel:
    return _get_building_or_404(db, building_id)


@router.put("/{building_id}", response_model=BuildingRead, summary="更新建筑信息")
def update_building(
    building_id: int,
    payload: BuildingUpdate,
    db: Session = Depends(get_db),
) -> BuildingModel:
    building = _get_building_or_404(db, building_id)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="建筑名称不能为空")
    building.name = name
    building.description = (payload.description or "").strip() or None
    db.commit()
    db.refresh(building)
    return building


@router.post(
    "/{building_id}/model",
    response_model=BuildingRead,
    summary="上传生成的 JS 三维模型",
)
async def upload_building_model(
    building_id: int,
    model_file: UploadFile = File(..., description="前端生成的三维模型 JS 文件"),
    db: Session = Depends(get_db),
) -> BuildingModel:
    building = _get_building_or_404(db, building_id)
    file_name = model_file.filename or "model.js"
    if suffix_of(file_name) != ".js":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="仅支持生成的 .js 三维模型文件",
        )
    content = await model_file.read(MAX_MODEL_BYTES + 1)
    await model_file.close()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="模型文件为空")
    if len(content) > MAX_MODEL_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="模型文件不能超过 50 MB",
        )

    object_key = model_object_key(new_asset_prefix())
    try:
        storage_service.put_bytes(object_key, content, MODEL_MEDIA_TYPE)
    except Exception as exc:
        raise _storage_unavailable(exc) from exc

    previous_key = building.js_object_key
    building.js_filename = sanitize_filename(file_name, "model.js")
    building.js_object_key = object_key
    try:
        db.commit()
        db.refresh(building)
    except Exception as exc:
        db.rollback()
        _delete_objects_quietly([object_key])
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"模型信息保存失败：{exc}",
        ) from exc
    _delete_objects_quietly([previous_key])
    return building


@router.get("/{building_id}/dxf", summary="下载原始 DXF 图纸", response_class=Response)
def download_building_dxf(building_id: int, db: Session = Depends(get_db)) -> Response:
    building = _get_building_or_404(db, building_id)
    try:
        data = storage_service.get_bytes(building.dxf_object_key)
    except S3Error as exc:
        raise _read_missing_object(exc, "DXF 文件已丢失，请重新上传") from exc
    except Exception as exc:
        raise _storage_unavailable(exc) from exc
    return _download_response(data, building.dxf_filename, DXF_MEDIA_TYPE)


@router.get("/{building_id}/model", summary="下载生成的 JS 三维模型", response_class=Response)
def download_building_model(building_id: int, db: Session = Depends(get_db)) -> Response:
    building = _get_building_or_404(db, building_id)
    if not building.js_object_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该建筑还没有生成 JS 模型")
    try:
        data = storage_service.get_bytes(building.js_object_key)
    except S3Error as exc:
        raise _read_missing_object(exc, "JS 模型文件已丢失，请重新生成") from exc
    except Exception as exc:
        raise _storage_unavailable(exc) from exc
    return _download_response(data, building.js_filename or "model.js", MODEL_MEDIA_TYPE)


@router.delete("/{building_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除建筑及其文件")
def delete_building(building_id: int, db: Session = Depends(get_db)) -> Response:
    building = _get_building_or_404(db, building_id)
    object_keys = [building.dxf_object_key, building.js_object_key]
    db.delete(building)
    db.commit()
    _delete_objects_quietly(object_keys)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
