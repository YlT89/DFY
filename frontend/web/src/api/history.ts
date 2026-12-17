import { API_BASE_URL } from "./knowledge";
import type { ChatMessage } from "../types";

export async function fetchHistoricalMessages(
  limit = 333,
): Promise<ChatMessage[]> {
  const res = await fetch(
    `${API_BASE_URL}/api/history/historical?limit=${limit}`,
  );
  if (!res.ok) throw new Error(`HTTP ${res.status}`);

  const payload = await res.json();

  let rawList: unknown = payload;

  if (payload && typeof payload === "object" && !Array.isArray(payload)) {
    const obj = payload as Record<string, unknown>;
    rawList = obj.data ?? obj.messages ?? obj.history ?? [];
    if (rawList && typeof rawList === "object" && !Array.isArray(rawList)) {
      const nested = rawList as Record<string, unknown>;
      rawList = nested.messages ?? nested.items ?? [];
    }
  }

  if (!Array.isArray(rawList)) return [];

  const sorted = [...rawList].sort((a: any, b: any) => {
    if (a?.create_time && b?.create_time) {
      return (
        new Date(a.create_time).getTime() - new Date(b.create_time).getTime()
      );
    }
    if (typeof a?.id === "number" && typeof b?.id === "number") {
      return a.id - b.id;
    }
    return 0;
  });

  const result: ChatMessage[] = [];

  for (const item of sorted as any[]) {
    const role = item?.role ?? item?.role_type ?? item?.type;
    if (role !== "user" && role !== "assistant") continue;

    const content = String(item?.content ?? item?.message ?? "");

    let images: string[] = [];
    if (Array.isArray(item?.images)) {
      images = item.images.filter((x: unknown) => typeof x === "string");
    } else if (Array.isArray(item?.image_urls)) {
      images = item.image_urls.filter((x: unknown) => typeof x === "string");
    } else if (typeof item?.image_url === "string" && item.image_url) {
      images = [item.image_url];
    }

    if (!content && images.length === 0) continue;

    result.push({ role, content, images });
  }

  return result;
}
