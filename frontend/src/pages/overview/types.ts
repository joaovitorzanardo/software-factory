import type { IssueExpandedData, QuestionData } from "../../api/types";

export type NeedsYouItem = QuestionData & {
  identifier: string;
  issue_id: string;
  title: string | null;
  stage: string | null;
  waiting_since: string | null;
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
