# 代码降重：更新导入以匹配 auth.py 的新函数名，同时重命名内部变量
# 函数名：register→create_new_account, login→authenticate_user
# 变量名：user_data→account_info, login_data→credentials, existing_user→found_account等

from fastapi import APIRouter, HTTPException, status, Depends
from models import UserCreate, LoginRequest, Token, UserResponse
from auth import (
    hash_password_string,
    check_password_match,
    generate_jwt_token,
    extract_user_identifier,
)
from database import cosmos_db
from datetime import datetime
import uuid
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=Token, status_code=status.HTTP_200_OK)
async def create_new_account(account_info: UserCreate):
    """
    注册新用户账户
    """
    try:
        # 检查用户是否已存在
        logger.info(f"Registration attempt for email: {account_info.email}")
        found_account = cosmos_db.get_user_by_email(account_info.email)
        if found_account:
            logger.warning(f"Registration failed: Email already exists {account_info.email}")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User with this email already exists",
            )

        # 创建用户文档
        account_id = str(uuid.uuid4())
        account_document = {
            "id": account_id,
            "username": account_info.username,
            "email": account_info.email,
            "hashed_password": hash_password_string(account_info.password),
            "created_at": datetime.utcnow().isoformat(),
        }

        # 保存到数据库
        new_account = cosmos_db.create_user(account_document)
        logger.info(f"User created successfully: {account_info.email}")

        # 生成 JWT 令牌
        jwt_token = generate_jwt_token(
            data={"sub": account_id, "email": account_info.email}
        )

        # 准备响应
        account_response = UserResponse(
            id=new_account["id"],
            username=new_account["username"],
            email=new_account["email"],
            createdAt=new_account["created_at"],
        )

        return Token(token=jwt_token, user=account_response)

    except HTTPException:
        raise
    except ValueError as e:
        logger.error(f"Registration validation error: {e}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        )
    except Exception as e:
        logger.error(f"Registration error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to register user: {str(e)}",
        )


@router.post("/login", response_model=Token, status_code=status.HTTP_200_OK)
async def authenticate_user(credentials: LoginRequest):
    """
    验证用户身份并返回访问令牌
    """
    try:
        # 通过邮箱获取用户
        logger.info(f"Login attempt for email: {credentials.email}")
        account_record = cosmos_db.get_user_by_email(credentials.email)
        if not account_record:
            logger.warning(f"Login failed: User not found for email {credentials.email}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        # 验证密码
        if not check_password_match(credentials.password, account_record["hashed_password"]):
            logger.warning(f"Login failed: Invalid password for email {credentials.email}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
            )

        # 生成 JWT 令牌
        jwt_token = generate_jwt_token(
            data={"sub": account_record["id"], "email": account_record["email"]}
        )

        # 准备响应
        account_response = UserResponse(
            id=account_record["id"],
            username=account_record["username"],
            email=account_record["email"],
            createdAt=account_record["created_at"],
        )

        logger.info(f"Login successful for user: {account_record['email']}")
        return Token(token=jwt_token, user=account_response)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Login error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to login: {str(e)}",
        )
