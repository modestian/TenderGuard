import os
import uvicorn

if __name__ == "__main__":
    reload_enabled = os.getenv("RELOAD", "0") == "1"
    workers = max(1, int(os.getenv("WEB_CONCURRENCY", "1") or "1"))
    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=reload_enabled,
        workers=1 if reload_enabled else workers,
        app_dir="backend",
    )
