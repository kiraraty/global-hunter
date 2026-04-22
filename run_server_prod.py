"""启动 Stock Agent API 服务 (生产模式，无热重载)"""
import os
from dotenv import load_dotenv
load_dotenv()

# 统一设置代理（yfinance / requests 等库会读取这些环境变量）
for key in ("HTTP_PROXY", "HTTPS_PROXY"):
    val = os.getenv(key)
    if val:
        os.environ[key] = val
        os.environ[key.lower()] = val

import uvicorn

if __name__ == "__main__":
    uvicorn.run("server.app:app", host="0.0.0.0", port=9002, reload=False)
