"""用固定短消息检查 DeepSeek Flash 连接，不读取论文或数据库。"""

from openai import APIStatusError, OpenAIError

from fiona.deepseek import chat


def main():
    try:
        result = chat("只回复大写字母 OK", max_tokens=16)
    except APIStatusError as exc:
        raise SystemExit(f"DeepSeek 请求失败，HTTP {exc.status_code}") from None
    except OpenAIError as exc:
        raise SystemExit(f"DeepSeek 请求失败，{type(exc).__name__}") from None
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    print(
        f"{result.model} | 输入 {result.prompt_tokens} tokens | 输出 {result.completion_tokens} tokens"
    )
    print(result.text)


if __name__ == "__main__":
    main()
