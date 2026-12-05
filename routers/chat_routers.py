from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlmodel import Session ,select
import tiktoken
from langchain_openai import ChatOpenAI
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from langchain_core.messages import AIMessage, ToolMessage
import asyncio

# 导入项目内的依赖
from db.session import get_db
from models.chat import ChatMessage
from schemas.chat_schemas import ChatRequest
from core.config import settings
from core.Tookls.weather import get_weather
from core.Tookls.search import tavily_tool
from core.Tookls.update import prompt_tools




with open(settings.PROMPT_FILE, "r", encoding="utf-8") as f:
    PERSONA_PROMPT = f.read()


def truncate_messages(messages: list, max_tokens: int = 30000):
    """从最老的消息开始删，直到总 Token 数小于限制（兼容 dict / 对象 / 多模态 content）"""
    encoding = tiktoken.get_encoding("cl100k_base")

    def count_tokens(m):
        c = m['content'] if isinstance(m, dict) else m.content
        if isinstance(c, list):
            return sum(
                len(encoding.encode(part.get('text', '')))
                for part in c
                if part.get('type') == 'text'
            )
        return len(encoding.encode(c or ""))

    total_tokens = sum(count_tokens(m) for m in messages)
    while total_tokens > max_tokens and len(messages) > 1:
        removed = messages.pop(1)
        total_tokens -= count_tokens(removed)
    return messages



chat_router = APIRouter(prefix="/chat", tags=["AI 对话"])


@chat_router.post("/ask")
async def chat_with_ai(
        req: ChatRequest,
        db: Session = Depends(get_db),
):
    # 2、先查历史记录（此时数据库里还没有当前问题）
    history_records = db.exec(
        select(ChatMessage)
        .order_by(ChatMessage.create_time.desc())
        .limit(51)
    ).all()
    history_records.reverse()

    # --- 无论是纯文本还是带图，先把工具准备好 ---
    tools = [get_weather, tavily_tool, *prompt_tools]

    # 构建基础 messages
    current_time = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")
    messages = [{"role": "system", "content": f"{PERSONA_PROMPT}\n\n当前北京时间：{current_time}"}]
    # 只保留最近一张历史图片
    last_image_index = max(
        (i for i, msg in enumerate(history_records) if msg.image_url),
        default=-1
    )

    for i, msg in enumerate(history_records):
        if msg.image_url and i == last_image_index:
            messages.append({
                'role': msg.role_type,
                'content': [
                    {'type': 'text', 'text': msg.content or ""},
                    {'type': 'image_url', 'image_url': {'url': msg.image_url}}
                ]
            })
        else:
            content = msg.content or ""

            if msg.image_url:
                content += "\n[历史图片已省略]"

            messages.append({
                'role': msg.role_type,
                'content': content
            })

    # ==========================================
    # 统一的入口处理：无论图文，先存库，再拼接
    # ==========================================
    save_img_url = req.image_urls[0] if req.image_urls else None
    db.add(ChatMessage(
        role_type="user",
        content=req.question,
        image_url=save_img_url
    ))
    db.commit()

    # 构造当前问题的 content（区分纯文本和图文）
    if req.image_urls:
        user_content = [{"type": "text", "text": req.question}]
        for url in req.image_urls:
            user_content.append({"type": "image_url", "image_url": {"url": url}})
    else:
        user_content = req.question

    # 追加到咱们头顶上已经拼好的 messages 列表里
    messages.append({"role": "user", "content": user_content})
    messages = truncate_messages(messages, max_tokens=24000)

    # ==========================================
    # 统一的流式生成器
    # ==========================================
    async def unified_stream_generator():
        full_ai_response = ""

        heartbeat_interval = 15

        async def stream_with_heartbeat(async_stream):
            """
            独立读取模型流，通过 Queue 将数据传递给主生成器。
            主生成器等待数据期间可以定时发送 SSE 心跳。
            """
            queue = asyncio.Queue()

            async def producer():
                try:
                    async for chunk in async_stream:
                        await queue.put(("chunk", chunk))

                except Exception as e:
                    await queue.put(("error", e))

                finally:
                    await queue.put(("finished", None))

            producer_task = asyncio.create_task(producer())

            try:
                while True:
                    try:
                        event_type, data = await asyncio.wait_for(
                            queue.get(),
                            timeout=heartbeat_interval
                        )

                    except asyncio.TimeoutError:
                        yield None
                        continue

                    if event_type == "chunk":
                        yield data

                    elif event_type == "error":
                        raise data

                    elif event_type == "finished":
                        break

            finally:
                # 正常结束时 producer 已完成；
                # 如果外部取消生成器，则取消并等待读取任务退出。
                if not producer_task.done():
                    producer_task.cancel()

                await asyncio.gather(
                    producer_task,
                    return_exceptions=True
                )

        try:
            print("[TRACE] unified_stream_generator 已启动", flush=True)   #
            # 【分支1：如果是带图，走纯原生 Vision 流式，不强求工具】
            if req.image_urls:
                client = ChatOpenAI(
                    model=settings.vision_model,
                    api_key=settings.api_key,
                    base_url="https://api.deepseek.com",
                    streaming=True,
                )
                async for chunk in stream_with_heartbeat(
                        client.astream(messages)
                ):
                    if chunk is None:
                        yield ": heartbeat\n\n"
                        continue

                    if chunk.content:
                        full_ai_response += chunk.content

                        payload = json.dumps(
                            {"content": chunk.content},
                            ensure_ascii=False
                        )

                        yield f"data: {payload}\n\n"


            # 【分支2：如果是纯文本，走我们手写的原生 Agent 多步循环流式】
            else:
                client = ChatOpenAI(
                    model="deepseek-flash",
                    api_key=settings.api_key,
                    base_url="https://api.deepseek.com",
                )
                # 绑定最新的提示词管理工具
                llm_with_tools = client.bind_tools(tools)

                # 核心循环：处理工具调用
                while True:
                    full_chunk = None  # 用来把流式碎片的工具调用拼起来

                    print(
                        "[TRACE] 正在请求 DeepSeek，准备接收数据",
                        flush=True
                    )

                    async for chunk in stream_with_heartbeat(
                            llm_with_tools.astream(messages)
                    ):
                        # None 代表心跳时间到了，没有模型数据
                        if chunk is None:
                            yield ": heartbeat\n\n"
                            continue

                        # 只要模型输出正文，立即发送
                        if chunk.content:
                            full_ai_response += chunk.content

                            payload = json.dumps(
                                {"content": chunk.content},
                                ensure_ascii=False
                            )

                            yield f"data: {payload}\n\n"

                        # 拼接完整模型响应，包括工具调用碎片
                        if full_chunk is None:
                            full_chunk = chunk
                        else:
                            full_chunk += chunk

                    if not full_chunk:
                        break

                    # 将本轮 AI 响应加入历史
                    messages.append(
                        AIMessage(
                            content=full_chunk.content,
                            tool_calls=full_chunk.tool_calls
                        )
                    )
                    # 如果没调用工具，说明这轮对话真结束了
                    if not full_chunk.tool_calls:
                        break

                    # 如果调用了工具，依次执行，然后继续外层 while 循环，让它带着结果再流式回答
                    # 执行工具调用
                    for tool_call in full_chunk.tool_calls:
                        tool_name = tool_call["name"]

                        status_text = f"🔍 正在执行: {tool_name}"

                        yield (
                            f"data: {json.dumps({'content': status_text}, ensure_ascii=False)}\n\n"
                        )

                        tool_map = {t.name: t for t in tools}
                        tool_func = tool_map[tool_name]

                        tool_result = await tool_func.ainvoke(
                            tool_call["args"]
                        )

                        messages.append(
                            ToolMessage(
                                content=json.dumps(
                                    tool_result,
                                    ensure_ascii=False
                                ),
                                tool_call_id=tool_call.get(
                                    "id",
                                    "call_unknown"
                                )
                            )
                        )

            yield "data: [DONE]\n\n"


        except Exception as e:
            print(
                f"[ERROR] unified_stream_generator: {e}",
                flush=True
            )

            err = json.dumps(
                {"error": str(e)},
                ensure_ascii=False
            )

            yield f"data: [ERROR] {err}\n\n"
            yield "data: [DONE]\n\n"

        finally:
            # 统一保存 AI 最终回复到数据库
            if full_ai_response:
                ai_msg = ChatMessage(
                    role_type="assistant",
                    content=full_ai_response
                )
                db.add(ai_msg)
                db.commit()

    return StreamingResponse(
        unified_stream_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )

