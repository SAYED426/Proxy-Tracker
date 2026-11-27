"""FastAPI application: JSON API + server-rendered dashboard."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import UTC
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .chains import CHAINS, resolve_chain
from .config import settings
from .service import (
    ProxyReport,
    add_to_watchlist,
    diff_versions,
    list_tracked_proxies,
    list_watchlist,
    pool,
    remove_from_watchlist,
    scan_proxy,
)
from .storage import close_db, init_db

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=str(BASE_DIR / "web" / "templates"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    try:
        yield
    finally:
        await pool.close()
        await close_db()


app = FastAPI(
    title="proxy-tracker",
    description="Track every historical implementation of an upgradeable proxy.",
    version="0.1.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "web" / "static")), name="static")


def _datetimeformat(value) -> str:
    """Render a unix timestamp as an ISO-ish UTC string."""
    if not value:
        return ""
    from datetime import datetime

    return datetime.fromtimestamp(int(value), tz=UTC).strftime("%Y-%m-%d %H:%M UTC")


templates.env.filters["datetimeformat"] = _datetimeformat


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _chain_or_404(value: str):
    try:
        return resolve_chain(value)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown chain: {value}") from None


def _normalise(address: str) -> str:
    address = address.strip().lower()
    if not address.startswith("0x") or len(address) != 42:
        raise HTTPException(status_code=400, detail="Address must be 0x-prefixed and 42 characters.")
    int(address, 16)  # raises ValueError -> 400 below
    return address


def _context(request: Request, **kwargs) -> dict:
    kwargs.setdefault("request", request)
    kwargs.setdefault("chains", sorted(CHAINS.values(), key=lambda c: c.name))
    kwargs.setdefault("settings", settings)
    return kwargs


def _render(request: Request, name: str, context: dict):
    """Render a template.

    Starlette >= 1.0 expects ``TemplateResponse(request, name, context)``; the
    legacy ``(name, context)`` form was removed. We use the modern one.
    """
    return templates.TemplateResponse(request, name, context)


async def _render_scan(chain_value: str, address: str) -> ProxyReport:
    chain = _chain_or_404(chain_value)
    address = _normalise(address)
    try:
        return await scan_proxy(chain, address)
    except Exception as exc:  # noqa: BLE001
        log.exception("scan failed")
        raise HTTPException(status_code=502, detail=f"Scan failed: {exc}") from exc


# --------------------------------------------------------------------------
# pages
# --------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    watchlist = await list_watchlist()
    tracked = await list_tracked_proxies()
    total_upgrades = sum(p["upgrade_count"] for p in tracked)
    return _render(
        request,
        "dashboard.html",
        _context(
            request,
            watchlist=watchlist,
            tracked=tracked,
            stats={
                "tracked": len(tracked),
                "watchlist": len(watchlist),
                "upgrades": total_upgrades,
                "chains": len(CHAINS),
            },
        ),
    )


@app.get("/proxy")
async def proxy_redirect(chain: str = Query(...), address: str = Query(...)):
    """No-JS fallback for the dashboard search form."""
    chain_obj = _chain_or_404(chain)
    address = _normalise(address)
    return RedirectResponse(url=f"/proxy/{chain_obj.id}/{address}")


@app.get("/proxy/{chain}/{address}", response_class=HTMLResponse)
async def proxy_page(request: Request, chain: str, address: str):
    report = await _render_scan(chain, address)
    chain_obj = _chain_or_404(chain)
    return _render(
        request,
        "proxy.html",
        _context(request, report=report, chain_obj=chain_obj, diff=None),
    )


@app.get("/diff/{chain}/{before}/{after}", response_class=HTMLResponse)
async def diff_page(request: Request, chain: str, before: str, after: str):
    chain_obj = _chain_or_404(chain)
    before = _normalise(before)
    after = _normalise(after)
    try:
        diff = await diff_versions(chain_obj.id, before, after)
    except Exception as exc:  # noqa: BLE001
        log.exception("diff failed")
        raise HTTPException(status_code=502, detail=f"Diff failed: {exc}") from exc
    return _render(
        request,
        "diff.html",
        _context(request, diff=diff, chain_obj=chain_obj, before=before, after=after),
    )


# --------------------------------------------------------------------------
# JSON API
# --------------------------------------------------------------------------

@app.get("/api/chains")
async def api_chains():
    return [
        {
            "id": c.id,
            "name": c.name,
            "slug": c.slug,
            "currency": c.currency,
            "explorer": c.explorer,
        }
        for c in sorted(CHAINS.values(), key=lambda c: c.name)
    ]


@app.get("/api/proxy/{chain}/{address}")
async def api_proxy(chain: str, address: str, refresh: bool = Query(False)):
    report = await _render_scan(chain, address)
    return report.to_dict()


@app.post("/api/proxy/{chain}/{address}/scan")
async def api_scan(chain: str, address: str):
    chain_obj = _chain_or_404(chain)
    address = _normalise(address)
    try:
        report = await scan_proxy(chain_obj, address, refresh=True)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Scan failed: {exc}") from exc
    return report.to_dict()


@app.get("/api/diff/{chain}/{before}/{after}")
async def api_diff(chain: str, before: str, after: str, fetch_abi: bool = Query(True)):
    chain_obj = _chain_or_404(chain)
    before = _normalise(before)
    after = _normalise(after)
    try:
        diff = await diff_versions(chain_obj.id, before, after, fetch_abi=fetch_abi)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Diff failed: {exc}") from exc
    return diff.to_dict()


@app.get("/api/watchlist")
async def api_watchlist():
    return await list_watchlist()


@app.post("/api/watchlist")
async def api_add_watchlist(chain: str = Query(...), address: str = Query(...), label: str = Query("")):
    chain_obj = _chain_or_404(chain)
    address = _normalise(address)
    created = await add_to_watchlist(chain_obj.id, address, label)
    return {"ok": True, "created": created, "chain_id": chain_obj.id, "address": address}


@app.delete("/api/watchlist/{chain}/{address}")
async def api_remove_watchlist(chain: str, address: str):
    chain_obj = _chain_or_404(chain)
    address = _normalise(address)
    removed = await remove_from_watchlist(chain_obj.id, address)
    return {"ok": True, "removed": removed}


@app.get("/api/tracked")
async def api_tracked():
    return await list_tracked_proxies()


@app.get("/health")
async def health():
    return {"status": "ok", "version": app.version}


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})
