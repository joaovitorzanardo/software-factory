import { apiSend } from "./client";

export type AnswerResult = { status: "posted" | "already_posted"; comment_id: string };
export type StopResult = { status: "paused" | "already_paused" };
export type ApproveMergeResult = { status: "posted" | "already_posted"; comment_id: string; sha: string };

const base = (ref: string) => `/api/executions/${encodeURIComponent(ref)}`;

export async function postAnswer(ref: string, text: string): Promise<AnswerResult> {
  return (await apiSend<AnswerResult>("POST", `${base(ref)}/answer`, { text })) as AnswerResult;
}

export async function postStop(ref: string): Promise<StopResult> {
  return (await apiSend<StopResult>("POST", `${base(ref)}/stop`)) as StopResult;
}

export async function postApproveMerge(ref: string, sha: string): Promise<ApproveMergeResult> {
  return (await apiSend<ApproveMergeResult>("POST", `${base(ref)}/approve-merge`, { sha })) as ApproveMergeResult;
}
