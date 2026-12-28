// Application-facing API types. Shapes come from the generated OpenAPI schema (`npm run gen:api`);
// the few endpoints the spec leaves untyped (admin dashboards) are written by hand from the backend.
import type { components } from './schema';

type S = components['schemas'];

export type Consent = 'UNKNOWN' | 'GRANTED' | 'DENIED';
export type Role = 'ADMIN' | 'EDITOR';
export type JobStatus = 'WAITING' | 'RUNNING' | 'COMPLETED' | 'FAILED' | 'CANCEL_REQUESTED' | 'CANCELLED';
export type Selection = 'CANDIDATE' | 'SELECTED' | 'REJECTED';
export type ImageKind = 'FRAME' | 'AI_GENERATED' | 'DERIVED';
export type Preset = 'wide_16_9' | 'ogp_1200x630' | 'square_1_1';
export type ExportFormat = 'txt' | 'md' | 'json' | 'srt';
export type ImageFormat = 'JPEG' | 'PNG' | 'WEBP';
export type Permission = 'VIEW' | 'EDIT';
export type ProcessingState = 'IDLE' | 'PROCESSING' | 'FAILED';

export type User = S['UserOut'];
export type Me = S['MeOut'];
export type ConsentFlags = S['ConsentFlags'];
export type Video = S['VideoOut'];
export type VideoPatch = S['VideoPatch'];
export type Member = S['MemberOut'];
export type MemberIn = S['MemberIn'];
export type Job = S['JobOut'];
export type JobAccepted = S['JobAccepted'];
export type Segment = S['SegmentOut'];
export type Section = S['SectionOut'];
export type SectionIn = Required<S['SectionIn']>;
export type SegmentPatch = S['SegmentPatch'];
export type TranscriptSummary = S['TranscriptSummary'];
export type Transcript = S['TranscriptOut'];
export type TranscriptPatch = S['TranscriptPatch'];
export type Image = S['ImageOut'];
export type ImagePatch = S['ImagePatch'];
export type GeneratePreview = S['GeneratePreview'];
export type GenerateIn = S['GenerateIn'];
export type DeriveIn = S['DeriveIn'];
export type ExportIn = S['ExportIn'];
export type ExportOut = S['ExportOut'];
export type UserCreate = S['UserCreate'];
export type UserPatch = S['UserPatch'];
export type RuntimeSettingsPatch = S['RuntimeSettingsPatch'];

// Fields with server-side defaults are optional on the wire.
export type JobCreate = Pick<S['JobCreate'], 'type'> & Partial<Omit<S['JobCreate'], 'type'>>;

export interface VideoPage {
  items: Video[];
  total: number;
  page: number;
  page_size: number;
}

export interface VideoListParams {
  q?: string;
  theme?: string;
  performer?: string;
  state?: ProcessingState | '';
  page?: number;
  page_size?: number;
}

// ---- admin (untyped in the OpenAPI document; see backend/app/api/admin.py) ----

export interface StorageUsage {
  video_count: number;
  video_bytes: number;
  image_count: number;
  image_bytes: number;
  projects_bytes_on_disk: number;
  tmp_bytes_on_disk: number;
  free_disk_bytes: number;
  max_storage_bytes: number | null;
  min_free_disk_bytes: number;
  max_upload_bytes: number;
  max_duration_seconds: number;
}

export interface UsageRecord {
  id: string;
  job_id: string | null;
  provider: string;
  operation: string;
  amount: number;
  unit: string;
  estimated_cost: number | null;
  actual_cost: number | null;
  currency: string;
  status: string;
  created_at: string;
}

export interface AiUsage {
  images_today: number;
  cost_this_month: number;
  daily_limit: number;
  monthly_budget: number;
  currency: string;
  records: UsageRecord[];
}

export interface RuntimeSettings {
  frame_interval_seconds: number;
  max_frame_candidates: number;
  ai_image_enabled: boolean;
  ai_image_daily_limit: number;
  ai_monthly_budget_limit: number;
  ai_image_unit_cost: number | null;
  ai_currency: string;
  ai_max_concurrent_jobs: number;
  glossary: string[];
  retention_days: number | null;
}

export interface AdminSettings {
  effective: RuntimeSettings;
  /** Read-only values owned by the environment. Secrets are only reported as configured / not configured. */
  environment: Record<string, string | number | boolean | null>;
}

export interface AdminHealth {
  jobs_last_24h: Record<string, number>;
  oldest_waiting_seconds: number;
  stale_running_jobs: number;
  last_worker_heartbeat: string | null;
  free_disk_bytes: number;
  disk_low: boolean;
}
