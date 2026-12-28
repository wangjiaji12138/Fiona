"""单次问答共享材料。只读查询不能访问论文库、文件或其他会话。"""

import json
from threading import Lock
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    context: Literal["list", "search", "read"]
    kind: Literal["", "plan", "query", "evidence", "report", "draft", "review"] = ""
    task: str = ""
    doc_id: str = ""
    target: str = ""
    offset: int = Field(default=0, ge=0)


class ContextTool:
    def __init__(self):
        self._lock = Lock()
        self._items = {}
        self._tasks = {}

    def publish(self, key, kind, value, task=""):
        # 已发布的值不再就地修改，同一原文可被多个分支命中。
        with self._lock:
            if key in self._items and self._items[key] != (kind, value):
                raise ValueError(f"共享材料标识冲突：{key}")
            self._items[key] = (kind, value)
            if task:
                self._tasks.setdefault(key, set()).add(task)

    def lookup(self, request):
        with self._lock:
            if request.context == "read":
                item = self._items.get(request.target)
                if item is None:
                    return {"error": "未知材料编号，请查目录"}
                kind, value = item
                return {"id": request.target, "kind": kind, "value": value}
            items = [
                (key, kind, value, sorted(self._tasks.get(key, ())))
                for key, (kind, value) in self._items.items()
                if (not request.kind or kind == request.kind)
                and (not request.task or request.task in self._tasks.get(key, ()))
            ]

        matches = []
        for key, kind, value, tasks in sorted(items):
            if request.doc_id and value.get("doc_id") != request.doc_id:
                continue
            text = json.dumps(value, ensure_ascii=False)
            if request.context == "search" and request.target.casefold() not in text.casefold():
                continue
            matches.append({
                "id": key, "kind": kind, "tasks": tasks,
                "doc_id": value.get("doc_id"), "chunk_id": value.get("chunk_id"),
                "preview": value.get("content", text)[:100],
            })
        return {"total": len(matches), "items": matches[request.offset:request.offset + 8]}
