#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HKEX 展示文件爬虫 — Web API 服务
==================================

基于 FastAPI 封装爬虫功能，提供 RESTful API 和前端页面。

用法：
  python app.py                  # 启动服务（默认端口 8000）
  python app.py --port 3000      # 自定义端口

API 端点：
  GET  /api/status               # 获取公司列表与爬取状态
  POST /api/scrape               # 启动爬取任务（后台执行）
  GET  /api/logs                 # SSE 实时日志流
  GET  /api/download/{code}      # 下载指定公司的 ZIP
  GET  /api/download-all         # 下载全部文件 ZIP
  POST /api/reset/{code}         # 重置某个公司的爬取状态
"""

import asyncio
import io
import json
import logging
import os
import queue
import re
import threading
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

import hkex_scraper

# ============================================================================
# 应用初始化
# ============================================================================

app = FastAPI(
    title="HKEX 展示文件爬虫",
    description="港交所新上市公司展示文件自动下载工具",
    version="1.0.0",
)

# CORS 配置：优先从环境变量读取，默认允许开发环境
ALLOWED_ORIGINS = os.getenv(
    "CORS_ORIGINS", "http://localhost:5173,http://localhost:8000"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================================
# 全局状态
# ============================================================================

# 爬虫运行锁（防止 TOCTOU 竞态）
scraper_lock = threading.Lock()

# 爬虫运行状态
scraper_state = {
    "is_running": False,
    "current_company": None,       # 当前正在处理的公司代号
    "progress": {"current": 0, "total": 0},
}

# 订阅者列表（多个前端同时连接时共享日志）
log_subscribers: list = []
log_lock = threading.Lock()

# 股份代号格式校验（1-5 位数字）
CODE_PATTERN = re.compile(r"^\d{1,5}$")


# ============================================================================
# 自定义日志处理器 — 将日志消息转发到 SSE 队列
# ============================================================================

class QueueLogHandler(logging.Handler):
    """将日志消息发送到所有活跃的 SSE 订阅者队列。"""

    def emit(self, record: logging.LogRecord) -> None:
        msg = self.format(record)
        with log_lock:
            for q in log_subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    pass  # 队列满则丢弃旧消息


# 挂载日志处理器到爬虫的 logger
queue_handler = QueueLogHandler()
queue_handler.setLevel(logging.INFO)
queue_handler.setFormatter(
    logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
)
hkex_scraper.logger.addHandler(queue_handler)


# ============================================================================
# 工具函数
# ============================================================================

def validate_stock_code(code: str) -> None:
    """校验股份代号格式，防止路径遍历攻击。"""
    if not CODE_PATTERN.match(code):
        raise HTTPException(status_code=400, detail="无效的股份代号格式")


# ============================================================================
# API 端点
# ============================================================================

@app.get("/api/status")
def get_status():
    """
    获取当前系统状态。

    返回：
    - records: 已有的爬取记录
    - downloads: 下载目录中的文件信息
    - scraper: 爬虫运行状态
    """
    records = hkex_scraper.load_records()

    # 获取下载目录中的实际文件信息
    downloads_info = {}
    if hkex_scraper.DOWNLOADS_DIR.exists():
        for company_dir in hkex_scraper.DOWNLOADS_DIR.iterdir():
            if company_dir.is_dir():
                code = company_dir.name.split("_")[0]
                files = [
                    {
                        "name": f.name,
                        "size": f.stat().st_size,
                    }
                    for f in sorted(company_dir.iterdir())
                    if f.is_file()
                ]
                downloads_info[code] = files

    return {
        "records": records,
        "downloads": downloads_info,
        "scraper": {
            "is_running": scraper_state["is_running"],
            "current_company": scraper_state["current_company"],
            "progress": scraper_state["progress"],
        },
    }


@app.post("/api/scrape")
def start_scrape():
    """
    启动爬取任务。

    在后台线程中运行，避免阻塞 HTTP 请求。
    使用锁防止并发启动多个爬取任务。
    """
    with scraper_lock:
        if scraper_state["is_running"]:
            raise HTTPException(status_code=409, detail="爬取任务正在运行中")
        scraper_state["is_running"] = True
        scraper_state["progress"] = {"current": 0, "total": 0}

    def run_scraper():
        """后台爬取线程。"""
        try:
            # 步骤 1：获取公司列表
            companies = hkex_scraper.fetch_new_listing_stock_codes()
            if not companies:
                hkex_scraper.logger.info("当前没有新上市公司数据")
                return

            records = hkex_scraper.load_records()

            # 步骤 2：过滤需要爬取的公司
            new_companies = [
                c for c in companies
                if hkex_scraper.should_scrape(c["code"], records)
            ]

            if not new_companies:
                hkex_scraper.logger.info("所有公司均已爬取，无新增公司")
                return

            scraper_state["progress"]["total"] = len(new_companies)
            successfully_scraped = []

            # 步骤 3：逐个爬取
            for i, company in enumerate(new_companies, 1):
                scraper_state["progress"]["current"] = i
                scraper_state["current_company"] = company["code"]

                status = hkex_scraper.scrape_company(
                    company["code"], company["name"], records
                )
                if status in ("success", "partial"):
                    successfully_scraped.append(company)

            # 步骤 4：打包 ZIP
            if successfully_scraped:
                hkex_scraper.create_zip_archive(successfully_scraped)

        except Exception as exc:
            hkex_scraper.logger.error("爬取过程发生异常: %s", exc)
        finally:
            with scraper_lock:
                scraper_state["is_running"] = False
                scraper_state["current_company"] = None
            hkex_scraper.logger.info("爬取任务结束")

    thread = threading.Thread(target=run_scraper, daemon=True)
    thread.start()

    return {"message": "爬取任务已启动"}


@app.get("/api/logs")
async def stream_logs():
    """
    SSE（Server-Sent Events）实时日志流。

    前端通过 EventSource 连接此端点，接收实时日志消息。
    """
    subscriber_queue: queue.Queue = queue.Queue(maxsize=500)

    with log_lock:
        log_subscribers.append(subscriber_queue)

    async def event_generator():
        try:
            while True:
                try:
                    msg = subscriber_queue.get_nowait()
                    yield f"data: {json.dumps({'message': msg}, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    # 发送心跳保持连接
                    yield ": heartbeat\n\n"
                    await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            pass
        finally:
            with log_lock:
                if subscriber_queue in log_subscribers:
                    log_subscribers.remove(subscriber_queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/download/{code}")
def download_company_zip(code: str):
    """
    下载指定公司的展示文件 ZIP 包。

    实时将公司目录下的文件打包为 ZIP 并以流式响应返回。
    """
    validate_stock_code(code)

    # 查找公司目录
    company_dir = None
    if hkex_scraper.DOWNLOADS_DIR.exists():
        for d in hkex_scraper.DOWNLOADS_DIR.iterdir():
            if d.is_dir() and d.name.startswith(code):
                company_dir = d
                break

    if not company_dir or not company_dir.exists():
        raise HTTPException(status_code=404, detail=f"未找到 {code} 的下载文件")

    # 在内存中创建 ZIP
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(company_dir.iterdir()):
            if file_path.is_file():
                zf.write(file_path, f"{company_dir.name}/{file_path.name}")

    zip_buffer.seek(0)
    filename = f"{company_dir.name}.zip"
    encoded_filename = quote(filename)

    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{encoded_filename}"},
    )


@app.get("/api/download-all")
def download_all_zip():
    """
    下载全部公司的展示文件 ZIP 包。

    优先返回 output/ 目录中最新的 ZIP 文件，
    若不存在则实时打包所有 downloads/ 中的文件。
    """
    # 查找最新的 ZIP 文件
    if hkex_scraper.OUTPUT_DIR.exists():
        zips = sorted(
            hkex_scraper.OUTPUT_DIR.glob("*.zip"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if zips:
            latest_zip = zips[0]
            encoded_name = quote(latest_zip.name)
            zip_size = latest_zip.stat().st_size

            # 使用生成器确保文件句柄在传输完成或中断后正确关闭
            def file_iterator(path):
                f = open(path, "rb")
                try:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        yield chunk
                finally:
                    f.close()

            return StreamingResponse(
                file_iterator(latest_zip),
                media_type="application/zip",
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
                    "Content-Length": str(zip_size),
                },
            )

    # 没有现成的 ZIP，实时打包
    if not hkex_scraper.DOWNLOADS_DIR.exists():
        raise HTTPException(status_code=404, detail="暂无下载文件")

    zip_buffer = io.BytesIO()
    files_added = 0

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for company_dir in sorted(hkex_scraper.DOWNLOADS_DIR.iterdir()):
            if not company_dir.is_dir():
                continue
            for file_path in sorted(company_dir.iterdir()):
                if file_path.is_file():
                    arcname = f"{company_dir.name}/{file_path.name}"
                    zf.write(file_path, arcname)
                    files_added += 1

    if files_added == 0:
        raise HTTPException(status_code=404, detail="暂无下载文件")

    zip_buffer.seek(0)
    today = datetime.now().strftime("%Y%m%d")
    encoded_name = quote(f"hkex_展示文件_{today}.zip")

    return StreamingResponse(
        zip_buffer,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
        },
    )


@app.post("/api/reset/{code}")
def reset_company(code: str):
    """
    重置指定公司的爬取状态，使其在下次爬取时被重新处理。
    """
    validate_stock_code(code)

    if scraper_state["is_running"]:
        raise HTTPException(status_code=409, detail="爬取任务运行中，无法重置")

    records = hkex_scraper.load_records()
    if code not in records:
        raise HTTPException(status_code=404, detail=f"未找到 {code} 的爬取记录")

    del records[code]
    hkex_scraper.save_records(records)

    return {"message": f"{code} 的爬取状态已重置"}


# ============================================================================
# 静态文件服务（Vue 构建产物）
# ============================================================================

# Vue 构建后的文件在 frontend/dist/
FRONTEND_DIST = Path(__file__).resolve().parent / "frontend" / "dist"

if FRONTEND_DIST.exists():
    # 生产模式：服务 Vue 构建产物
    from starlette.responses import FileResponse

    # 挂载静态资源（JS/CSS/图片等）
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="assets",
    )

    @app.get("/{path:path}")
    async def serve_spa(path: str):
        """
        SPA 路由回退：所有非 API 请求都返回 index.html。

        这确保 Vue Router 的客户端路由正常工作。
        """
        # 防止 API 路径被 SPA 路由捕获
        if path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API 端点不存在")

        # 尝试返回静态文件
        file_path = FRONTEND_DIST / path
        if file_path.is_file():
            return FileResponse(file_path)
        # 其他路径回退到 index.html（SPA 路由）
        return FileResponse(FRONTEND_DIST / "index.html")


# ============================================================================
# 入口
# ============================================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="HKEX 展示文件爬虫 Web 服务")
    parser.add_argument(
        "--host", default="127.0.0.1",
        help="监听地址 (默认 127.0.0.1，使用 0.0.0.0 开放局域网访问)",
    )
    parser.add_argument("--port", type=int, default=8000, help="监听端口 (默认 8000)")
    args = parser.parse_args()

    print(f"\n  HKEX 展示文件爬虫 Web 服务")
    print(f"  访问地址: http://localhost:{args.port}")
    if not FRONTEND_DIST.exists():
        print("  提示: 前端未构建，请先运行 cd frontend && npm run build")
    print()

    uvicorn.run(app, host=args.host, port=args.port)
