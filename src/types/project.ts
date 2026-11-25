export type CreationMode = "highlights" | "generate";
export type WorkspaceView = "home" | "projects" | CreationMode;
export type ProjectStatus = "Example" | "Draft" | "Generating" | "Completed";

export type Project = {
  id: string;
  title: string;
  kind: CreationMode;
  status: ProjectStatus;
  progress?: number;
  artwork: "mountains" | "studio" | "desert";
  duration: string;
  detail: string;
  source?: string;
  prompt?: string;
  createdAt?: string;
  videoUrl?: string;
  posterUrl?: string;
};

