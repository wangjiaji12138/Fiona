"""仅供本机使用的问答服务。只允许访问本次服务已引用的 PDF。"""

from secrets import token_urlsafe
from threading import Lock

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from openai import OpenAIError
from pydantic import BaseModel, Field
from pymysql import MySQLError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from fiona.library import Library
from fiona.query import QueryPlanError
from fiona.viewer import STYLE, render
from fiona.workflow import ask


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=4000)


def create_app(device=None):
    app = FastAPI(title="Fiona")
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )
    library = Library(device)
    files = {}
    lock = Lock()

    def pdf_link(path):
        with lock:
            if path not in files:
                files[path] = token_urlsafe(24)
            return "/pdf/" + files[path]

    @app.get("/pdf/{token}")
    def pdf(token: str):
        with lock:
            path = next((p for p, key in files.items() if key == token), None)
        if path is None or not path.is_file():
            raise HTTPException(404, "找不到引用文件")
        return FileResponse(path, media_type="application/pdf")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return (
            """<!doctype html><html lang="zh"><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <title>Fiona · 文献问答</title><style>"""
            + STYLE
            + """</style>
        <main style="max-width:820px"><header><b>FIONA / 文献问答</b>本机论文库</header>
        <h1>你想查阅什么？</h1><form>
        <textarea rows="4" placeholder="例如，AST-DGCN 如何构建动态邻接矩阵？" required maxlength="4000"></textarea>
        <small>问题与相关原文将发送给 DeepSeek。PDF 保留在本机。</small><br>
        <button>检索并生成回答</button><p role="status"></p></form></main>
        <script>
        document.querySelector('form').onsubmit=async event=>{
          event.preventDefault()
          const button=document.querySelector('button'),status=document.querySelector('p')
          button.disabled=true
          status.textContent='正在研究文献并核对引用，请稍候…'
          try {
            const response=await fetch('/ask',{method:'POST',headers:{'Content-Type':'application/json'},
              body:JSON.stringify({question:document.querySelector('textarea').value})})
            if(!response.ok)throw Error((await response.json()).detail)
            const html=await response.text()
            document.open()
            document.write(html)
            document.close()
          }catch(error){status.textContent=error.message;button.disabled=false}
        }
        </script></html>"""
        )

    @app.post("/ask")
    def answer(body: Question, request: Request, output: str = "html"):
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415, "请使用 JSON")
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "只接受本机页面的请求")
        try:
            result = ask(body.question, library)
            if output == "json":
                return result
            return HTMLResponse(
                render(result, pdf_link).replace(
                    "<header>", '<a href="/">← 新问题</a><header>', 1
                )
            )
        except MySQLError:
            raise HTTPException(503, "论文数据库不可用") from None
        except OpenAIError:
            raise HTTPException(
                502, "DeepSeek 请求失败，请检查密钥、额度和网络"
            ) from None
        except QueryPlanError:
            raise HTTPException(
                422, "本地模型连续两次未生成有效查询计划，本次检索已停止"
            ) from None
        except (ValueError, TypeError):
            raise HTTPException(422, "输入或来源数据无效") from None
        except (RuntimeError, OSError):
            raise HTTPException(
                503, "模型、检索服务或原文读取失败，请检查本机配置"
            ) from None

    return app
