import os
from langchain.tools import tool

# 获取绝对路径
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROMPT_FILE = os.path.join(BASE_DIR, "prompts.txt")

@tool
def read_prompts_file() -> str:
    """读取当前的 prompts.txt 文件内容。在修改之前，务必先调用此工具查看原内容。"""
    if not os.path.exists(PROMPT_FILE):
        return "文件不存在"
    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        return f.read()

@tool
def replace_in_prompts_file(target_text: str, new_text: str) -> str:
    """局部替换工具。
    支持将 prompts.txt 中的特定内容（target_text）替换为新内容（new_text）。
    请确保 target_text 是原文件中完全匹配的一段文字，否则会替换失败。
    """
    if not target_text or not new_text:
        return "失败：原内容和替换内容都不能为空"

    with open(PROMPT_FILE, "r", encoding="utf-8") as f:
        content = f.read()

    if target_text not in content:
        return f"替换失败：在文件中没有找到完全匹配的文本 ‘{target_text}'。请先调用 read_prompts_file 确认原文字"

    # 执行局部替换
    updated_content = content.replace(target_text, new_text)

    # 备份
    with open(PROMPT_FILE + ".bak", "w", encoding="utf-8") as f:
        f.write(content)

    # 写回
    with open(PROMPT_FILE, "w", encoding="utf-8") as f:
        f.write(updated_content)

    return "✅ 局部替换成功！"


# 打包工具列表，供大模型调用
prompt_tools = [read_prompts_file, replace_in_prompts_file]
