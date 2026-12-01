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
  const showRealPoster = Boolean(project.posterUrl);
  const showArtwork = !showRealPoster && project.kind === "generate";

  return (
    <button className="project-card" onClick={() => onOpen(project)}>
      <div className="project-thumbnail">
        {showRealPoster ? (
          // Backend-served extracted video frame from FFmpeg.
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={project.posterUrl}
            alt={project.title}
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "cover",
            }}
          />
        ) : showArtwork ? (
          <Image
            src={`/art/${project.artwork}.svg`}
            alt=""
            fill
            sizes="(max-width: 700px) 100vw, (max-width: 1100px) 50vw, 33vw"
          />
        ) : (
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "grid",
              placeItems: "center",
              padding: "16px",
              textAlign: "center",
              fontSize: "12px",
              color: "var(--muted-foreground)",
            }}
          >
            <span>
              {project.status === "Failed"
                ? "Ingestion failed"
                : project.jobStage || "Preparing source video…"}
            </span>
          </div>
        )}
        <span className="project-type">
          <Icon
            name={project.kind === "generate" ? "sparkle" : "scissors"}
            size={13}
          />
          {project.kind === "generate" ? "AI video" : "Highlights"}
        </span>
        {project.videoUrl && (
          <span className="thumbnail-play">
            <Icon name="play" size={21} />
          </span>
        )}
        <span className="project-duration">{project.duration}</span>
      </div>
      <div className="project-info">
        <h3>{project.title}</h3>
        <p>{project.detail}</p>
        <div className="project-footer">
          <span
            className={`status-badge ${project.status === "Draft" || project.status === "Failed" ? "draft" : ""}`}
          >
            {project.status}
          </span>
          <span>{project.createdAt || "Just now"}</span>
        </div>
      </div>
    </button>
  );
}
