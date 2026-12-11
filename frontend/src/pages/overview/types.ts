import type { IssueExpandedData } from "../../api/types";

export type NeedsYouItem = {
  identifier: string;
  issue_id: string;
  comment_id: string | null;
  title: string | null;
  stage: string | null;
  waiting_since: string | null;
  text: string | null;
  reason_text: string | null;
  expires_at: string | null;
  expires_soon: boolean;
  merge_approval: boolean;
  answerable: boolean;
};

type Pair<T> = { current: T; previous: T };

export type OverviewResponse = {
  needs_you: NeedsYouItem[];
  cards: {
    active_issues: Pair<number | null>;
    merges: Pair<number>;
    cost: Pair<{ cost_usd: number | null }>;
  };
  active: IssueExpandedData[];
  temporal_available: boolean;
};
