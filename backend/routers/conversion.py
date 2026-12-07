from fastapi import APIRouter, File, HTTPException, UploadFile, status

from services.floorviz_converter import floorviz_converter


router = APIRouter(prefix="/conversion", tags=["三维模型转换"])
MAX_DXF_SIZE = 25 * 1024 * 1024


@router.post(
    "/dxf",
    summary="将 DXF 转换为语义化三维建筑数据",
    description="解析墙体、门窗与封闭房间，返回可供 Three.js 直接构建模型的 JSON 数据。",
)
async def convert_dxf(file: UploadFile = File(..., description="AutoCAD DXF 图纸")) -> dict:
    file_name = file.filename or "building.dxf"
    if not file_name.lower().endswith(".dxf"):
        raise HTTPException(status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail="仅支持 DXF 文件")

    content = await file.read(MAX_DXF_SIZE + 1)
    await file.close()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="DXF 文件为空")
    if len(content) > MAX_DXF_SIZE:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="DXF 文件不能超过 25 MB")

    try:
        return floorviz_converter.convert(content, file_name)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"DXF 三维转换失败：{exc}") from exc
