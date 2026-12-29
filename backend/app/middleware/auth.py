from __future__ import annotations

import os
import uuid

from fastapi import Cookie, Depends, HTTPException
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import UserModel


async def get_user_from_token(token: str, db: AsyncSession) -> UserModel:
    if not token:
        raise HTTPException(status_code=401, detail="No token found")
    try:
        payload = jwt.decode(token, os.getenv("JWT_SECRET"), algorithms=["HS256"])
        user_id = uuid.UUID(str(payload["user_id"]))
        result = await db.execute(select(UserModel).where(UserModel.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return user
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise HTTPException(status_code=401, detail="Invalid authentication token")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Unauthorized: {str(e)}")


async def get_current_user(token: str = Cookie(default=None), db: AsyncSession = Depends(get_db)) -> UserModel:
    if db is None:
        raise HTTPException(status_code=500, detail="Database dependency not injected")
    if not token:
        raise HTTPException(status_code=401, detail="No authentication token provided")
    return await get_user_from_token(token, db)
