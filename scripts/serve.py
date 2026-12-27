"""启动本地 Fiona 问答页。"""

import argparse

import uvicorn

from fiona.service import create_app

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    uvicorn.run(
        create_app(args.device), host="127.0.0.1", port=args.port, access_log=False
    )
