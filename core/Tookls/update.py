
import os
import tempfile
from pathlib import Path

from langchain.tools import tool
from core.config import settings

PROMPTS_DIR = (settings.BASE_DIR / "prompts").resolve()


def _resolve_prompt_path(relative_path: str) -> Path:
    """只允许访问 prompts 目录内的正式 Markdown 文件。"""
    if not relative_path or Path(relative_path).is_absolute():
        raise ValueError("必须提供 prompts 目录内的相对路径")

    relative = Path(relative_path)

    if ".." in relative.parts or relative.suffix.lower() != ".md":
        raise ValueError("只允许访问 Markdown 文件，禁止路径跳转")

    if any(".before_" in part for part in relative.parts):
        raise ValueError("禁止修改迁移备份文件")

    target = (PROMPTS_DIR / relative).resolve()

    try:
        target.relative_to(PROMPTS_DIR)
    except ValueError:
        raise ValueError("访问路径超出 prompts 目录")

    if not target.is_file():
        raise FileNotFoundError(f"文件不存在：{relative_path}")

    return target


@tool
def read_prompt_file(relative_path: str) -> str:
    """读取 prompts 目录内指定的正式 Markdown 文件。"""
    try:
        target = _resolve_prompt_path(relative_path)
        return target.read_text(encoding="utf-8")
    except Exception as exc:
        return f"读取失败：{exc}"


@tool
def replace_in_prompt_file(
    relative_path: str,
    target_text: str,
    new_text: str,
) -> str:
    """
    安全修改指定提示词文件。
    仅当原文恰好出现一次时修改。
    不创建备份，使用临时文件和原子替换保证写入完整性。
    """
    if not relative_path or not target_text or not new_text:
        return "失败：文件路径、原文和新内容均不能为空"

    temp_path = None

    try:
        target = _resolve_prompt_path(relative_path)
        original = target.read_text(encoding="utf-8")

        count = original.count(target_text)

        if count == 0:
            return "修改失败：没有找到目标原文，请先读取文件确认内容"

        if count != 1:
            return f"修改失败：目标原文出现 {count} 次，必须先缩小匹配范围"

        updated = original.replace(target_text, new_text, 1)

        if updated == original:
            return "无需修改：新旧内容相同"

        # 在原文件所在目录创建临时文件，确保原子替换
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=target.parent,
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_file.write(updated)
            temp_path = Path(temp_file.name)

        # 原子替换正式文件，不生成任何备份
        os.replace(temp_path, target)
        temp_path = None

        # 写入后校验
        verified = target.read_text(encoding="utf-8")

        if verified != updated:
            raise RuntimeError("写入后校验失败")

        return (
            "修改成功\n"
            f"文件：{relative_path}\n"
            "唯一匹配检查通过\n"
            "原子替换成功\n"
            "写入后校验通过\n"
            "未创建备份文件"
        )

    except Exception as exc:
        return f"修改失败：{exc}"

    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


prompt_tools = [read_prompt_file]
