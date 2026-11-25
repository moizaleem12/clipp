"use client";
import { useEffect, useRef, useState } from "react";
import type { Project } from "@/src/types/project";
import { Icon } from "@/src/components/ui/icon";

type Props = { project: Project; active?: boolean; expanded?: boolean };

export function VideoPreview({ project, active = false, expanded = false }: Props) {
  const video = useRef<HTMLVideoElement>(null);
  const [progress, setProgress] = useState(0);
  const [failed, setFailed] = useState(false);
  const poster = project.posterUrl || `/art/${project.artwork}.svg`;

  useEffect(() => {
    const player = video.current;
    if (!player || !project.videoUrl) return;
    let cancelled = false;
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if ((active && !reducedMotion) || expanded) {
      player.play().then(() => { if (cancelled) player.pause(); }).catch(() => {});
    } else {
      player.pause();
      if (player.readyState > 0) player.currentTime = 0;
    }
    return () => { cancelled = true; player.pause(); };
  }, [active, expanded, project.videoUrl]);

  return (
    <div className={`media-preview ${expanded ? "is-expanded" : ""}`}>
      <div className="media-backdrop" style={{ backgroundImage: `url(${poster})` }} />
      {project.videoUrl && !failed ? (
        <video ref={video} src={project.videoUrl} poster={project.posterUrl} muted playsInline loop={!expanded} controls={expanded} preload="metadata" aria-label={project.title}
          onError={() => setFailed(true)}
          onTimeUpdate={event => { const player = event.currentTarget; setProgress(player.duration ? player.currentTime / player.duration : 0); }} />
      ) : (
        <>
          {/* Local poster and blob previews must not pass through image optimization. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={poster} alt={project.title} />
          <span className="media-placeholder">{failed ? "This video cannot be played" : "Preview artwork · No video yet"}</span>
        </>
      )}
      {!expanded && project.videoUrl && !failed && (
        <>
          <span className="media-play-hint"><Icon name="play" size={17} /></span>
          <div className="media-progress" aria-hidden="true"><span style={{ transform: `scaleX(${progress})` }} /></div>
        </>
      )}
    </div>
  );
}
