from fastapi import APIRouter

from backend.api.v1 import payments

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(payments.router)
