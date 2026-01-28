"""FinOps Service - Main Application"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from shared.config import get_settings
from shared.models.database import init_db

from .api import router as finops_router

logger = logging.getLogger(__name__)
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler"""
    logger.info("Starting FinOps Service...")
    await init_db()
    logger.info("Database initialized")

    yield

    logger.info("Shutting down FinOps Service...")


app = FastAPI(
    title="VoiceAI FinOps Service",
    description="Cost management and optimization service for VoiceAI Platform",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include router
app.include_router(finops_router)


@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "service": "VoiceAI FinOps Service",
        "version": "1.0.0",
        "status": "operational",
    }


@app.get("/health")
async def health():
    """Health check endpoint"""
    return {"status": "healthy"}
