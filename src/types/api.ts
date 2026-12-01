export type BackendProjectKind = "highlights" | "generate";
export type BackendAspectRatio = "9:16" | "16:9" | "1:1";
export type BackendContentStyle =
  | "Auto"
  | "Funny"
  | "Exciting"
  | "Insights"
  | "Reactions";
export type BackendProjectStatus =
  | "draft"
  | "pending"
  | "processing"
  | "ready"
  | "failed";
export type BackendJobStatus =
  | "queued"
  | "validating"
  | "downloading"
  | "probing"
  | "preparing"
  | "ready"
  | "failed";

export type MediaMetadata = {
  duration_seconds: number;
  width: number;
  height: number;
  fps: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  has_audio: boolean;
  filesize_bytes: number;
  format_name: string | null;
};

export type CreateProjectRequest = {
  title: string;
  kind: BackendProjectKind;
  source_url?: string | null;
  rights_confirmed?: boolean;
  clip_count?: number;
  clip_duration_seconds?: number;
  aspect_ratio?: BackendAspectRatio;
  content_style?: BackendContentStyle;
  prompt?: string | null;
};

export type BackendProject = {
  id: string;
  title: string;
  kind: BackendProjectKind;
  source_url: string | null;
  rights_confirmed: boolean;
  clip_count: number;
  clip_duration_seconds: number;
  aspect_ratio: BackendAspectRatio;
  content_style: BackendContentStyle;
  prompt: string | null;
  status: BackendProjectStatus;
  job_status: BackendJobStatus | null;
  job_stage: string | null;
  progress: number;
  error_code: string | null;
  error_message: string | null;
  media_metadata: MediaMetadata | null;
  poster_url: string | null;
  source_video_url: string | null;
  created_at: string;
};

export type CreateProjectResponse = {
  project: BackendProject;
  message: string;
};

export type ListProjectsResponse = {
  projects: BackendProject[];
  total: number;
};

export type HealthResponse = {
  status: string;
  service: string;
  version: string;
  environment: string;
  timestamp: string;
};

export type BackendErrorDetail = {
  loc?: Array<string | number>;
  msg?: string;
  type?: string;
};

export type BackendErrorResponse = {
  error?: {
    code?: string;
    message?: string;
    details?: BackendErrorDetail[];
  };
};
