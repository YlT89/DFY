export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  images?: string[];
}

export interface KnowledgeOperation {
  operation_id: string;
  action: "add" | "update" | "delete";
  knowledge_id?: string | null;
  payload: {
    title?: string;
    content?: string;
    source?: string;
    reason?: string;
    knowledge_type?: string;
    sources?: (string | number)[];
  };
  status?: string;
  created_at?: string;
}
