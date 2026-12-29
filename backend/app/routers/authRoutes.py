from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
import jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.db_models import UserModel
from app.middleware.auth import get_current_user
from app.models import UpdateProfileRequest, UserLogin, UserRegister
from app.services.auth_service import hash_password, verify_password

logger = logging.getLogger(__name__)

auth_router = APIRouter(
    prefix="/api/auth",
    tags=["auth"],
)


def _issue_auth_cookie(response: JSONResponse, user_id: str, jwt_secret: str) -> JSONResponse:
    jwt_token = jwt.encode({"user_id": user_id}, jwt_secret, algorithm="HS256")
    secure_cookie = os.getenv("COOKIE_SECURE", "false").lower() == "true"
    response.set_cookie(
        key="token",
        value=jwt_token,
        httponly=True,
        secure=secure_cookie,
        max_age=86400,
        samesite="lax",
    )
    return response


@auth_router.post("/register")
async def register(user: UserRegister, db: AsyncSession = Depends(get_db)):
    try:
        jwt_secret = os.getenv("JWT_SECRET")
        if not jwt_secret:
            raise HTTPException(status_code=500, detail="JWT secret not found")

        result = await db.execute(
            select(UserModel).where((UserModel.email == user.email) | (UserModel.username == user.username))
        )
        if result.scalar_one_or_none():
            raise HTTPException(status_code=400, detail="User already exists")

        new_user = UserModel(
            email=user.email,
            username=user.username,
            password=hash_password(user.password),
        )
        db.add(new_user)
        await db.commit()
        await db.refresh(new_user)

        response = JSONResponse(content={"message": "Registration successful"})
        return _issue_auth_cookie(response, str(new_user.id), jwt_secret)
    except HTTPException:
        await db.rollback()
        raise
    except Exception as e:
        await db.rollback()
        logger.exception("Registration failed")
        raise HTTPException(status_code=500, detail=f"Registration Failed: {str(e)}")


@auth_router.post("/login")
async def login(user: UserLogin, db: AsyncSession = Depends(get_db)):
    try:
        jwt_secret = os.getenv("JWT_SECRET")
        if not jwt_secret:
            raise HTTPException(status_code=500, detail="JWT secret not found")

        result = await db.execute(
            select(UserModel).where((UserModel.email == user.identifier) | (UserModel.username == user.identifier))
        )
        existing_user = result.scalar_one_or_none()
        if not existing_user or not existing_user.password or not verify_password(user.password, existing_user.password):
            raise HTTPException(status_code=400, detail="Invalid credentials")

        response = JSONResponse(content={"message": "Login successful"})
        return _issue_auth_cookie(response, str(existing_user.id), jwt_secret)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Login Failed: {str(e)}")


@auth_router.get("/me")
async def get_current_user_info(user: UserModel = Depends(get_current_user)):
    return {
        "id": str(user.id),
        "email": user.email,
        "username": user.username,
        "profile_picture": user.profile_picture,
    }


@auth_router.post("/logout")
async def logout():
    try:
        response = JSONResponse(content={"message": "Logout successful"})
        response.delete_cookie(key="token", path="/")
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Logout Failed: {str(e)}")


@auth_router.post("/update-profile")
async def update_profile(
    updateRequest: UpdateProfileRequest,
    user: UserModel = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    try:
        if updateRequest.username and updateRequest.username != user.username:
            result = await db.execute(select(UserModel).where(UserModel.username == updateRequest.username))
            if result.scalar_one_or_none():
                raise HTTPException(status_code=400, detail="Username already taken")
            user.username = updateRequest.username

        if updateRequest.profile_picture is not None:
            user.profile_picture = updateRequest.profile_picture

        await db.commit()
        await db.refresh(user)

        return JSONResponse(
            {
                "message": "Profile updated successfully",
                "user": {
                    "id": str(user.id),
                    "email": user.email,
                    "username": user.username,
                    "profile_picture": user.profile_picture,
                },
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"Profile update failed: {str(e)}")
