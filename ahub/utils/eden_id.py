"""Eden 统一身份与 Eden 号 (Eden ID) 规范工具模块。

规范：
1. Eden 号格式为：username@eden.ai
2. 不可包含中文字符。
3. 当用户名为中文时，自动进行中文音化（拼音罗马音转换，如“苏河”音化为“suhe” -> suhe@eden.ai）。
4. 仅保留小写字母、数字、下划线与连字符。
"""

import re
from typing import Any, Optional

try:
    from pypinyin import lazy_pinyin
except ImportError:
    lazy_pinyin = None


def to_eden_handle(val: Optional[Any]) -> str:
    """将用户名或旧标识音化为合法的纯英文数字下划线 handle。

    例如：
    - '苏河' -> 'suhe'
    - '苏河_01' -> 'suhe_01'
    - '张三' -> 'zhangsan'
    - 'Alice' -> 'alice'
    - 'suhe@eden.local' -> 'suhe'
    - '苏河@eden.ai' -> 'suhe'
    """
    if not val:
        return "user"
    raw = str(val).strip()
    if "@" in raw:
        raw = raw.split("@")[0].strip()
    if not raw:
        return "user"

    if lazy_pinyin is not None:
        parts = lazy_pinyin(raw)
        romanized = "".join(parts).lower()
    else:
        romanized = raw.lower()

    # 将空白替换为下划线，移除非字母数字下划线减号字符
    romanized = re.sub(r"\s+", "_", romanized)
    cleaned = re.sub(r"[^a-z0-9_-]", "", romanized)
    return cleaned or "user"


def to_eden_id(val: Optional[Any]) -> str:
    """将用户名或旧账号格式化为标准的 Eden 号：<handle>@eden.ai。"""
    handle = to_eden_handle(val)
    return f"{handle}@eden.ai"
