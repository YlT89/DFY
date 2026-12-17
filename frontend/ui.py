import streamlit as st
import requests
import json
import time
import os
import base64



# 装修页面（可以理解为给屋里添置家具），必须放最前面
st.set_page_config(page_title="AI 知识库助手", page_icon="🤖")
st.title("🤖 我的专属 AI 知识库")


if "uploader_key" not in st.session_state:
    st.session_state.uploader_key = 0


# 本地跑的时候，指向 DFY 后端的 8001 端口
API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8001")

# 拉取历史消息
if 'messages' not in st.session_state:
    st.session_state.messages = []

    # 一刷新，就悄悄去后台要历史记录
    try:
        resp = requests.get(f"{API_BASE_URL}/api/history/historical")
        if resp.status_code == 200:
            history_data = resp.json()
            for msg in history_data:
                # 把历史数据按 Streamlit 的格式塞进 session_state
                st.session_state.messages.append({
                    "role": msg["role"],
                    "content": msg["content"],
                    "image_url": msg.get("image_url")  # 兼容之前的图片
                })
    except Exception as e:
        print(f"拉取历史记录失败: {e}")

# 必须有这一段，要把 session_state 里的消息显示出来！
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        if message.get("image_url"):
            st.image(message["image_url"])

        for img in message.get("image_urls", []):
            st.image(img, width=200)

        st.markdown(message["content"])



# 侧边栏配置
with st.sidebar:
    st.header("⚙️ 个人 AI 终端")
    st.info("💡 私人专属助手，无需 Token。")
    st.header("📷 识图模式")
    uploaded_files = st.file_uploader(
        "上传图片",
        type=["png", "jpg", "jpeg"],
        accept_multiple_files=True,
        key=f"img_uploader_{st.session_state.uploader_key}"  # <- 核心：加上动态 key
    )
    image_urls = []
    if uploaded_files:
        for file in uploaded_files:
            img_bytes = file.read()
            base64_str = base64.b64encode(img_bytes).decode("utf-8")
            image_urls.append(f"data:{file.type};base64,{base64_str}")

    # ==========================================
    # 待确认知识操作区域
    # ==========================================

    st.divider()
    st.subheader("待确认的知识库操作")

    try:
        pending_resp = requests.get(
            f"{API_BASE_URL}/api/knowledge/operations/pending",
            params={"limit": 20},
            timeout=10,
        )

        if pending_resp.status_code == 200:
            pending_data = pending_resp.json()
            operations = pending_data.get("operations", [])

            if isinstance(operations, str):
                operations = json.loads(operations)

            if isinstance(operations, dict):
                operations = operations.get("operations", [])

            if operations:
                for operation in operations:
                    operation_id = operation.get("operation_id")
                    action = operation.get("action", "未知操作")
                    payload = operation.get("payload", {})

                    action_names = {
                        "add": "新增知识",
                        "update": "修改知识",
                        "delete": "删除知识",
                    }

                    with st.expander(
                            f"{action_names.get(action, action)}："
                            f"{payload.get('title', operation.get('knowledge_id', '未命名'))}"
                    ):
                        st.write("操作类型：", action_names.get(action, action))
                        st.write("知识标题：", payload.get("title", "无"))
                        st.write("知识内容：", payload.get("content", "无"))
                        st.write("创建时间：", operation.get("created_at", "未知"))

                        col_confirm, col_reject = st.columns(2)

                        with col_confirm:
                            if st.button(
                                    "确认执行",
                                    key=f"confirm_{operation_id}",
                                    disabled=not operation_id,
                            ):
                                confirm_resp = requests.post(
                                    f"{API_BASE_URL}/api/knowledge/operations/{operation_id}/confirm",
                                    timeout=120,
                                )
                                if confirm_resp.status_code == 200:
                                    st.success("知识库操作执行成功！")
                                    st.rerun()
                                else:
                                    st.error(f"执行失败: {confirm_resp.status_code} {confirm_resp.text}")

                        with col_reject:
                            if st.button(
                                    "拒绝",
                                    key=f"reject_{operation_id}",
                                    disabled=not operation_id,
                            ):
                                reject_resp = requests.post(
                                    f"{API_BASE_URL}/api/knowledge/operations/{operation_id}/reject",
                                    timeout=30,
                                )
                                if reject_resp.status_code == 200:
                                    st.warning("已拒绝该操作，不写入知识库。")
                                    st.rerun()
                                else:
                                    st.error(f"拒绝失败: {reject_resp.status_code} {reject_resp.text}")
            else:
                st.caption("目前没有待确认的知识库操作。")

        else:
            st.error(f"读取待确认操作失败：{pending_resp.status_code}")

    except Exception as e:
        st.error(f"获取待确认操作时发生错误：{e}")

    st.divider()



# 聊天输入框
if question := st.chat_input('请输入你想问的问题...'):   # :=（海象运算符）如果回车消息就存起来，然后执行下面的代码

    # 1、展示用户问题
    st.session_state.messages.append({
        "role": "user",
        "content": question,
        "image_urls": image_urls
    })
    with st.chat_message("user"):
        st.markdown(question)
        # 循环展示所有上传的图片
        for url in image_urls:
            # 把 data:image/xxx;base64,xxx 解码显示
            img_base64_data = url.split(",") [1]
            st.image(base64.b64decode(img_base64_data), width=200)


    # 2. 调用后端流式接口
    with st.chat_message("assistant"):

        response_placeholder = st.empty()
        full_response = ""

        url = f"{API_BASE_URL}/api/chat/ask"
        data = {
            "question": question,
            "image_urls": image_urls
        }


        try:
            # 使用无代理 session，防止被本地科学上网软件截断流
            session = requests.Session()
            session.trust_env = False

            with session.post(url, json=data, stream=True, timeout=(5, 120)) as r:
                if r.status_code != 200:
                    st.error(f"请求失败: {r.status_code} - {r.text}")
                else:
                    # 渲染节流参数
                    last_render_time = time.perf_counter()
                    last_render_length = 0
                    render_interval = 0.05  # 最多每 50ms 刷新一次
                    render_char_interval = 8  # 累积 8 个字符也可以刷新

                    for line in r.iter_lines():
                        if not line:
                            continue

                        decoded_line = line.decode('utf-8')
                        if not decoded_line.startswith("data: "):
                            continue

                        raw = decoded_line[6:]

                        if raw == "[DONE]":
                            break

                        if raw.startswith("[ERROR]"):
                            try:
                                err_data = json.loads(raw[7:])
                                st.error(f"后端错误：{err_data.get('error', raw)}")
                            except Exception:
                                st.error(raw)
                            break

                        # 解析 JSON
                        try:
                            data = json.loads(raw)

                            if 'error' in data:
                                content = "\n\n[后端开小差了，请查看后台日志]"
                                print(f"后台真实报错: {data['error']}")
                            else:
                                content = data.get("content", "")

                        except json.JSONDecodeError:
                            content = raw.replace("\\n", "\n")

                        full_response += content

                        # 节流刷新：达到时间间隔或字符数量才更新页面
                        now = time.perf_counter()

                        if (
                                now - last_render_time >= render_interval
                                or len(full_response) - last_render_length >= render_char_interval
                        ):
                            response_placeholder.markdown(full_response + " ▌")
                            last_render_time = now
                            last_render_length = len(full_response)

                    # 最终渲染，确保最后几个字符不会丢失
                    response_placeholder.markdown(full_response)

                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": full_response
                    })

        except Exception as e:
            st.error(f"连接后端失败: {e}")
            print(f"\n[UI ERROR] {e}\n")

        st.session_state.uploader_key += 1
        st.rerun()  # 强制页面瞬间刷新，清空左侧图片框
