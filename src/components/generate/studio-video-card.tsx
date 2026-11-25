import { useRef, useState } from "react";
import { VideoPreview } from "@/src/components/media/video-preview";
import { Icon } from "@/src/components/ui/icon";
import type { Project } from "@/src/types/project";

export type PreviewOrigin = { x: number; y: number; width: number; height: number };
type Props = { project: Project; onOpen: (project: Project, origin?: PreviewOrigin) => void; onReuse: (project: Project) => void };

export function StudioVideoCard({ project, onOpen, onReuse }: Props) {
  const [active, setActive] = useState(false);
  const openButton = useRef<HTMLButtonElement>(null);
  return (
    <article className={`studio-video-card interactive-video-card ${active ? "is-active" : ""}`}
      onPointerEnter={event => { if (event.pointerType !== "touch") setActive(true); }}
      onPointerLeave={() => setActive(false)}
      onFocus={() => setActive(true)}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget as Node)) setActive(false); }}>
      <button ref={openButton} type="button" className="video-card-open" aria-label={`Open ${project.title}`} onClick={() => {
        const rect = openButton.current?.getBoundingClientRect();
        setActive(false);
        onOpen(project, rect ? { x: rect.x, y: rect.y, width: rect.width, height: rect.height } : undefined);
      }}>
        <VideoPreview project={project} active={active} />
        {project.status === "Generating" && <span className="card-demo-status">Demo preview · {project.progress ?? 0}%</span>}
        <span className="card-duration">{project.videoUrl ? project.duration : "Preview"}</span>
      </button>
      <div className="card-prompt-reveal">
        <p title={project.prompt || project.title}>{project.prompt || project.title}</p>
        <button className="icon-button" type="button" disabled={!project.prompt} aria-label={`Reuse prompt for ${project.title}`} title="Reuse prompt" onClick={() => onReuse(project)}><Icon name="refresh" size={17} /></button>
      </div>
      <div className="video-card-caption"><h4>{project.title}</h4></div>
    </article>
  );
}

