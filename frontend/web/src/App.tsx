import { useEffect, useRef, useState } from "react";
import type { ClipboardEvent as ReactClipboardEvent } from "react";
import { Button, Input, Tooltip } from "antd";
import { PictureOutlined } from "@ant-design/icons";
import Sidebar from "./components/Sidebar";
import Mascot from "./components/Mascot";
import MessageContent from "./components/MessageContent";
import { API_BASE_URL } from "./api/knowledge";
import { fetchHistoricalMessages } from "./api/history";
import { fileToCompressedDataUrl } from "./utils/image";
import type { ChatMessage } from "./types";
import aiAvatar from "./assets/avatar.png";

export default function App() {
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [images, setImages] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState(320);

  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  // 历史回填：不要用 historyLoadedRef，兼容 StrictMode 二次挂载
  useEffect(() => {
    let alive = true;

    fetchHistoricalMessages(333)
      .then((list) => {
        if (!alive) return;
        if (list.length > 0) setMessages(list);
      })
      .catch((err) => {
        console.warn("历史消息加载失败:", err);
      });

    return () => {
      alive = false;
    };
  }, []);

  const stop = () => {
    abortRef.current?.abort();
  };

  const clearInput = () => {
    setQuestion("");
    setImages([]);
  };

  const handleFiles = async (files: File[] | FileList) => {
    const list = Array.from(files).filter((f) => f.type.startsWith("image/"));
    if (!list.length) return;

    const urls = await Promise.all(
      list.map((file) => fileToCompressedDataUrl(file)),
    );
    setImages((prev) => [...prev, ...urls]);
  };

  const handlePaste = (e: ReactClipboardEvent<HTMLTextAreaElement>) => {
    const files = Array.from(e.clipboardData.files).filter((f) =>
      f.type.startsWith("image/"),
    );

    if (files.length > 0) {
      e.preventDefault();
      void handleFiles(files);
    }
  };

  const send = async () => {
    const q = question.trim();
    if ((!q && images.length === 0) || loading) return;

    const currentImages = [...images];
    setQuestion("");
    setImages([]);
    setLoading(true);

    setMessages((prev) => [
      ...prev,
      { role: "user", content: q, images: currentImages },
      { role: "assistant", content: "" },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const resp = await fetch(`${API_BASE_URL}/api/chat/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question: q, image_urls: currentImages }),
        signal: controller.signal,
      });

      if (!resp.ok || !resp.body) {
        throw new Error(`HTTP ${resp.status}`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() || "";

        for (const line of lines) {
          const trimmed = line.trim();
          if (!trimmed.startsWith("data:")) continue;

          const raw = trimmed.slice(5).trim();
          if (!raw || raw === "[DONE]") continue;

          let text = "";
          try {
            const parsed = JSON.parse(raw);
            if (typeof parsed?.content === "string") {
              text = parsed.content;
            }
          } catch {
            text = raw;
          }

          if (!text) continue;

          setMessages((prev) => {
            const copy = [...prev];
            const last = copy[copy.length - 1];
            if (!last) return prev;

            copy[copy.length - 1] = {
              ...last,
              content: last.content + text,
            };
            return copy;
          });
        }
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }

      setMessages((prev) => {
        const copy = [...prev];
        const last = copy[copy.length - 1];
        if (!last) return prev;

        copy[copy.length - 1] = {
          ...last,
          content: `请求失败：${String(err)}`,
        };
        return copy;
      });
    } finally {
      abortRef.current = null;
      setLoading(false);
    }
  };

  const hasInput = question.trim().length > 0 || images.length > 0;

  return (
    <div
      style={{
        display: "flex",
        width: "100vw",
        height: "100vh",
        background: "#ffffff",
        color: "#1f2328",
        overflow: "hidden",
      }}
    >
      <Sidebar
        width={sidebarWidth}
        collapsed={collapsed}
        onToggle={() => setCollapsed((v) => !v)}
        onResize={setSidebarWidth}
      />

      <main
        style={{
          flex: 1,
          minWidth: 0,
          height: "100%",
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          background: "#ffffff",
        }}
      >
        <div
          ref={scrollRef}
          style={{
            flex: 1,
            minHeight: 0,
            minWidth: 0,
            overflowY: "auto",
            overflowX: "hidden",
          }}
        >
          <div
            style={{
              width: "100%",
              minWidth: 0,
              maxWidth: 860,
              margin: "0 auto",
              padding: "24px 20px 12px",
            }}
          >
            {messages.map((msg, idx) =>
              msg.role === "user" ? (
                <div
                  key={idx}
                  style={{
                    display: "flex",
                    justifyContent: "flex-end",
                    marginBottom: 24,
                  }}
                >
                  <div
                    style={{
                      maxWidth: "78%",
                      background: "#eff6ff",
                      border: "1px solid #dbeafe",
                      borderRadius: 16,
                      padding: "10px 14px",
                      color: "#1f2328",
                    }}
                  >
                    {msg.images && msg.images.length > 0 && (
                      <div
                        style={{
                          display: "flex",
                          gap: 8,
                          flexWrap: "wrap",
                          marginBottom: msg.content ? 8 : 0,
                        }}
                      >
                        {msg.images.map((src, i) => (
                          <img
                            key={i}
                            src={src}
                            alt="uploaded"
                            style={{
                              width: 120,
                              height: 120,
                              objectFit: "cover",
                              borderRadius: 10,
                              border: "1px solid #bfdbfe",
                            }}
                          />
                        ))}
                      </div>
                    )}

                    <div
                      style={{
                        whiteSpace: "pre-wrap",
                        lineHeight: 1.7,
                        wordBreak: "break-word",
                        overflowWrap: "anywhere",
                      }}
                    >
                      {msg.content}
                    </div>
                  </div>
                </div>
              ) : (
                <div
                  key={idx}
                  style={{
                    display: "flex",
                    alignItems: "flex-start",
                    gap: 12,
                    marginBottom: 28,
                  }}
                >
                  <div
                    style={{
                      width: 48,
                      height: 48,
                      borderRadius: 10,
                      overflow: "hidden",
                      flexShrink: 0,
                      marginTop: 0,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                    }}
                  >
                    <img
                      src={aiAvatar}
                      alt="AI"
                      style={{
                        width: 56,
                        height: 56,
                        objectFit: "contain",
                        transform: "scale(1.2)",
                      }}
                    />
                  </div>

                  <div style={{ flex: 1, minWidth: 0 }}>
                    {loading && !msg.content ? (
                      <Mascot />
                    ) : (
                      <>
                        <MessageContent content={msg.content} />
                        {loading &&
                          idx === messages.length - 1 &&
                          msg.content && (
                            <span
                              style={{
                                display: "inline-block",
                                width: 6,
                                height: 16,
                                background: "#4d6bfe",
                                marginLeft: 2,
                                verticalAlign: -2,
                                animation: "blink 1s steps(2) infinite",
                              }}
                            />
                          )}
                      </>
                    )}
                  </div>
                </div>
              ),
            )}
          </div>
        </div>

        <div style={{ flexShrink: 0, padding: "0 20px 20px" }}>
          <div
            style={{
              maxWidth: 860,
              margin: "0 auto",
              paddingLeft: 52, // 40 头像 + 12 间距，和 AI 内容框左边缘对齐
              boxSizing: "border-box",
            }}
          >
            <div
              style={{
                background: "#ffffff",
                border: "1px solid #d9dee7",
                borderRadius: 20,
                padding: "10px 12px 8px",
                display: "flex",
                flexDirection: "column",
                gap: 8,
                boxShadow: "0 2px 12px rgba(15, 23, 42, 0.06)",
              }}
            >
              {images.length > 0 && (
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {images.map((src, idx) => (
                    <div key={idx} style={{ position: "relative" }}>
                      <img
                        src={src}
                        alt="preview"
                        style={{
                          width: 64,
                          height: 64,
                          objectFit: "cover",
                          borderRadius: 8,
                          border: "1px solid #d9dee7",
                        }}
                      />
                      <button
                        type="button"
                        onClick={() =>
                          setImages((prev) => prev.filter((_, i) => i !== idx))
                        }
                        style={{
                          position: "absolute",
                          top: -6,
                          right: -6,
                          width: 18,
                          height: 18,
                          borderRadius: "50%",
                          border: "none",
                          background: "#e5484d",
                          color: "#fff",
                          cursor: "pointer",
                          lineHeight: "18px",
                        }}
                      >
                        ×
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <Input.TextArea
                className="chat-textarea"
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="输入你想问的问题..."
                autoSize={{ minRows: 1, maxRows: 6 }}
                variant="borderless"
                onPressEnter={(e) => {
                  if (!e.shiftKey) {
                    e.preventDefault();
                    void send();
                  }
                }}
                onPaste={handlePaste}
                style={{
                  background: "transparent",
                  color: "#1f2328",
                  caretColor: "#1f2328",
                  fontSize: 15,
                  padding: 0,
                  resize: "none",
                  border: "none",
                  outline: "none",
                  boxShadow: "none",
                }}
              />

              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                }}
              >
                <div>
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="image/*"
                    multiple
                    style={{ display: "none" }}
                    onChange={(e) => {
                      if (e.target.files) {
                        void handleFiles(e.target.files);
                        e.target.value = "";
                      }
                    }}
                  />
                  <Tooltip title="上传图片">
                    <Button
                      type="text"
                      icon={<PictureOutlined />}
                      onClick={() => fileInputRef.current?.click()}
                      style={{ color: "#57606a" }}
                    />
                  </Tooltip>
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {loading ? (
                    <Button
                      type="primary"
                      icon={<span style={{ fontSize: 12 }}>■</span>}
                      onClick={stop}
                    >
                      停止
                    </Button>
                  ) : hasInput ? (
                    <>
                      <Button onClick={clearInput}>取消</Button>
                      <Button type="primary" onClick={() => void send()}>
                        发送
                      </Button>
                    </>
                  ) : (
                    <Button type="primary" disabled>
                      发送
                    </Button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}
