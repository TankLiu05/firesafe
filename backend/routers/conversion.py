from fastapi import APIRouter, File, HTTPException, Query, UploadFile, status

from services.floorviz_converter import floorviz_converter


router = APIRouter(prefix="/conversion", tags=["三维模型转换"])
MAX_DXF_SIZE = 25 * 1024 * 1024


@router.post(
    "/dxf",
    summary="将 DXF 转换为语义化三维建筑数据",
    description=(
        "解析墙体、门窗与封闭房间，返回可供 Three.js 直接构建模型的 JSON 数据。"
        "可通过 scale 显式指定 1 绘图单位对应的米数；省略时优先读取 $INSUNITS，最后按图幅跨度推断。"
    ),
)
async def convert_dxf(
    file: UploadFile = File(..., description="AutoCAD DXF 图纸"),
    scale: float | None = Query(
        default=None,
        gt=0,
        le=1000,
        description="1 绘图单位 = X 米，留空则自动推断",
    ),
    auto_scale: bool = Query(default=True, description="是否允许按图幅跨度自动推断比例"),
    wall_height: float | None = Query(default=None, ge=2.0, le=8.0, description="覆盖墙高（米）；留空优先读取图纸墙高，缺省时为 3 米"),
    wall_thickness: float = Query(default=0.2, ge=0.05, le=0.8, description="单线墙默认厚度（米）"),
) -> dict:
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
        return floorviz_converter.convert(
            content,
            file_name,
            scale=scale,
            auto_scale=auto_scale,
            wall_height=wall_height,
            wall_thickness=wall_thickness,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"DXF 三维转换失败：{exc}") from exc
