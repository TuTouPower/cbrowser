import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  newIdempotencyKey,
  type ApiClient,
} from "../../shared/api/client";
import type { ProfileDeletionOperation } from "../../shared/api/types";
import { deletionKeys, invalidateProfileLists } from "./useProfilesQuery";

const STORAGE_KEY = "cbrowser.deletion_sessions.v1";
const TIMEOUT_MS = 150_000;

export type DeletionSessionState =
  | "submitting"
  | "accepted"
  | "rejected"
  | "unknown";

export interface DeletionSession {
  key: string;
  targets: Array<{ id: string; name: string }>;
  state: DeletionSessionState;
  batchId: string | null;
  error: string | null;
  acceptedAt: number | null;
}

export interface DeletionView {
  session: DeletionSession;
  operations: ProfileDeletionOperation[];
  timedOut: boolean;
  queryError: boolean;
}

function loadSessions(): DeletionSession[] {
  try {
    const raw = window.sessionStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is DeletionSession =>
        typeof item === "object" &&
        item !== null &&
        typeof (item as DeletionSession).key === "string" &&
        Array.isArray((item as DeletionSession).targets),
    );
  } catch {
    return [];
  }
}

function saveSessions(sessions: DeletionSession[]): void {
  try {
    window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(sessions));
  } catch {
    // Private mode or a full quota: progress stays in memory for this tab.
  }
}

function isTerminal(operation: ProfileDeletionOperation): boolean {
  return operation.stage === "done" || operation.stage === "failed";
}

/** t111: deletion progress is owned by a set of durable sessions rather
 * than one batch id in the page. Each session keeps the frozen confirm
 * targets and the idempotency key, so a lost HTTP receipt can be
 * recovered by repeating the same submission. */
export function useDeletionSessions(
  client: ApiClient,
  onNotice: (message: string) => void,
) {
  const queryClient = useQueryClient();
  const [sessions, setSessions] = useState<DeletionSession[]>(loadSessions);
  const [, setClock] = useState(0);
  const notified = useRef(new Set<string>());

  useEffect(() => saveSessions(sessions), [sessions]);
  useEffect(() => {
    const timer = window.setInterval(() => setClock((value) => value + 1), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const update = useCallback(
    (key: string, patch: Partial<DeletionSession>) => {
      setSessions((current) =>
        current.map((session) =>
          session.key === key ? { ...session, ...patch } : session,
        ),
      );
    },
    [],
  );

  const submitMutation = useMutation({
    mutationFn: ({
      ids,
      key,
    }: {
      ids: string[];
      key: string;
    }) => client.profiles.createDeletions(ids, key),
    onSuccess: (data, variables) =>
      update(variables.key, {
        state: "accepted",
        batchId: data.batch_id,
        acceptedAt: Date.now(),
        error: null,
      }),
    onError: (error, variables) => {
      const explicitlyRejected =
        error instanceof ApiError && error.status >= 400 && error.status < 500;
      update(variables.key, {
        state: explicitlyRejected ? "rejected" : "unknown",
        error: error.message,
      });
    },
  });

  const submit = useCallback(
    (targets: Array<{ id: string; name: string }>) => {
      const key = newIdempotencyKey();
      setSessions((current) => [
        ...current,
        {
          key,
          targets,
          state: "submitting",
          batchId: null,
          error: null,
          acceptedAt: Date.now(),
        },
      ]);
      submitMutation.mutate({ ids: targets.map((target) => target.id), key });
    },
    [submitMutation],
  );

  const recover = useCallback(
    (session: DeletionSession) => {
      submitMutation.mutate({
        ids: session.targets.map((target) => target.id),
        key: session.key,
      });
    },
    [submitMutation],
  );

  const recoveredOnMount = useRef(false);
  useEffect(() => {
    if (recoveredOnMount.current) return;
    recoveredOnMount.current = true;
    for (const session of loadSessions()) {
      if (session.state === "submitting" || session.state === "unknown") {
        recover(session);
      }
    }
  }, [recover]);

  const watched = useMemo(
    () => sessions.filter((session) => session.batchId !== null),
    [sessions],
  );
  const results = useQueries({
    queries: watched.map((session) => ({
      queryKey: deletionKeys.batch(session.batchId!),
      queryFn: () => client.profiles.getDeletionBatch(session.batchId!),
      enabled: true,
      refetchInterval: (query: { state: { data?: unknown } }) => {
        const data = query.state.data as
          | { operations?: ProfileDeletionOperation[] }
          | undefined;
    const operations = data?.operations ?? [];
        if (operations.length > 0 && operations.every(isTerminal)) return false;
        const timedOut =
          session.acceptedAt !== null &&
          Date.now() - session.acceptedAt > TIMEOUT_MS;
        return timedOut ? 5000 : 1000;
      },
    })),
  });

  const views: DeletionView[] = watched.map((session, index) => {
    const data = results[index]?.data as
      | { operations?: ProfileDeletionOperation[] }
      | undefined;
    const operations = data?.operations ?? [];
    const timedOut =
      session.acceptedAt !== null &&
      Date.now() - session.acceptedAt > TIMEOUT_MS &&
      operations.some((operation) => !isTerminal(operation));
    return {
      session,
      operations,
      timedOut,
      queryError: results[index]?.isError === true,
    };
  });

  useEffect(() => {
      for (const view of views) {
        if (view.queryError) {
          continue;
        }
        if (!notified.current.has(view.session.key)) {
          const done = view.operations.find(
            (operation) => operation.stage === "done",
          );
          if (done) {
            notified.current.add(view.session.key);
            invalidateProfileLists(queryClient);
            queryClient.invalidateQueries({ queryKey: deletionKeys.all });
            onNotice(done.profile_name);
          }
        }
        // t0368: 批次全部 done 即终结并移除会话（含持久化），不再常驻
        // 状态条或跨刷新恢复（t111 AC-0010「已终结批次不恢复」）。
        // 含 failed 的终态保留会话以提供独立重试/关闭出口。
        if (
          view.operations.length > 0 &&
          view.operations.every((operation) => operation.stage === "done")
        ) {
          const key = view.session.key;
          setSessions((current) =>
            current.some((session) => session.key === key)
              ? current.filter((session) => session.key !== key)
              : current,
          );
        }
      }
  }, [views, queryClient, onNotice]);

  const operationByProfile = useMemo(() => {
    const map = new Map<
      string,
      { operation: ProfileDeletionOperation; session: DeletionSession }
    >();
    for (const view of views) {
      for (const operation of view.operations) {
        if (!map.has(operation.profile_id)) {
          map.set(operation.profile_id, {
            operation,
            session: view.session,
          });
        }
      }
    }
    return map;
  }, [views]);

  const retryMutation = useMutation({
    mutationFn: (operationId: string) =>
      client.profiles.retryDeletion(operationId),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: deletionKeys.all }),
  });

  const refresh = useCallback(
    (key: string) => {
      const session = sessions.find((item) => item.key === key);
      if (!session) return;
      if (session.batchId !== null) {
        queryClient.invalidateQueries({
          queryKey: deletionKeys.batch(session.batchId),
        });
      } else {
        recover(session);
      }
    },
    [sessions, queryClient, recover],
  );

  const dismiss = useCallback((key: string) => {
    setSessions((current) => current.filter((session) => session.key !== key));
  }, []);

  return {
    sessions,
    views,
    operationByProfile,
    submit,
    refresh,
    dismiss,
    retry: retryMutation.mutate,
    isRetrying: retryMutation.isPending,
  };
}

export type DeletionSessions = ReturnType<typeof useDeletionSessions>;
