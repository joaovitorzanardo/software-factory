import type { IssueExpandedData } from "../../api/types";

// Linha de /api/executions: o expanded_json comum.
export type ExecutionItem = IssueExpandedData;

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
