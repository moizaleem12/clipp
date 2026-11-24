import Image from "next/image";
import { Icon } from "@/src/components/ui/icon";
import type { Project } from "@/src/types/project";
export function ProjectCard({
  project,
  onOpen,
}: {
  project: Project;
  onOpen: (project: Project) => void;
}) {
  return (
    <button className="project-card" onClick={() => onOpen(project)}>
      <div className="project-thumbnail">
        <Image
          src={`/art/${project.artwork}.svg`}
          alt=""
          fill
          sizes="(max-width: 700px) 100vw, (max-width: 1100px) 50vw, 33vw"
        />
        <span className="project-type">
          <Icon
            name={project.kind === "generate" ? "sparkle" : "scissors"}
            size={13}
          />
          {project.kind === "generate" ? "AI video" : "Highlights"}
        </span>
        <span className="thumbnail-play">
          <Icon name="play" size={21} />
        </span>
        <span className="project-duration">{project.duration}</span>
      </div>
      <div className="project-info">
        <h3>{project.title}</h3>
        <p>{project.detail}</p>
        <div className="project-footer">
          <span
            className={`status-badge ${project.status === "Draft" ? "draft" : ""}`}
          >
            {project.status}
          </span>
          <span>
            {project.status === "Draft" ? "Just now" : "Sample project"}
          </span>
        </div>
      </div>
    </button>
  );
}
