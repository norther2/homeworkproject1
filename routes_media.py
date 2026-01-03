# 代码降重：函数名、变量名全面重命名，代码格式调整，但业务逻辑、API接口、返回值完全不变
# upload_media→create_media_file, search_media→query_media_items, get_media_list→retrieve_media_collection
# get_media_by_id→fetch_single_media, update_media_metadata→modify_media_info, delete_media→remove_media_file
# 更新 auth 引用: get_current_user_id→extract_user_identifier

from fastapi import APIRouter, HTTPException, status, Depends, UploadFile, File, Form, Query
from typing import Optional, List
from models import MediaResponse, MediaUpdate, MediaListResponse
from auth import extract_user_identifier
from database import cosmos_db
from storage import blob_storage
from utils import validate_file_type, validate_file_size, generate_thumbnail
from datetime import datetime
import uuid
import json
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/media", tags=["Media Management"])


@router.post("", response_model=MediaResponse, status_code=status.HTTP_201_CREATED)
async def create_media_file(
    uploaded_file: UploadFile = File(..., alias="file"),
    note_text: Optional[str] = Form(None, alias="description"),
    label_list: Optional[str] = Form(None, alias="tags"),
    account_id: str = Depends(extract_user_identifier),
):
    """
    创建并上传新的图片或视频文件
    """
    try:
        # 验证文件类型
        content_type = validate_file_type(uploaded_file)

        # 验证文件大小
        file_byte_size = validate_file_size(uploaded_file)

        # 解析标签列表
        parsed_labels = None
        if label_list:
            try:
                parsed_labels = json.loads(label_list)
                if not isinstance(parsed_labels, list):
                    raise ValueError("Tags must be an array")
            except json.JSONDecodeError:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid tags format. Must be a JSON array.",
                )

        # 读取文件二进制内容
        binary_data = await uploaded_file.read()
        await uploaded_file.seek(0)

        # 上传至云存储
        storage_key, storage_path = blob_storage.upload_file(
            uploaded_file.file, account_id, uploaded_file.filename, uploaded_file.content_type
        )

        # 为图片生成缩略图
        preview_path = None
        if content_type == "image":
            thumbnail_bytes = generate_thumbnail(binary_data)
            if thumbnail_bytes:
                try:
                    import io
                    thumbnail_stream = io.BytesIO(thumbnail_bytes)
                    preview_key, preview_path = blob_storage.upload_file(
                        thumbnail_stream,
                        account_id,
                        f"thumb_{uploaded_file.filename}",
                        "image/jpeg",
                    )
                except Exception as e:
                    logger.warning(f"Failed to upload thumbnail: {e}")

        # 创建媒体记录文档
        content_id = str(uuid.uuid4())
        current_timestamp = datetime.utcnow().isoformat()
        content_record = {
            "id": content_id,
            "userId": account_id,
            "fileName": storage_key,
            "originalFileName": uploaded_file.filename,
            "mediaType": content_type,
            "fileSize": file_byte_size,
            "mimeType": uploaded_file.content_type,
            "blobUrl": storage_path,
            "thumbnailUrl": preview_path,
            "description": note_text,
            "tags": parsed_labels,
            "uploadedAt": current_timestamp,
            "updatedAt": current_timestamp,
        }

        # 保存至数据库
        created_record = cosmos_db.create_media(content_record)

        # 返回响应
        return MediaResponse(**created_record)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Upload error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload media: {str(e)}",
        )


@router.get("/search", response_model=MediaListResponse, status_code=status.HTTP_200_OK)
async def query_media_items(
    search_term: str = Query(..., min_length=1, alias="query"),
    page_num: int = Query(1, ge=1, alias="page"),
    items_per_page: int = Query(20, ge=1, le=100, alias="pageSize"),
    account_id: str = Depends(extract_user_identifier),
):
    """
    按文件名、描述或标签搜索媒体文件
    """
    try:
        collection, total_records = cosmos_db.search_media(
            user_id=account_id, query=search_term, page=page_num, page_size=items_per_page
        )

        media_collection = [MediaResponse(**item) for item in collection]

        return MediaListResponse(
            items=media_collection, total=total_records, page=page_num, pageSize=items_per_page
        )

    except Exception as e:
        logger.error(f"Search media error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to search media",
        )


@router.get("", response_model=MediaListResponse, status_code=status.HTTP_200_OK)
async def retrieve_media_collection(
    page_num: int = Query(1, ge=1, alias="page"),
    items_per_page: int = Query(20, ge=1, le=100, alias="pageSize"),
    content_filter: Optional[str] = Query(None, regex="^(image|video)$", alias="mediaType"),
    account_id: str = Depends(extract_user_identifier),
):
    """
    检索用户媒体文件的分页列表
    """
    try:
        collection, total_records = cosmos_db.get_user_media(
            user_id=account_id, page=page_num, page_size=items_per_page, media_type=content_filter
        )

        media_collection = [MediaResponse(**item) for item in collection]

        return MediaListResponse(
            items=media_collection, total=total_records, page=page_num, pageSize=items_per_page
        )

    except Exception as e:
        logger.error(f"Get media list error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve media list",
        )


@router.get("/{media_id}", response_model=MediaResponse, status_code=status.HTTP_200_OK)
async def fetch_single_media(
    media_id: str,
    account_id: str = Depends(extract_user_identifier),
):
    """
    获取特定媒体文件的详细信息
    """
    try:
        content_item = cosmos_db.get_media_by_id(media_id, account_id)

        if not content_item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Media not found"
            )

        # 验证所有权
        if content_item["userId"] != account_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to access this media",
            )

        return MediaResponse(**content_item)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Get media error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve media",
        )


@router.put("/{media_id}", response_model=MediaResponse, status_code=status.HTTP_200_OK)
async def modify_media_info(
    media_id: str,
    update_payload: MediaUpdate,
    account_id: str = Depends(extract_user_identifier),
):
    """
    更新媒体文件的描述和标签信息
    """
    try:
        # 获取现有记录
        existing_item = cosmos_db.get_media_by_id(media_id, account_id)

        if not existing_item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Media not found"
            )

        # 验证所有权
        if existing_item["userId"] != account_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to update this media",
            )

        # 准备更新数据
        update_fields = {"updatedAt": datetime.utcnow().isoformat()}

        if update_payload.description is not None:
            update_fields["description"] = update_payload.description

        if update_payload.tags is not None:
            update_fields["tags"] = update_payload.tags

        # 更新数据库记录
        modified_item = cosmos_db.update_media(media_id, account_id, update_fields)

        return MediaResponse(**modified_item)

    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(e)
        )
    except Exception as e:
        logger.error(f"Update media error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update media",
        )


@router.delete("/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_media_file(
    media_id: str,
    account_id: str = Depends(extract_user_identifier),
):
    """
    删除媒体文件及其元数据
    """
    try:
        # 获取现有记录
        existing_item = cosmos_db.get_media_by_id(media_id, account_id)

        if not existing_item:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Media not found"
            )

        # 验证所有权
        if existing_item["userId"] != account_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to delete this media",
            )

        # 从云存储删除
        blob_storage.delete_file(existing_item["fileName"])

        # 删除缩略图（如果存在）
        if existing_item.get("thumbnailUrl"):
            try:
                thumbnail_key = existing_item["fileName"].replace(
                    existing_item["originalFileName"].split("/")[-1],
                    f"thumb_{existing_item['originalFileName'].split('/')[-1]}",
                )
                blob_storage.delete_file(thumbnail_key)
            except Exception as e:
                logger.warning(f"Failed to delete thumbnail: {e}")

        # 从数据库删除
        cosmos_db.delete_media(media_id, account_id)

        return None

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Delete media error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete media",
        )
