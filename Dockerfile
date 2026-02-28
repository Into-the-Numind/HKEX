# ============================================================================
# Stage 1: 构建前端
# ============================================================================
FROM node:20-alpine AS frontend-build

WORKDIR /build

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# ============================================================================
# Stage 2: Python 运行时
# ============================================================================
FROM python:3.9-slim

WORKDIR /app

# 安装 Python 依赖
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 复制后端代码
COPY app.py hkex_scraper.py ./

# 复制前端构建产物
COPY --from=frontend-build /build/dist ./frontend/dist

# 创建数据目录
RUN mkdir -p downloads output data

EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
