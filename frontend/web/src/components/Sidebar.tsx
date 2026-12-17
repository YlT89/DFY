import { useCallback, useEffect, useState } from "react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { Button, Tag, Tooltip, Typography } from "antd";
import { SyncOutlined } from "@ant-design/icons";
import {
  confirmOperation,
  fetchPendingOperations,
  rejectOperation,
} from "../api/knowledge";
import type { KnowledgeOperation } from "../types";

interface SidebarProps {
  width: number;
  collapsed: boolean;
  onToggle: () => void;
  onResize: (width: number) => void;
}

const actionMeta: Record<string, { label: string; color: string }> = {
  add: { label: "新增", color: "green" },
  update: { label: "修改", color: "orange" },
  delete: { label: "删除", color: "red" },
};

export default function Sidebar({
  width,
  collapsed,
  onToggle,
  onResize,
}: SidebarProps) {
  const [operations, setOperations] = useState<KnowledgeOperation[]>([]);
  const [loading, setLoading] = useState(false);
  const [actingId, setActingId] = useState<string | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(async (silent = false) => {
    if (!silent) {
      setLoading(true);
      setError("");
    }

    try {
      const ops = await fetchPendingOperations(20);
      setOperations(ops);
    } catch (err) {
      if (!silent) {
        setError(`读取待确认操作失败：${String(err)}`);
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(true), 30000);
    return () => window.clearInterval(timer);
  }, [load]);

  const handleAction = async (id: string, type: "confirm" | "reject") => {
    setActingId(id);
    setError("");
    try {
      if (type === "confirm") await confirmOperation(id);
      else await rejectOperation(id);
      await load(true);
    } catch (err) {
      setError(`${type === "confirm" ? "确认" : "拒绝"}失败：${String(err)}`);
    } finally {
      setActingId(null);
    }
  };

  const actualWidth = collapsed ? 0 : width;

  const startResize = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (collapsed) return;
    e.preventDefault();

    const startX = e.clientX;
    const startWidth = width;

    const onMove = (ev: PointerEvent) => {
      const next = Math.max(
        240,
        Math.min(520, startWidth + ev.clientX - startX),
      );
      onResize(next);
    };

    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  return (
    <>
      <aside
        style={{
          position: "relative",
          width: actualWidth,
          height: "100%",
          flexShrink: 0,
          background: "#f9fafb",
          borderRight: collapsed ? "none" : "1px solid #e5e7eb",
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          transition: "width 0.2s ease",
          userSelect: "none",
        }}
      >
        {!collapsed && (
          <>
            <div
              style={{
                padding: "14px 44px 10px 16px",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
              }}
            >
              <span style={{ color: "#1f2328", fontWeight: 600, fontSize: 14 }}>
                知识库确认
              </span>
              <Tooltip title="刷新">
                <Button
                  size="small"
                  type="text"
                  icon={<SyncOutlined spin={loading} />}
                  onClick={() => void load()}
                  style={{ color: "#57606a" }}
                />
              </Tooltip>
            </div>

            {error && (
              <div
                style={{
                  margin: "0 12px 8px",
                  padding: "8px 10px",
                  borderRadius: 8,
                  background: "#fff1f0",
                  color: "#cf222e",
                  fontSize: 12,
                  lineHeight: 1.5,
                }}
              >
                {error}
              </div>
            )}

            <div
              style={{
                flex: 1,
                minHeight: 0,
                overflowY: "auto",
                padding: "0 12px 16px",
              }}
            >
              {operations.length === 0 ? (
                <div
                  style={{
                    color: "#9ca3af",
                    fontSize: 13,
                    textAlign: "center",
                    padding: "32px 8px",
                  }}
                >
                  {loading ? "加载中..." : "暂无待确认知识操作"}
                </div>
              ) : (
                operations.map((op) => {
                  const meta = actionMeta[op.action] || {
                    label: op.action || "未知",
                    color: "default",
                  };
                  const title =
                    op.payload?.title || op.knowledge_id || "未命名";
                  const content = op.payload?.content || "";

                  return (
                    <div
                      key={op.operation_id}
                      style={{
                        background: "#ffffff",
                        border: "1px solid #e5e7eb",
                        borderRadius: 10,
                        padding: 10,
                        marginBottom: 10,
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          marginBottom: 6,
                        }}
                      >
                        <Tag color={meta.color} style={{ margin: 0 }}>
                          {meta.label}
                        </Tag>
                        <span style={{ color: "#9ca3af", fontSize: 11 }}>
                          {op.created_at
                            ? new Date(op.created_at).toLocaleString()
                            : ""}
                        </span>
                      </div>

                      <Typography.Text
                        strong
                        style={{ color: "#1f2328", fontSize: 13 }}
                      >
                        {title}
                      </Typography.Text>

                      {content && (
                        <div
                          style={{
                            color: "#57606a",
                            fontSize: 12,
                            lineHeight: 1.6,
                            marginTop: 6,
                            maxHeight: 96,
                            overflow: "hidden",
                          }}
                        >
                          {content}
                        </div>
                      )}

                      {op.payload?.reason && (
                        <div
                          style={{
                            color: "#9ca3af",
                            fontSize: 11,
                            marginTop: 6,
                          }}
                        >
                          原因：{op.payload.reason}
                        </div>
                      )}

                      <div style={{ display: "flex", gap: 8, marginTop: 10 }}>
                        <Button
                          size="small"
                          type="primary"
                          disabled={actingId === op.operation_id}
                          loading={actingId === op.operation_id}
                          onClick={() =>
                            void handleAction(op.operation_id, "confirm")
                          }
                        >
                          确认
                        </Button>
                        <Button
                          size="small"
                          danger
                          disabled={actingId === op.operation_id}
                          onClick={() =>
                            void handleAction(op.operation_id, "reject")
                          }
                        >
                          拒绝
                        </Button>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            <div
              onPointerDown={startResize}
              style={{
                position: "absolute",
                top: 0,
                right: 0,
                width: 6,
                height: "100%",
                cursor: "col-resize",
                zIndex: 5,
              }}
            />
          </>
        )}
      </aside>

      <button
        onClick={onToggle}
        title={collapsed ? "展开侧边栏" : "收起侧边栏"}
        style={{
          position: "fixed",
          top: 14,
          left: collapsed ? 12 : width - 38,
          zIndex: 100,
          width: 28,
          height: 28,
          borderRadius: 6,
          border: "1px solid #d1d5db",
          background: "#ffffff",
          color: "#57606a",
          cursor: "pointer",
          transition: "left 0.2s ease",
        }}
      >
        {collapsed ? "»" : "«"}
      </button>
    </>
  );
}
