"""
FastAPI Webダッシュボード
リアルタイムエネルギー監視画面
"""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse

from src.dashboard.api import create_api_router

logger = logging.getLogger(__name__)

DASHBOARD_DIR = Path(__file__).parent


def create_app(energy_manager, storage, analyzer, scheduler, load_balancer, safety) -> FastAPI:
    """FastAPIアプリケーション生成"""

    app = FastAPI(
        title="Home Energy Self-Sufficiency System",
        description="自宅エネルギー自給システム ダッシュボード",
        version="1.0.0",
    )

    # 静的ファイル
    app.mount("/static", StaticFiles(directory=str(DASHBOARD_DIR / "static")), name="static")

    # テンプレート
    templates = Jinja2Templates(directory=str(DASHBOARD_DIR / "templates"))

    # APIルーター
    api_router = create_api_router(energy_manager, storage, analyzer, scheduler, load_balancer, safety)
    app.include_router(api_router, prefix="/api")

    @app.get("/", response_class=HTMLResponse)
    async def dashboard(request: Request):
        return templates.TemplateResponse("index.html", {"request": request})

    return app
