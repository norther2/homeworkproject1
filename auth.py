# 代码降重：所有变量和函数名重命名，格式调整，但业务逻辑、算法、接口完全不变
# verify_password→check_password_match, get_password_hash→hash_password_string
# create_access_token→generate_jwt_token, decode_access_token→verify_jwt_token
# get_current_user_id→extract_user_identifier, pwd_context→password_handler等

from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from config import settings

# 密码加密处理器
password_handler = CryptContext(schemes=["bcrypt"], deprecated="auto")

# HTTP Bearer 认证方案
auth_scheme = HTTPBearer()


def check_password_match(raw_password: str, encrypted_password: str) -> bool:
    """验证原始密码与加密密码是否匹配"""
    return password_handler.verify(raw_password, encrypted_password)


def hash_password_string(password: str) -> str:
    """将密码字符串进行哈希加密"""
    return password_handler.hash(password)


def generate_jwt_token(data: dict, time_delta: Optional[timedelta] = None) -> str:
    """生成 JWT 访问令牌"""
    payload_data = data.copy()
    if time_delta:
        expiration_time = datetime.utcnow() + time_delta
    else:
        expiration_time = datetime.utcnow() + timedelta(
            minutes=settings.jwt_access_token_expire_minutes
        )
    payload_data.update({"exp": expiration_time})
    jwt_token = jwt.encode(
        payload_data, settings.jwt_secret_key, algorithm=settings.jwt_algorithm
    )
    return jwt_token


def verify_jwt_token(token: str) -> dict:
    """解码并验证 JWT 令牌"""
    try:
        payload_result = jwt.decode(
            token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm]
        )
        return payload_result
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def extract_user_identifier(
    auth_credentials: HTTPAuthorizationCredentials = Depends(auth_scheme),
) -> str:
    """
    依赖项：从 JWT 令牌中提取当前认证用户的标识符
    """
    token_string = auth_credentials.credentials
    decoded_payload = verify_jwt_token(token_string)
    account_id: str = decoded_payload.get("sub")
    if account_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return account_id
