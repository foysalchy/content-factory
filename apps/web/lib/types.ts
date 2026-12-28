export type Role = "owner" | "editor" | "reviewer" | "viewer";
export type JobStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed"
  | "cancelled"
  | "needs_review";

export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

export interface Me {
  user_id: string;
  email: string;
  name: string;
  role: Role;
  organization: string;
  is_platform_admin: boolean;
}

export interface Member {
  user_id: string;
  email: string;
  name: string;
  role: Role;
}

export type Ownership = "owned" | "licensed" | "permission_granted" | "public_domain";

export interface Rights {
  ownership_status: Ownership;
  license_type: string;
  permission_details: string;
  commercial_use: boolean;
  publishing_allowed: boolean;
  territories: string[];
  expires_at: string | null;
  evidence_asset_id: string | null;
  confirmed_at: string;
}

export interface RightsState {
  rights: Rights | null;
  scope: "project" | "season" | "source" | null;
  can_process: boolean;
  can_publish: boolean;
  problem: string | null;
}

export interface Project {
  id: string;
  name: string;
  kind: "movie" | "anime";
  description: string;
  source_language: string | null;
  target_language: string;
  status: "active" | "archived";
  created_at: string;
}

export interface ProjectSummary extends Project {
  video_count: number;
  total_bytes: number;
  rights_ok: boolean;
}

export interface Season {
  id: string;
  number: number;
  title: string;
  rights: RightsState;
}

export interface Source {
  id: string;
  project_id: string;
  season_id: string | null;
  episode_no: number | null;
  title: string;
  status: "processing" | "ready" | "failed";
  duration_ms: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  language: string | null;
  bytes: number;
  filename: string;
  poster_url: string | null;
  created_at: string;
}

export interface LibraryItem extends Source {
  project_name: string;
  project_kind: "movie" | "anime";
  season_number: number | null;
}

export interface Track {
  index: number;
  codec: string | null;
  language: string | null;
  title: string | null;
  channels: number | null;
}

export interface SourceDetail extends LibraryItem {
  media_info: {
    container?: string;
    video_codec?: string;
    audio?: Track[];
    subtitles?: Track[];
  };
  sha256: string | null;
  rights: RightsState;
}

export interface ProjectDetail extends Project {
  rights: RightsState;
  seasons: Season[];
  sources: Source[];
}

export interface Upload {
  id: string;
  project_id: string;
  season_id: string | null;
  episode_no: number | null;
  title: string;
  filename: string;
  bytes: number;
  part_bytes: number;
  part_count: number;
  status: "uploading" | "completed" | "aborted";
  source_id: string | null;
}

export interface UploadState extends Upload {
  parts: { part_no: number; sha256: string | null }[];
}

export interface Job {
  id: string;
  run_id: string;
  project_id: string;
  source_id: string | null;
  worker_type: string;
  queue: string;
  model_used: string | null;
  status: JobStatus;
  progress: number;
  retry_count: number;
  max_retries: number;
  estimated_cost_usd: string;
  error_code: string | null;
  error_message: string | null;
  worker_name: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface JobListItem extends Job {
  project_name: string;
  source_title: string | null;
}

export interface JobDetail extends JobListItem {
  result: Record<string, unknown> | null;
  attempts: {
    attempt_no: number;
    worker_name: string;
    outcome: string | null;
    error_code: string | null;
    error_log: string | null;
    duration_ms: number | null;
    created_at: string;
  }[];
}

export interface Run {
  id: string;
  pipeline_key: string;
  status: JobStatus;
  created_at: string;
  jobs: Job[];
}

export interface Workers {
  queues: {
    name: string;
    paused: boolean;
    pending: number;
    processing: number;
    workers_online: number;
  }[];
  workers: {
    name: string;
    queues: string[];
    concurrency: number;
    started_at: string;
    last_seen_at: string;
    online: boolean;
    running_jobs: number;
  }[];
}

export interface Dashboard {
  projects: number;
  videos: number;
  video_bytes: number;
  jobs: Partial<Record<JobStatus, number>>;
  workers_online: number;
  disk: { free_bytes: number; total_bytes: number; low: boolean } | null;
  projects_without_rights: number;
  unfinished_uploads: number;
}
