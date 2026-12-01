import type {
  BackendAspectRatio,
  BackendContentStyle,
  BackendJobStatus,
  MediaMetadata,
} from "./api";

export type CreationMode = "highlights" | "generate";
export type WorkspaceView = "home" | "projects" | CreationMode;
export type ProjectStatus =
  | "Example"
  | "Draft"
  | "Generating"
  | "Preparing"
  | "Ready"
  | "Completed"
  | "Failed";

export type Project = {
  id: string;
  title: string;
  kind: CreationMode;
  status: ProjectStatus;
  progress?: number;
  jobStatus?: BackendJobStatus | null;
  jobStage?: string | null;
  errorMessage?: string | null;
  mediaMetadata?: MediaMetadata | null;
  artwork: "mountains" | "studio" | "desert";
  duration: string;
  detail: string;
  source?: string;
  rightsConfirmed?: boolean;
  prompt?: string;
  aspectRatio?: BackendAspectRatio;
  contentStyle?: BackendContentStyle;
  createdAt?: string;
  videoUrl?: string;
  posterUrl?: string;
};

