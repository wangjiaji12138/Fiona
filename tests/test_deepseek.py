import os
import unittest
from importlib.util import find_spec
from unittest.mock import patch

if find_spec("openai") is None:
    raise unittest.SkipTest("未安装可选依赖 deepseek")

from fiona.deepseek import chat


class DeepSeekTests(unittest.TestCase):
    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""})
    @patch("fiona.deepseek.OpenAI")
    def test_missing_key(self, sdk):
        with self.assertRaisesRegex(RuntimeError, "DEEPSEEK_API_KEY"):
            chat("问题")
        sdk.assert_not_called()

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test"})
    @patch("fiona.deepseek.OpenAI")
    def test_request_and_incomplete_answers(self, sdk):
        create = sdk.return_value.__enter__.return_value.chat.completions.create
        response = create.return_value
        choice = response.choices[0]
        choice.finish_reason = "stop"
        choice.message.content = " OK "
        response.usage = None
        result = chat("问题", system="角色", thinking=True, max_tokens=128)
        self.assertEqual(result.text, "OK")
        self.assertIsNone(result.prompt_tokens)
        self.assertEqual(
            create.call_args.kwargs,
            {
                "model": "deepseek-flash",
                "messages": [
                    {"role": "system", "content": "角色"},
                    {"role": "user", "content": "问题"},
                ],
                "max_tokens": 128,
                "extra_body": {"thinking": {"type": "enabled"}},
            },
        )
        choice.finish_reason = "length"
        with self.assertRaisesRegex(RuntimeError, "length"):
            chat("问题")
        choice.finish_reason = "stop"
        choice.message.content = ""
        with self.assertRaisesRegex(RuntimeError, "空回答"):
            chat("问题")
