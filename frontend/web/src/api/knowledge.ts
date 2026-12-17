import type { KnowledgeOperation } from "../types";

export const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "";

export async function fetchPendingOperations(
  limit = 20,
): Promise<KnowledgeOperation[]> {
  const res = await fetch(
    `${API_BASE_URL}/api/knowledge/operations/pending?limit=${limit}`,
  );
  if (!res.ok) throw new Error(`HTTP ${res.status}`);

  const data = await res.json();
  if (data.status && data.status !== "success") {
    throw new Error(data.message || "查询失败");
  }

  let ops = data.operations ?? [];
  if (typeof ops === "string") ops = JSON.parse(ops);
  if (ops && typeof ops === "object" && !Array.isArray(ops)) {
    ops = ops.operations ?? [];
  }
  return Array.isArray(ops) ? ops : [];
}

export async function confirmOperation(id: string) {
  const res = await fetch(
    `${API_BASE_URL}/api/knowledge/operations/${id}/confirm`,
    { method: "POST" },
  );
  if (!res.ok) throw new Error((await res.text()) || `HTTP ${res.status}`);
  return res.json();
}

export async function rejectOperation(id: string) {
  const res = await fetch(
    `${API_BASE_URL}/api/knowledge/operations/${id}/reject`,
    { method: "POST" },
  );
  if (!res.ok) throw new Error((await res.text()) || `HTTP ${res.status}`);
  return res.json();
}
