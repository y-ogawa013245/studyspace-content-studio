import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import { jobApi } from '../../api/endpoints';
import { keys } from '../../api/keys';
import type { Job } from '../../api/types';
import { isActiveJob } from '../../lib/labels';

const POLL_MS = 3000;

/**
 * Job history of one video. Polls every 3 s only while a job is WAITING / RUNNING / CANCEL_REQUESTED and
 * stops when none is. When a job leaves the active set, everything it may have produced is refetched.
 */
export function useVideoJobs(videoId: string, onFinished?: (job: Job) => void) {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: keys.jobs(videoId),
    queryFn: () => jobApi.listForVideo(videoId),
    refetchInterval: (q) => (q.state.data?.some((job) => isActiveJob(job.status)) ? POLL_MS : false),
  });

  const seen = useRef<Map<string, string> | null>(null);
  const callback = useRef(onFinished);
  useEffect(() => {
    callback.current = onFinished;
  }, [onFinished]);

  const jobs = query.data;
  useEffect(() => {
    if (!jobs) return;
    const previous = seen.current;
    const finished = previous
      ? jobs.filter((job) => {
          if (isActiveJob(job.status)) return false;
          const before = previous.get(job.id);
          // Either we watched it run, or it started and ended between two polls.
          return before === undefined || isActiveJob(before);
        })
      : [];
    seen.current = new Map(jobs.map((job) => [job.id, job.status]));
    if (finished.length === 0) return;
    void queryClient.invalidateQueries({ queryKey: keys.video(videoId) });
    void queryClient.invalidateQueries({ queryKey: keys.transcripts(videoId) });
    void queryClient.invalidateQueries({ queryKey: keys.images(videoId) });
    void queryClient.invalidateQueries({ queryKey: keys.exports(videoId) });
    void queryClient.invalidateQueries({ queryKey: ['images', 'preview', videoId] });
    for (const job of finished) callback.current?.(job);
  }, [jobs, queryClient, videoId]);

  return {
    jobs: jobs ?? [],
    isLoading: query.isLoading,
    error: query.error,
    hasActive: (jobs ?? []).some((job) => isActiveJob(job.status)),
    refresh: () => queryClient.invalidateQueries({ queryKey: keys.jobs(videoId) }),
  };
}
