"""
cheap-paper-banana  ·  FastAPI 主服务

路由：
  GET  /            → 首页 (index.html)
  POST /api/login   → 验证账号密码，颁发 JWT Cookie
  GET  /auth/check  → 供 Caddy forward_auth 调用 (200 / 401)
  GET  /app         → 鉴权后重定向到 Streamlit
  GET  /logout      → 清除 Cookie，返回首页

环境变量：
  PB_SECRET   JWT 签名密钥（生产环境必须设置）
  PB_USER     管理员账号（默认 admin）
  PB_PASS     管理员密码（默认 paperbanana）
"""

import os
import time
import asyncio
import secrets
import logging
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, Response, Form, Cookie, WebSocket
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from jose import jwt, JWTError
import httpx

# ── 配置 ───────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
RUNTIME_DIR = BASE_DIR / "runtime"
SECRET_FILE = RUNTIME_DIR / "pb_secret"


def _load_secret_key() -> str:
    secret = os.getenv("PB_SECRET")
    if secret:
        return secret

    RUNTIME_DIR.mkdir(exist_ok=True)

    if SECRET_FILE.exists():
        return SECRET_FILE.read_text(encoding="utf-8").strip()

    secret = secrets.token_hex(32)
    SECRET_FILE.write_text(secret, encoding="utf-8")
    return secret


SECRET_KEY          = _load_secret_key()
ALGORITHM           = "HS256"
TOKEN_EXP           = 60 * 60 * 24 * 7   # 7 天
STREAMLIT_PORT      = int(os.getenv("STREAMLIT_PORT", "8501"))
STREAMLIT_BASE      = f"http://127.0.0.1:{STREAMLIT_PORT}"
# 开发模式：认证后直接跳 Streamlit 原生地址，不走内置代理
# 生产模式（Caddy）：设置 PB_DEV=false，走 /stream/* 代理
DEV_MODE            = os.getenv("PB_DEV", "true").lower() == "true"

# 用户表 — 生产环境建议替换为数据库或外部配置文件
USERS: dict[str, str] = {
    os.getenv("PB_USER", "admin"): os.getenv("PB_PASS", "paperbanana"),
}
logger = logging.getLogger(__name__)

# ── 应用 ───────────────────────────────────────────────────────────────────────
app = FastAPI(title="cheap-paper-banana")

# 静态资源挂载
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.mount("/assets",  StaticFiles(directory=BASE_DIR / "assets"),  name="assets")


# ── 工具函数 ───────────────────────────────────────────────────────────────────
def _make_token(username: str) -> str:
    payload = {"sub": username, "exp": time.time() + TOKEN_EXP}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def _verify_token(token: str | None) -> str | None:
    if not token:
        return None
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return data.get("sub")
    except JWTError:
        return None


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False

    hostname = host.split(":", 1)[0].strip("[]").lower()
    return hostname in {"127.0.0.1", "localhost", "::1"}


# ── 路由 ───────────────────────────────────────────────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def homepage():
    """首页 — 品牌展示 + 登录入口。"""
    return (BASE_DIR / "index.html").read_text(encoding="utf-8")


@app.post("/api/login")
async def login(
    username: str = Form(...),
    password: str = Form(...),
):
    """
    验证账号密码，成功则在响应中写入 HttpOnly JWT Cookie，
    并返回 JSON {ok, user, redirect}。
    """
    if USERS.get(username) == password:
        token = _make_token(username)
        resp = JSONResponse({"ok": True, "user": username, "redirect": "/app"})
        resp.set_cookie(
            "pb_token",
            token,
            httponly=True,
            samesite="lax",
            max_age=TOKEN_EXP,
        )
        return resp
    return JSONResponse({"ok": False, "msg": "账号或密码错误"}, status_code=401)


@app.get("/auth/check")
async def auth_check(pb_token: str = Cookie(default=None)):
    """
    Caddy forward_auth 鉴权端点。
    - 200: 令牌有效，携带 X-Auth-User 响应头
    - 401: 令牌无效或缺失，Caddy 将触发 handle_errors 重定向
    """
    user = _verify_token(pb_token)
    if user:
        return Response(status_code=200, headers={"X-Auth-User": user})
    return Response(status_code=401)


@app.get("/app")
async def app_entry(request: Request, pb_token: str = Cookie(default=None)):
    """
    浏览器直接访问 /app 时的入口。
    鉴权通过 → 重定向到 Streamlit（携带用户名参数）。
    未登录   → 返回首页。

    DEV_MODE=true（默认）：直接跳到 Streamlit 原生地址，不走内置代理。
    DEV_MODE=false（生产）：走 /stream/* 路由，由 Caddy 反代。
    """
    user = _verify_token(pb_token)
    if user:
        encoded_user = quote(user, safe="")
        forwarded_host = request.headers.get("x-forwarded-host")
        host = forwarded_host or request.headers.get("host") or request.url.netloc

        # Only use Streamlit's native port for true local access. Remote users
        # must stay on FastAPI and go through the /stream proxy.
        if DEV_MODE and _is_loopback_host(host):
            return RedirectResponse(
                f"http://127.0.0.1:{STREAMLIT_PORT}/stream/?user={encoded_user}"
            )
        return RedirectResponse(f"/stream/?user={encoded_user}")
    return RedirectResponse("/")


@app.get("/logout")
async def logout():
    """清除 JWT Cookie，返回首页。"""
    resp = RedirectResponse("/")
    resp.delete_cookie("pb_token")
    return resp


# ── 内置 Streamlit 代理（开发用，生产环境由 Caddy 接管）─────────────────────────
# 开发时不需要安装 Caddy，FastAPI 直接把 /stream/* 代理到 Streamlit。

_HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
                "te", "trailers", "transfer-encoding", "upgrade", "host"}

# httpx 自动解压 gzip/br，所以必须同时过滤这两个响应头，否则浏览器二次解压报错
_STRIP_RESP = _HOP_BY_HOP | {"content-encoding", "content-length"}


@app.api_route(
    "/stream/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS", "PATCH"],
)
async def proxy_streamlit_http(
    request: Request,
    path: str,
    pb_token: str = Cookie(default=None),
):
    """HTTP 代理：转发到 Streamlit，鉴权失败则重定向首页。"""
    if not _verify_token(pb_token):
        return RedirectResponse("/")

    upstream_url = f"{STREAMLIT_BASE}/stream/{path}"
    if request.url.query:
        upstream_url += f"?{request.url.query}"

    # The upstream Streamlit server runs on 127.0.0.1 and applies origin checks
    # during interactive requests. Preserve client auth cookies, but don't
    # forward the browser's external Origin/Host to the internal service.
    req_headers = {
        k: v for k, v in request.headers.items()
        if k.lower() not in _HOP_BY_HOP | {"origin"}
    }

    async with httpx.AsyncClient(timeout=60) as client:
        upstream = await client.request(
            method=request.method,
            url=upstream_url,
            headers=req_headers,
            content=await request.body(),
            follow_redirects=True,
        )

    resp_headers = {k: v for k, v in upstream.headers.items()
                    if k.lower() not in _STRIP_RESP}
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=resp_headers,
    )


@app.websocket("/stream/{path:path}")
async def proxy_streamlit_ws(ws: WebSocket, path: str):
    """WebSocket 代理：双向转发，鉴权失败则关闭连接。"""
    import websockets as ws_lib

    token = ws.cookies.get("pb_token")
    if not _verify_token(token):
        await ws.close(code=1008)
        return

    query = ws.url.query
    upstream_url = f"ws://127.0.0.1:{STREAMLIT_PORT}/stream/{path}"
    if query:
        upstream_url += f"?{query}"

    subprotocols = [
        item.strip()
        for item in ws.headers.get("sec-websocket-protocol", "").split(",")
        if item.strip()
    ]

    try:
        async with ws_lib.connect(
            upstream_url,
            subprotocols=subprotocols or None,
            user_agent_header=ws.headers.get("user-agent"),
        ) as upstream:
            await ws.accept(subprotocol=upstream.subprotocol)

            async def client_to_upstream():
                try:
                    while True:
                        msg = await ws.receive()
                        if msg.get("bytes") is not None:
                            await upstream.send(msg["bytes"])
                        elif msg.get("text") is not None:
                            await upstream.send(msg["text"])
                        else:
                            break
                except Exception:
                    logger.exception("Streamlit WebSocket client->upstream proxy failed")

            async def upstream_to_client():
                try:
                    async for msg in upstream:
                        if isinstance(msg, bytes):
                            await ws.send_bytes(msg)
                        else:
                            await ws.send_text(msg)
                except Exception:
                    logger.exception("Streamlit WebSocket upstream->client proxy failed")

            await asyncio.gather(client_to_upstream(), upstream_to_client())
    except Exception:
        logger.exception("Streamlit WebSocket proxy setup failed")
    finally:
        try:
            await ws.close()
        except Exception:
            pass
