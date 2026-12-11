import type { IssueExpandedData } from "../../api/types";

// Linha de /api/executions: o expanded_json comum mais os campos extras da pergunta.
export type ExecutionItem = IssueExpandedData & {
  question: (NonNullable<IssueExpandedData["question"]> & { comment_id: string | null; answerable: boolean }) | null;
};

export type ExecutionsResponse = {
  items: ExecutionItem[];
  total: number;
  page: number;
  page_size: number;
  options: { types: string[] };
  temporal_available: boolean;
  truncated: boolean;
};

export type ExecutionSort = "updated" | "cost";
