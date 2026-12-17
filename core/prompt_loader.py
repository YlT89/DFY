from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PROMPTS_DIR = BASE_DIR / "prompts"

PROMPT_MODULES = [
    "core_identity.md",
]


def load_system_prompt() -> str:
    sections = []

    for relative_path in PROMPT_MODULES:
        file_path = PROMPTS_DIR / relative_path

        if not file_path.is_file():
            raise FileNotFoundError(f"提示词模块不存在：{file_path}")

        content = file_path.read_text(encoding="utf-8").strip()

        if not content:
            raise ValueError(f"提示词模块为空：{file_path}")

        sections.append(f"# 模块：{relative_path}\n\n{content}")

    return "\n\n---\n\n".join(sections)
