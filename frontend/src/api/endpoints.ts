import { buildUrl, http, request } from './client';
import type {
  AdminHealth,
  AdminSettings,
  AiUsage,
  DeriveIn,
  ExportFormat,
  ExportIn,
  ExportOut,
  GenerateIn,
  GeneratePreview,
  Image,
  ImagePatch,
  Job,
  JobAccepted,
  JobCreate,
  JobStatus,
  Me,
  Member,
  MemberIn,
  RuntimeSettingsPatch,
  StorageUsage,
  Transcript,
  TranscriptPatch,
  TranscriptSummary,
  User,
  UserCreate,
  UserPatch,
  Video,
  VideoListParams,
  VideoPage,
  VideoPatch,
} from './types';

export const authApi = {
  login: (login_id: string, password: string) =>
    request<Me>('POST', '/auth/login', { body: { login_id, password }, ignoreUnauthorized: true }),
  logout: () => http.post<void>('/auth/logout'),
  me: () => request<Me>('GET', '/auth/me', { ignoreUnauthorized: true }),
};

export const videoApi = {
  list: (params: VideoListParams) => http.get<VideoPage>('/videos', { ...params }),
  get: (id: string) => http.get<Video>(`/videos/${id}`),
  patch: (id: string, body: VideoPatch) => http.patch<Video>(`/videos/${id}`, body),
  remove: (id: string) => http.delete<JobAccepted>(`/videos/${id}`),
  members: (id: string) => http.get<Member[]>(`/videos/${id}/members`),
  setMembers: (id: string, members: MemberIn[]) => http.put<Member[]>(`/videos/${id}/members`, members),
  streamUrl: (id: string) => buildUrl(`/videos/${id}/stream`),
  thumbnailUrl: (id: string) => buildUrl(`/videos/${id}/thumbnail`),
  downloadUrl: (id: string) => buildUrl(`/videos/${id}/download`),
};

export const jobApi = {
  listForVideo: (videoId: string) => http.get<Job[]>(`/videos/${videoId}/jobs`),
  create: (videoId: string, body: JobCreate) => http.post<JobAccepted>(`/videos/${videoId}/jobs`, body),
  get: (id: string) => http.get<Job>(`/jobs/${id}`),
  cancel: (id: string) => http.post<Job>(`/jobs/${id}/cancel`),
  retry: (id: string, acknowledgeDuplicateCharge: boolean) =>
    http.post<JobAccepted>(
      `/jobs/${id}/retry`,
      acknowledgeDuplicateCharge ? { acknowledge_possible_duplicate_charge: true } : {},
    ),
};

export const transcriptApi = {
  list: (videoId: string) => http.get<TranscriptSummary[]>(`/videos/${videoId}/transcripts`),
  get: (id: string) => http.get<Transcript>(`/transcripts/${id}`),
  patch: (id: string, body: TranscriptPatch) => http.patch<Transcript>(`/transcripts/${id}`, body),
  remove: (id: string) => http.delete<JobAccepted>(`/transcripts/${id}`),
  exportUrl: (id: string, format: ExportFormat) => buildUrl(`/transcripts/${id}/export`, { format }),
};

export const imageApi = {
  list: (videoId: string) => http.get<Image[]>(`/videos/${videoId}/images`),
  extract: (videoId: string, timestamp_ms: number) =>
    http.post<JobAccepted>(`/videos/${videoId}/images/extract`, { timestamp_ms }),
  preview: (videoId: string, count: number) =>
    http.get<GeneratePreview>(`/videos/${videoId}/images/generate/preview`, { count }),
  generate: (videoId: string, body: GenerateIn) =>
    http.post<JobAccepted>(`/videos/${videoId}/images/generate`, body),
  patch: (id: string, body: ImagePatch) => http.patch<Image>(`/images/${id}`, body),
  remove: (id: string) => http.delete<JobAccepted>(`/images/${id}`),
  derive: (id: string, body: DeriveIn) => http.post<Image>(`/images/${id}/derive`, body),
  inlineUrl: (id: string) => buildUrl(`/images/${id}/download`, { inline: true }),
  downloadUrl: (id: string) => buildUrl(`/images/${id}/download`),
};

export const exportApi = {
  list: (videoId: string) => http.get<ExportOut[]>(`/videos/${videoId}/exports`),
  create: (videoId: string, body: ExportIn) => http.post<JobAccepted>(`/videos/${videoId}/exports`, body),
  downloadUrl: (exportId: string) => buildUrl(`/exports/${exportId}/download`),
};

export const userApi = {
  directory: () => http.get<User[]>('/users'),
};

export const adminApi = {
  users: () => http.get<User[]>('/admin/users'),
  createUser: (body: UserCreate) => http.post<User>('/admin/users', body),
  patchUser: (id: string, body: UserPatch) => http.patch<User>(`/admin/users/${id}`, body),
  storage: () => http.get<StorageUsage>('/admin/storage'),
  usage: () => http.get<AiUsage>('/admin/usage'),
  settings: () => http.get<AdminSettings>('/admin/settings'),
  patchSettings: (body: RuntimeSettingsPatch) => http.patch<AdminSettings>('/admin/settings', body),
  jobs: (status: JobStatus | '') => http.get<Job[]>('/admin/jobs', { status, limit: 200 }),
  health: () => http.get<AdminHealth>('/admin/health'),
};
