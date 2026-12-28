import type { VideoListParams } from './types';

/** TanStack Query keys, kept in one place so invalidation stays consistent. */
export const keys = {
  me: ['me'] as const,
  videos: (params?: VideoListParams) => (params ? (['videos', 'list', params] as const) : (['videos', 'list'] as const)),
  video: (id: string) => ['videos', 'detail', id] as const,
  members: (id: string) => ['videos', 'detail', id, 'members'] as const,
  jobs: (videoId: string) => ['jobs', 'video', videoId] as const,
  transcripts: (videoId: string) => ['transcripts', 'video', videoId] as const,
  transcript: (id: string) => ['transcripts', 'detail', id] as const,
  images: (videoId: string) => ['images', 'video', videoId] as const,
  preview: (videoId: string, count: number) => ['images', 'preview', videoId, count] as const,
  exports: (videoId: string) => ['exports', 'video', videoId] as const,
  users: ['users', 'directory'] as const,
  admin: {
    users: ['admin', 'users'] as const,
    storage: ['admin', 'storage'] as const,
    usage: ['admin', 'usage'] as const,
    settings: ['admin', 'settings'] as const,
    jobs: (status: string) => ['admin', 'jobs', status] as const,
    health: ['admin', 'health'] as const,
  },
};
