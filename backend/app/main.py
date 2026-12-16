from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.storage import LocalMediaStorage
from app.db.sqlite import SQLiteProjectStore
from app.services.ingestion_worker import IngestionWorker
from app.services.project_events import ProjectEventBroker
from app.services.transcription_worker import TranscriptionWorker

logger = logging.getLogger(__name__)


class RootResponse(BaseModel):
    """Basic API metadata returned from the root endpoint."""

    name: str
    version: str
    environment: str
    status: str
    docs_url: str
    health_url: str


def register_exception_handlers(app: FastAPI) -> None:
    """Register consistent JSON error handlers for the application."""

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "Request validation failed.",
                    "details": jsonable_encoder(exc.errors()),
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": "http_error",
                    "message": str(exc.detail),
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "internal_server_error",
                    "message": "An unexpected internal server error occurred.",
                }
            },
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        storage = LocalMediaStorage(resolved_settings.resolved_storage_dir)
        storage.ensure_initialized()

        event_broker = ProjectEventBroker()
        store = SQLiteProjectStore(
            resolved_settings.resolved_database_path,
            api_v1_prefix=resolved_settings.api_v1_prefix,
            event_broker=event_broker,
        )
        store.init_schema()
        recovery = store.recover_interrupted_jobs(storage)
        transcript_recovery = store.recover_interrupted_transcripts(storage)
        logger.info(
            "SQLiteProjectStore ready (%s); recovery=%s; transcript_recovery=%s",
            resolved_settings.resolved_database_path,
            recovery,
            transcript_recovery,
        )

        app_instance.state.settings = resolved_settings
        app_instance.state.media_storage = storage
        app_instance.state.project_store = store
        app_instance.state.project_events = event_broker

        worker: IngestionWorker | None = None
        if resolved_settings.enable_ingestion_worker:
            worker = IngestionWorker(resolved_settings, storage, store)
            worker.start()
        app_instance.state.ingestion_worker = worker

        transcription_worker: TranscriptionWorker | None = None
        if resolved_settings.enable_transcription_worker:
            transcription_worker = TranscriptionWorker(resolved_settings, storage, store)
            transcription_worker.start()
        app_instance.state.transcription_worker = transcription_worker

        try:
            yield
        finally:
            if transcription_worker is not None:
                await transcription_worker.stop()
            if worker is not None:
                await worker.stop()

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)

    @app.get("/", response_model=RootResponse, tags=["Root"], summary="API info")
    def read_root() -> RootResponse:
        """Return basic Cliploom API information and useful URLs."""
        return RootResponse(
            name=resolved_settings.app_name,
            version=resolved_settings.app_version,
            environment=resolved_settings.environment,
            status="ok",
            docs_url="/docs",
            health_url=f"{resolved_settings.api_v1_prefix}/health",
        )

    app.include_router(api_router, prefix=resolved_settings.api_v1_prefix)
    return app


app = create_app()
