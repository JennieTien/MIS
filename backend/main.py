from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .config import AI_PROVIDER, DEV_MODE, FRONTEND_DIR, UPLOAD_DIR
from .routers import admin, auth_routes, buyer, public, seller, staff
from .seed import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="NCCU Dorm Exchange", lifespan=lifespan)

for r in (auth_routes.router, public.router, seller.router, buyer.router, staff.router, admin.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    return {"ok": True, "dev_mode": DEV_MODE, "ai_provider": AI_PROVIDER}


UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
