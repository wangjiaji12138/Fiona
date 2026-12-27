"""Fiona 各智能体共用的 DeepSeek Flash 文本接口。"""

import os
from dataclasses import dataclass

from openai import OpenAI


@dataclass(frozen=True)
class ChatResult:
    text: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None


def chat(
    prompt: str,
    *,
    system: str = "",
    max_tokens: int = 2048,
    thinking: bool = False,
    json_mode: bool = False,
) -> ChatResult:
    """发送一次独立请求。调用方负责选择上下文和保存对话状态。"""
    if not prompt.strip() or max_tokens <= 0:
        raise ValueError("问题不能为空，max_tokens 必须为正数")
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not key:
        raise RuntimeError("请设置环境变量 DEEPSEEK_API_KEY")

    messages = []
    if system.strip():
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    with OpenAI(
        api_key=key, base_url="https://api.deepseek.com", timeout=60, max_retries=0
    ) as client:
        response = client.chat.completions.create(
            model="deepseek-flash",
            messages=messages,
            max_tokens=max_tokens,
            **({"response_format": {"type": "json_object"}} if json_mode else {}),
            extra_body={"thinking": {"type": "enabled" if thinking else "disabled"}},
        )

    if not response.choices:
        raise RuntimeError("DeepSeek 未返回候选回答")
    choice = response.choices[0]
    if choice.finish_reason != "stop":
        raise RuntimeError(f"DeepSeek 未正常完成回答（{choice.finish_reason}）")
    text = (choice.message.content or "").strip()
    if not text:
        raise RuntimeError("DeepSeek 返回空回答")
    usage = response.usage
    return ChatResult(
        text,
        response.model,
        usage.prompt_tokens if usage else None,
        usage.completion_tokens if usage else None,
    )
