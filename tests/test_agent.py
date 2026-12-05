from dotenv import load_dotenv
load_dotenv() # 👈 核心：必须最先执行，把 .env 灌进系统

from langchain_openai import ChatOpenAI
from core.Tookls.update import prompt_tools
from core.config import settings

# 1. 初始化模型（从 .env 拿 Key），并绑定工具
llm = ChatOpenAI(
    model="deepseek-flash",
    api_key=settings.api_key,
    base_url="https://api.deepseek.com",
)
llm_with_tools = llm.bind_tools(prompt_tools)

print("=== 文件管家已上线（精准替换版），输入 exit 退出 ===")

# 2. 终端循环
while True:
    user_input = input("\n你：")
    if user_input.strip().lower() == "exit":
        break

    messages = [("user", user_input)]

    # 👇 核心修复：用内层循环处理“多步思考”
    while True:
        ai_msg = llm_with_tools.invoke(messages)

        # 如果 AI 没有要求调工具，说明它回答完了，跳出内层循环
        if not ai_msg.tool_calls:
            print(f"\n管家：{ai_msg.content}")
            break

        # 如果有工具调用，处理所有节点
        messages.append(ai_msg)
        for tool_call in ai_msg.tool_calls:
            print(f"\n[🤖 大脑思考] 决定调用工具：{tool_call['name']}")
            print(f"[📦 传入参数] {tool_call['args']}")

            tool_map = {t.name: t for t in prompt_tools}
            tool_func = tool_map[tool_call["name"]]
            tool_result = tool_func.invoke(tool_call["args"])
            print(f"[🛠️ 执行结果] {tool_result[:50]}...")  # 截断打印防止刷屏

            # 把工具执行结果追加到历史中
            from langchain_core.messages import ToolMessage

            messages.append(ToolMessage(
                content=str(tool_result),
                tool_call_id=tool_call["id"]
            ))

    # 4. 如果模型决定调工具
    if ai_msg.tool_calls:
        tool_call = ai_msg.tool_calls[0]
        print(f"\n[🤖 大脑思考] 决定调用工具：{tool_call['name']}")
        print(f"[📦 传入参数] {tool_call['args']}")

        # 动态执行对应的工具函数
        tool_map = {t.name: t for t in prompt_tools}
        tool_func = tool_map[tool_call["name"]]
        tool_result = tool_func.invoke(tool_call["args"])
        print(f"[🛠️ 执行结果] {tool_result}")

        # 5. 把工具执行结果交还给大模型，让它做最终回应
        messages.append(ai_msg)
        messages.append({
            "role": "tool",
            "content": tool_result,
            "tool_call_id": tool_call["id"]
        })

        # 大模型拿到结果，进行二次总结
        final_msg = llm_with_tools.invoke(messages)
        print(f"\n管家：{final_msg.content}")

    else:
        # 没调工具，直接回答
        print(f"\n管家：{ai_msg.content}")