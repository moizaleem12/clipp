import { getApiBaseUrl } from "@/src/lib/api-client";
import type {
  BackendAspectRatio,
  BackendContentStyle,
  BackendProject,
  CreateProjectRequest,
} from "@/src/types/api";
import type { CreationMode, Project, ProjectStatus } from "@/src/types/project";

export type ComposerProjectSubmission = {
  title: string;
  kind: CreationMode;
  sourceUrl?: string;
  rightsConfirmed?: boolean;
  ratio: BackendAspectRatio;
  mood: BackendContentStyle;
  prompt?: string;
};

const ARTWORK_OPTIONS: ReadonlyArray<Project["artwork"]> = [
  "mountains",
  "studio",
  "desert",
];

const ACTIVE_JOB_STATUSES = new Set([
  "queued",
  "validating",
  "downloading",
  "probing",
  "preparing",
]);

function selectArtwork(project: BackendProject): Project["artwork"] {
  if (project.kind === "highlights") {
    return "studio";
  }
  let hash = 0;
  for (let i = 0; i < project.id.length; i += 1) {
    hash = (hash * 31 + project.id.charCodeAt(i)) >>> 0;
  }
  return ARTWORK_OPTIONS[hash % ARTWORK_OPTIONS.length];
}

function resolveApiUrl(pathOrUrl: string | null): string | undefined {
  if (!pathOrUrl) return undefined;
  if (/^https?:\/\//i.test(pathOrUrl)) return pathOrUrl;
  const normalizedPath = pathOrUrl.startsWith("/") ? pathOrUrl : `/${pathOrUrl}`;
  return `${getApiBaseUrl()}${normalizedPath}`;
}

function formatDurationSeconds(totalSeconds: number): string {
  const rounded = Math.max(0, Math.round(totalSeconds));
  const hours = Math.floor(rounded / 3600);
  const minutes = Math.floor((rounded % 3600) / 60);
  const seconds = rounded % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
  }
  return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

function formatCreatedAt(isoTimestamp: string): string {
  const parsed = new Date(isoTimestamp);
  if (Number.isNaN(parsed.getTime())) {
    return "Just now";
  }
  const diffSeconds = Math.max(0, Math.floor((Date.now() - parsed.getTime()) / 1000));
  if (diffSeconds < 60) return "Just now";
  const diffMinutes = Math.floor(diffSeconds / 60);
  if (diffMinutes < 60) return `${diffMinutes}m ago`;
  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  return parsed.toLocaleDateString();
}

function mapStatus(project: BackendProject): ProjectStatus {
  if (project.kind === "highlights") {
    if (project.job_status === "ready" || project.status === "ready") {
      return "Ready";
    }
    if (project.job_status === "failed" || project.status === "failed") {
      return "Failed";
    }
    if (project.job_status && ACTIVE_JOB_STATUSES.has(project.job_status)) {
      return "Preparing";
    }
  }
  return "Draft";
}

export function isProjectIngestionActive(project: Project): boolean {
  return (
    project.kind === "highlights" &&
    Boolean(project.jobStatus && ACTIVE_JOB_STATUSES.has(project.jobStatus))
  );
}

export function toCreateProjectRequest(
  submission: ComposerProjectSubmission,
): CreateProjectRequest {
  const trimmedPrompt = submission.prompt?.trim();
  const trimmedUrl = submission.sourceUrl?.trim();

  return {
    title: submission.title.trim(),
    kind: submission.kind,
    source_url: trimmedUrl && /^https?:\/\/\S+$/i.test(trimmedUrl) ? trimmedUrl : null,
    rights_confirmed:
      submission.kind === "highlights" ? Boolean(submission.rightsConfirmed) : false,
    clip_count: 5,
    clip_duration_seconds: 30,
    aspect_ratio: submission.ratio,
    content_style: submission.mood,
    prompt: trimmedPrompt ? trimmedPrompt : null,
  };
}

export function mapBackendProjectToUi(project: BackendProject): Project {
  const uiStatus = mapStatus(project);

  let duration = "Draft";
  if (project.media_metadata?.duration_seconds) {
    duration = formatDurationSeconds(project.media_metadata.duration_seconds);
  } else if (uiStatus === "Preparing") {
    duration = `${project.progress}%`;
  } else if (uiStatus === "Failed") {
    duration = "Failed";
  }

  let detail =
    project.kind === "highlights"
      ? `${project.content_style} moments · ${project.aspect_ratio}`
      : `Prompt · ${project.aspect_ratio}`;

  if (project.kind === "highlights") {
    if (uiStatus === "Ready" && project.media_metadata) {
      detail = `${project.media_metadata.height}p source · ${project.content_style} · ${project.aspect_ratio}`;
    } else if (uiStatus === "Preparing") {
      detail = project.job_stage
        ? `${project.job_stage} (${project.progress}%)`
        : `Preparing video (${project.progress}%)`;
    } else if (uiStatus === "Failed") {
      detail = project.error_message || "Video ingestion failed.";
    }
  }

  return {
    id: project.id,
    title: project.title,
    kind: project.kind,
    status: uiStatus,
    progress: project.progress,
    jobStatus: project.job_status,
    jobStage: project.job_stage,
    errorMessage: project.error_message,
    mediaMetadata: project.media_metadata,
    artwork: selectArtwork(project),
    duration,
    detail,
    source: project.source_url ?? undefined,
    rightsConfirmed: project.rights_confirmed,
    prompt: project.prompt ?? undefined,
    createdAt: formatCreatedAt(project.created_at),
    posterUrl: resolveApiUrl(project.poster_url),
    videoUrl: resolveApiUrl(project.source_video_url),
  };
}
