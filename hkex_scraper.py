#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HKEX 新上市公司展示文件爬虫
============================

功能：
  1. 从港交所（HKEXnews）新上市信息页面获取所有新上市公司的股份代号
  2. 通过搜索 API 查找每家公司的"展示文件"（Documents on Display）
  3. 下载所有 PDF 文档，按公司分文件夹存放
  4. 将本次新下载的文件打包为 ZIP

特性：
  - 增量爬取：自动跳过已成功爬取的公司，仅处理新增公司
  - 断点续传：逐公司写入记录，中断后重新运行自动继续
  - 失败重试：网络请求自动重试，失败的公司下次运行时重新处理

用法：
  python hkex_scraper.py

依赖：
  pip install requests beautifulsoup4 lxml
"""

import json
import logging
import os
import re
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

# 全局 HTTP 会话（复用 TCP 连接，提高性能）
_session = requests.Session()

# ============================================================================
# 全局配置
# ============================================================================

# 目录配置（相对于脚本所在目录）
BASE_DIR = Path(__file__).resolve().parent
DOWNLOADS_DIR = BASE_DIR / "downloads"
OUTPUT_DIR = BASE_DIR / "output"
DATA_DIR = Path(os.environ.get("DATA_DIR", str(BASE_DIR)))
RECORDS_FILE = DATA_DIR / "scraped_records.json"

# API 端点
URL_NEW_LISTINGS = (
    "https://www2.hkexnews.hk/New-Listings/"
    "New-Listing-Information/Main-Board?sc_lang=zh-HK"
)
URL_STOCK_LOOKUP = "https://www1.hkexnews.hk/search/prefix.do"
URL_TITLE_SEARCH = "https://www1.hkexnews.hk/search/titleSearchServlet.do"
URL_BASE = "https://www1.hkexnews.hk"

# 展示文件的标题分类代码（Tier-1 code）
T1_CODE_DISPLAY_DOCUMENTS = "56000"

# 网络请求配置
REQUEST_TIMEOUT = 30          # 单次请求超时（秒）
MAX_RETRIES = 3               # 最大重试次数
RETRY_BACKOFF_BASE = 2        # 重试退避基数（秒）
REQUEST_DELAY = 1.5           # 请求间隔（秒），避免触发限流
DOWNLOAD_DELAY = 0.5          # 文件下载间隔（秒）

# HTTP 请求头
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-HK,zh;q=0.9,en;q=0.8",
}

# ============================================================================
# 日志配置
# ============================================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(BASE_DIR / "scraper.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)


# ============================================================================
# 工具函数
# ============================================================================

def sanitize_filename(name: str) -> str:
    """
    将字符串转为安全的文件/目录名。

    移除或替换文件系统不允许的字符（/ \\ : * ? " < > |），
    并将连续空白压缩为单个下划线。防止路径遍历攻击。
    """
    # 替换不安全字符
    name = re.sub(r'[\\/:*?"<>|]', "_", name)
    # 防止路径遍历：移除 .. 序列
    name = name.replace("..", "")
    # 压缩连续空白和下划线
    name = re.sub(r"[\s_]+", "_", name)
    # 去除首尾的点和空白（Windows 限制）
    name = name.strip(". ")
    return name or "unnamed"


def http_get(url: str, params: dict = None, stream: bool = False) -> requests.Response:
    """
    发送 GET 请求，带超时和自动重试。

    采用指数退避策略：第 1 次重试等 2 秒，第 2 次等 4 秒，第 3 次等 8 秒。
    仅对网络错误和 5xx 状态码重试，4xx 错误直接抛出。

    Args:
        url: 请求地址
        params: URL 查询参数
        stream: 是否启用流式下载（用于大文件）

    Returns:
        requests.Response 对象

    Raises:
        requests.RequestException: 重试耗尽后仍然失败
    """
    last_exception = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = _session.get(
                url,
                params=params,
                headers=HEADERS,
                timeout=REQUEST_TIMEOUT,
                stream=stream,
            )
            # 4xx 直接失败，不重试
            if 400 <= resp.status_code < 500:
                resp.raise_for_status()
            # 5xx 需要重试
            if resp.status_code >= 500:
                logger.warning(
                    "服务器错误 %d，第 %d/%d 次尝试: %s",
                    resp.status_code, attempt, MAX_RETRIES, url,
                )
                last_exception = requests.HTTPError(response=resp)
                if attempt < MAX_RETRIES:
                    time.sleep(RETRY_BACKOFF_BASE ** attempt)
                    continue
                resp.raise_for_status()

            return resp

        except requests.ConnectionError as exc:
            last_exception = exc
            logger.warning(
                "连接失败，第 %d/%d 次尝试: %s", attempt, MAX_RETRIES, url
            )
        except requests.Timeout as exc:
            last_exception = exc
            logger.warning(
                "请求超时，第 %d/%d 次尝试: %s", attempt, MAX_RETRIES, url
            )

        if attempt < MAX_RETRIES:
            wait = RETRY_BACKOFF_BASE ** attempt
            logger.info("等待 %d 秒后重试...", wait)
            time.sleep(wait)

    raise last_exception


# ============================================================================
# 爬取记录管理
# ============================================================================

def load_records() -> dict:
    """
    加载已爬取记录。

    记录格式：
    {
        "02692": {
            "name": "兆威机电",
            "scraped_at": "2026-02-28T10:30:00",
            "file_count": 14,
            "status": "success"    # success / no_documents / partial / failed
        }
    }

    Returns:
        记录字典，若文件不存在则返回空字典
    """
    if not RECORDS_FILE.exists():
        return {}

    try:
        with open(RECORDS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError) as exc:
        logger.warning("爬取记录文件损坏，将重新创建: %s", exc)
        return {}


def save_records(records: dict) -> None:
    """
    将爬取记录持久化到磁盘。

    使用写临时文件 + 原子替换的方式，防止中断导致文件损坏。
    """
    import tempfile
    tmp_fd, tmp_path = tempfile.mkstemp(
        dir=RECORDS_FILE.parent, suffix=".tmp"
    )
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, RECORDS_FILE)
    except Exception:
        # 清理临时文件
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def should_scrape(stock_code: str, records: dict) -> bool:
    """
    判断某个股份代号是否需要爬取。

    跳过条件：status 为 "success" 或 "no_documents"
    重试条件：status 为 "failed" 或 "partial"，或无记录

    Args:
        stock_code: 5 位股份代号（如 "02692"）
        records: 当前爬取记录

    Returns:
        True 表示需要爬取
    """
    if stock_code not in records:
        return True

    status = records[stock_code].get("status", "")
    # 已成功 或 确认无文档 → 跳过
    if status in ("success", "no_documents"):
        return False

    # failed / partial → 重试
    return True


# ============================================================================
# 步骤 1：获取新上市公司股份代号
# ============================================================================

def fetch_new_listing_stock_codes() -> List[dict]:
    """
    从港交所新上市信息页面解析股份代号和公司名称。

    解析"新上市公告、招股章程、股份配發結果"表格中的所有公司信息。

    Returns:
        公司列表，每项为 {"code": "02692", "name": "兆威机电"}
    """
    logger.info("正在获取新上市信息页面...")
    resp = http_get(URL_NEW_LISTINGS)
    resp.encoding = "utf-8"

    soup = BeautifulSoup(resp.text, "lxml")

    # 定位表格：class 包含 "table" 和 "migrate"
    table = soup.find("table", class_="table")
    if not table:
        logger.error("未找到新上市信息表格，页面结构可能已变更")
        return []

    companies = []
    rows = table.find_all("tr")

    for row in rows:
        cells = row.find_all("td")
        if len(cells) < 2:
            continue

        # 第一列：股份代号，第二列：公司名称
        raw_code = cells[0].get_text(strip=True)
        raw_name = cells[1].get_text(strip=True)

        # 过滤非数字内容（表头等）
        if not raw_code or not raw_code.isdigit():
            continue

        # 股份代号补零为 5 位
        stock_code = raw_code.zfill(5)
        companies.append({"code": stock_code, "name": raw_name})
        logger.info("  发现上市公司: %s %s", stock_code, raw_name)

    if not companies:
        logger.warning("新上市信息表格为空，当前没有新上市公司")

    return companies


# ============================================================================
# 步骤 2：股份代号 → stockId（内部 ID）
# ============================================================================

def lookup_stock_id(stock_code: str) -> Optional[int]:
    """
    通过港交所搜索 API 将股份代号转换为内部 stockId。

    调用 prefix.do JSONP 接口，解析返回的股票信息。

    Args:
        stock_code: 5 位股份代号（如 "02692"）

    Returns:
        内部 stockId（整数），查找失败返回 None
    """
    logger.info("正在查找 %s 的 stockId...", stock_code)

    params = {
        "callback": "callback",
        "lang": "ZH",
        "type": "A",
        "name": stock_code,
        "market": "SEHK",
    }

    try:
        resp = http_get(URL_STOCK_LOOKUP, params=params)
        text = resp.text.strip()

        # 解析 JSONP 响应：callback({...})
        # 提取括号内的 JSON 部分
        match = re.search(r"callback\((.+)\)", text, re.DOTALL)
        if not match:
            logger.error("stockId 查找返回格式异常: %s", text[:200])
            return None

        data = json.loads(match.group(1))
        stock_list = data.get("stockInfo", [])

        if not stock_list:
            logger.warning("未找到 %s 对应的股票信息", stock_code)
            return None

        # 精确匹配股份代号（结果可能包含多个股票）
        for stock in stock_list:
            if stock.get("code", "").strip() == stock_code:
                stock_id = stock["stockId"]
                logger.info("  %s → stockId = %d", stock_code, stock_id)
                return stock_id

        # 若无精确匹配，使用第一个结果
        stock_id = stock_list[0]["stockId"]
        logger.info(
            "  %s 未精确匹配，使用首个结果: stockId = %d (code=%s)",
            stock_code, stock_id, stock_list[0].get("code"),
        )
        return stock_id

    except (json.JSONDecodeError, KeyError, IndexError) as exc:
        logger.error("解析 stockId 失败 (%s): %s", stock_code, exc)
        return None


# ============================================================================
# 步骤 3：搜索展示文件
# ============================================================================

def search_display_documents(stock_id: int, stock_code: str) -> List[dict]:
    """
    通过标题搜索 API 查找指定公司的"展示文件"。

    调用 titleSearchServlet.do 接口，筛选 t1code=56000（展示文件类别）。

    Args:
        stock_id: 内部 stockId
        stock_code: 5 位股份代号（用于日志）

    Returns:
        文档列表，每项包含 FILE_LINK、TITLE 等字段
    """
    logger.info("正在搜索 %s 的展示文件...", stock_code)

    # 日期范围：从 2007 年（该 API 支持的最早日期）到今天
    today = datetime.now().strftime("%Y%m%d")

    params = {
        "sortDir": "0",
        "sortByOptions": "DateTime",
        "category": "0",
        "market": "SEHK",
        "stockId": str(stock_id),
        "documentType": "",
        "fromDate": "20070625",
        "toDate": today,
        "title": "",
        "searchType": "1",
        "t1code": T1_CODE_DISPLAY_DOCUMENTS,
        "t2Gcode": "-2",
        "t2code": "-2",
        "rowRange": "500",
        "lang": "zh",
    }

    try:
        resp = http_get(URL_TITLE_SEARCH, params=params)
        data = resp.json()
    except (json.JSONDecodeError, requests.RequestException) as exc:
        logger.error("搜索展示文件失败 (%s): %s", stock_code, exc)
        return []

    # result 字段是嵌套的 JSON 字符串，需要二次解析
    result_str = data.get("result", "[]")
    try:
        documents = json.loads(result_str)
    except json.JSONDecodeError:
        logger.error("解析搜索结果失败 (%s): result 字段格式异常", stock_code)
        return []

    record_count = data.get("recordCnt", 0)
    logger.info("  找到 %d 条展示文件记录", record_count)

    return documents


# ============================================================================
# 步骤 4：解析文档下载链接
# ============================================================================

def extract_pdf_links_from_htm(htm_url: str) -> List[dict]:
    """
    从 HTM 索引页中解析出所有 PDF 文档的链接和标题。

    展示文件的 HTM 索引页是一个包含多个 PDF 链接的 HTML 页面，
    每个链接对应一份展示文件（如公司章程、会计师报告等）。

    Args:
        htm_url: HTM 索引页的完整 URL

    Returns:
        PDF 列表，每项为 {"title": "公司章程", "url": "https://...pdf"}
    """
    logger.info("  正在解析 HTM 索引页: %s", htm_url)

    try:
        resp = http_get(htm_url)
        resp.encoding = "utf-8"
    except requests.RequestException as exc:
        logger.error("  获取 HTM 索引页失败: %s", exc)
        return []

    soup = BeautifulSoup(resp.text, "lxml")
    pdf_links = []

    # 查找所有指向 PDF 的链接
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if not href.lower().endswith(".pdf"):
            continue

        # 构建完整 URL（href 可能是相对路径）
        full_url = urljoin(htm_url, href)

        # 提取链接文本作为文件标题
        title = link.get_text(strip=True)
        if not title:
            # 若链接文本为空，尝试从父级元素获取
            parent = link.find_parent("td") or link.find_parent("div")
            if parent:
                # 获取同一行前面的文本作为标题
                prev_td = parent.find_previous_sibling("td")
                if prev_td:
                    title = prev_td.get_text(strip=True)

        if not title:
            # 最终降级：使用文件名
            title = urlparse(href).path.split("/")[-1]

        pdf_links.append({"title": title, "url": full_url})

    # 降级方案：若 BeautifulSoup 未提取到链接，用正则尝试
    if not pdf_links:
        logger.warning("  BeautifulSoup 未提取到 PDF 链接，尝试正则匹配...")
        pattern = re.compile(r'href=["\']([^"\']*\.pdf)["\']', re.IGNORECASE)
        for match in pattern.finditer(resp.text):
            href = match.group(1)
            full_url = urljoin(htm_url, href)
            filename = urlparse(href).path.split("/")[-1]
            pdf_links.append({"title": filename, "url": full_url})

    logger.info("  从索引页提取到 %d 个 PDF 链接", len(pdf_links))
    return pdf_links


def resolve_document_links(documents: List[dict]) -> List[dict]:
    """
    将搜索结果中的文档记录解析为可下载的 PDF 链接列表。

    处理两种文档类型：
    - 单个 PDF 文件：直接构建下载链接
    - HTM 索引页（multi-file）：请求索引页并提取其中的所有 PDF 链接

    Args:
        documents: titleSearchServlet 返回的文档列表

    Returns:
        PDF 列表，每项为 {"title": "...", "url": "https://...pdf"}
    """
    all_pdfs = []

    for doc in documents:
        file_link = doc.get("FILE_LINK", "")
        if not file_link:
            continue

        full_url = URL_BASE + file_link

        if file_link.lower().endswith(".htm") or file_link.lower().endswith(".html"):
            # HTM 索引页 → 解析出所有 PDF 链接
            pdfs = extract_pdf_links_from_htm(full_url)
            all_pdfs.extend(pdfs)
            time.sleep(REQUEST_DELAY)
        elif file_link.lower().endswith(".pdf"):
            # 单个 PDF 文件
            title = doc.get("TITLE", "") or doc.get("SHORT_TEXT", "")
            # 清理 HTML 标签
            title = re.sub(r"<[^>]+>", "", title).strip()
            if not title:
                title = file_link.split("/")[-1]
            all_pdfs.append({"title": title, "url": full_url})
        else:
            logger.warning("  未知文件类型，跳过: %s", file_link)

    return all_pdfs


# ============================================================================
# 步骤 5：下载文件
# ============================================================================

def download_file(url: str, save_path: Path) -> bool:
    """
    下载单个文件到指定路径。

    使用流式下载以控制内存占用，适合大文件。

    Args:
        url: 文件下载地址
        save_path: 本地保存路径

    Returns:
        True 表示下载成功
    """
    resp = None
    try:
        resp = http_get(url, stream=True)
        resp.raise_for_status()

        # 确保目标目录存在
        save_path.parent.mkdir(parents=True, exist_ok=True)

        with open(save_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)

        file_size = save_path.stat().st_size
        logger.info("    已下载: %s (%.1f KB)", save_path.name, file_size / 1024)
        return True

    except requests.RequestException as exc:
        logger.error("    下载失败 (%s): %s", url, exc)
        return False
    except IOError as exc:
        logger.error("    写入文件失败 (%s): %s", save_path, exc)
        return False
    finally:
        # 确保流式响应的连接被释放
        if resp is not None:
            resp.close()


def download_documents_for_company(
    stock_code: str,
    company_name: str,
    pdf_links: List[dict],
) -> Tuple[int, int]:
    """
    下载指定公司的所有展示文件 PDF。

    文件保存到 downloads/{代号}_{公司名}/ 目录下。

    Args:
        stock_code: 5 位股份代号
        company_name: 公司名称
        pdf_links: PDF 文件列表

    Returns:
        (成功数, 总数) 元组
    """
    # 构建公司目录名
    safe_name = sanitize_filename(company_name)
    company_dir = DOWNLOADS_DIR / f"{stock_code}_{safe_name}"
    company_dir.mkdir(parents=True, exist_ok=True)

    success_count = 0
    total_count = len(pdf_links)

    # 用于处理文件名冲突
    used_filenames = set()

    for i, pdf in enumerate(pdf_links, 1):
        url = pdf["url"]
        title = pdf["title"]

        logger.info(
            "  [%d/%d] 正在下载: %s", i, total_count, title
        )

        # 生成文件名：优先用标题，降级用 URL 中的文件名
        filename = sanitize_filename(title)
        if not filename.lower().endswith(".pdf"):
            filename += ".pdf"

        # 处理文件名冲突：添加序号后缀
        base_filename = filename
        counter = 1
        while filename.lower() in used_filenames:
            name_part = base_filename[:-4]  # 去掉 .pdf
            filename = f"{name_part}_{counter}.pdf"
            counter += 1

        used_filenames.add(filename.lower())
        save_path = company_dir / filename

        # 跳过已存在的文件（断点续传支持）
        if save_path.exists() and save_path.stat().st_size > 0:
            logger.info("    文件已存在，跳过: %s", filename)
            success_count += 1
            continue

        if download_file(url, save_path):
            success_count += 1

        time.sleep(DOWNLOAD_DELAY)

    return success_count, total_count


# ============================================================================
# 步骤 6：打包 ZIP
# ============================================================================

def create_zip_archive(new_companies: List[dict]) -> Optional[Path]:
    """
    将本次新下载的公司文件打包为 ZIP 压缩包。

    ZIP 内部保留公司目录结构：
    ├── 02692_兆威机电/
    │   ├── 公司章程.pdf
    │   └── ...
    └── 02649_优乐赛/
        └── ...

    Args:
        new_companies: 本次爬取的公司列表（包含 code、name）

    Returns:
        ZIP 文件路径，无文件可打包时返回 None
    """
    if not new_companies:
        return None

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.now().strftime("%Y%m%d")
    zip_path = OUTPUT_DIR / f"hkex_展示文件_{today}.zip"

    # 若同名 ZIP 已存在，加序号避免覆盖
    counter = 1
    while zip_path.exists():
        zip_path = OUTPUT_DIR / f"hkex_展示文件_{today}_{counter}.zip"
        counter += 1

    files_added = 0

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for company in new_companies:
            safe_name = sanitize_filename(company["name"])
            company_dir = DOWNLOADS_DIR / f"{company['code']}_{safe_name}"

            if not company_dir.exists():
                continue

            for file_path in sorted(company_dir.iterdir()):
                if file_path.is_file():
                    # ZIP 内的路径：{公司目录名}/{文件名}
                    arcname = f"{company_dir.name}/{file_path.name}"
                    zf.write(file_path, arcname)
                    files_added += 1

    if files_added == 0:
        # 无文件可打包，删除空 ZIP
        zip_path.unlink(missing_ok=True)
        logger.info("无文件可打包，跳过 ZIP 创建")
        return None

    zip_size = zip_path.stat().st_size
    logger.info(
        "ZIP 打包完成: %s (%d 个文件, %.1f MB)",
        zip_path.name, files_added, zip_size / (1024 * 1024),
    )
    return zip_path


# ============================================================================
# 主流程
# ============================================================================

def scrape_company(
    stock_code: str,
    company_name: str,
    records: dict,
) -> str:
    """
    爬取单个公司的展示文件，返回结果状态。

    完整流程：查找 stockId → 搜索展示文件 → 解析链接 → 下载 PDF

    Args:
        stock_code: 5 位股份代号
        company_name: 公司名称
        records: 爬取记录（会就地修改并持久化）

    Returns:
        状态字符串: "success" / "no_documents" / "partial" / "failed"
    """
    logger.info("=" * 60)
    logger.info("开始处理: %s %s", stock_code, company_name)
    logger.info("=" * 60)

    # 第 1 步：获取 stockId
    stock_id = lookup_stock_id(stock_code)
    if stock_id is None:
        logger.error("无法获取 %s 的 stockId，跳过该公司", stock_code)
        records[stock_code] = {
            "name": company_name,
            "scraped_at": datetime.now().isoformat(),
            "file_count": 0,
            "status": "failed",
            "error": "stockId 查找失败",
        }
        save_records(records)
        return "failed"

    time.sleep(REQUEST_DELAY)

    # 第 2 步：搜索展示文件
    documents = search_display_documents(stock_id, stock_code)
    if not documents:
        logger.info("%s 没有展示文件", stock_code)
        records[stock_code] = {
            "name": company_name,
            "scraped_at": datetime.now().isoformat(),
            "file_count": 0,
            "status": "no_documents",
        }
        save_records(records)
        return "no_documents"

    time.sleep(REQUEST_DELAY)

    # 第 3 步：解析所有 PDF 下载链接
    pdf_links = resolve_document_links(documents)
    if not pdf_links:
        logger.warning("%s 的展示文件中未找到可下载的 PDF", stock_code)
        records[stock_code] = {
            "name": company_name,
            "scraped_at": datetime.now().isoformat(),
            "file_count": 0,
            "status": "no_documents",
        }
        save_records(records)
        return "no_documents"

    logger.info("共解析到 %d 个 PDF 文件，开始下载...", len(pdf_links))

    # 第 4 步：下载所有 PDF
    success_count, total_count = download_documents_for_company(
        stock_code, company_name, pdf_links
    )

    # 第 5 步：记录结果
    if success_count == total_count:
        status = "success"
    elif success_count > 0:
        status = "partial"
    else:
        status = "failed"

    records[stock_code] = {
        "name": company_name,
        "scraped_at": datetime.now().isoformat(),
        "file_count": success_count,
        "total_count": total_count,
        "status": status,
    }
    save_records(records)

    logger.info(
        "%s 处理完成: %d/%d 个文件下载成功 (状态: %s)",
        stock_code, success_count, total_count, status,
    )
    return status


def main():
    """
    爬虫主入口。

    执行完整的增量爬取流程：
    1. 获取新上市公司列表
    2. 过滤已爬取的公司
    3. 逐个爬取新公司的展示文件
    4. 打包下载文件为 ZIP
    5. 输出摘要报告
    """
    logger.info("=" * 60)
    logger.info("HKEX 新上市公司展示文件爬虫启动")
    logger.info("时间: %s", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    logger.info("=" * 60)

    # 创建必要的目录
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 加载爬取记录
    records = load_records()
    logger.info("已加载爬取记录: %d 条", len(records))

    # 步骤 1：获取新上市公司列表
    companies = fetch_new_listing_stock_codes()
    if not companies:
        logger.info("当前没有新上市公司数据，退出")
        return

    logger.info("共发现 %d 家上市公司", len(companies))

    # 步骤 2：过滤出需要爬取的公司
    new_companies = [
        c for c in companies if should_scrape(c["code"], records)
    ]

    if not new_companies:
        logger.info("所有公司均已爬取，无需处理")
        logger.info("若需重新爬取，请删除或编辑 %s", RECORDS_FILE)
        return

    skipped = len(companies) - len(new_companies)
    if skipped > 0:
        logger.info("跳过已爬取的 %d 家公司", skipped)
    logger.info("本次需要爬取 %d 家新公司", len(new_companies))

    # 步骤 3：逐个爬取
    results = {"success": 0, "no_documents": 0, "partial": 0, "failed": 0}
    successfully_scraped = []

    for i, company in enumerate(new_companies, 1):
        logger.info(
            "\n>>> 进度: [%d/%d] %s %s",
            i, len(new_companies), company["code"], company["name"],
        )

        status = scrape_company(company["code"], company["name"], records)
        results[status] = results.get(status, 0) + 1

        if status in ("success", "partial"):
            successfully_scraped.append(company)

        # 公司间的请求间隔
        if i < len(new_companies):
            time.sleep(REQUEST_DELAY)

    # 步骤 4：打包 ZIP
    if successfully_scraped:
        logger.info("\n正在打包下载文件...")
        zip_path = create_zip_archive(successfully_scraped)
        if zip_path:
            logger.info("ZIP 文件: %s", zip_path)

    # 步骤 5：摘要报告
    logger.info("\n" + "=" * 60)
    logger.info("爬取完成！摘要报告:")
    logger.info("=" * 60)
    logger.info("  总计公司数:  %d", len(companies))
    logger.info("  本次处理:    %d", len(new_companies))
    logger.info("  成功:        %d", results["success"])
    logger.info("  无展示文件:  %d", results["no_documents"])
    logger.info("  部分成功:    %d", results["partial"])
    logger.info("  失败:        %d", results["failed"])
    logger.info("  跳过(已爬取): %d", skipped)
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
