"use client";
import { useEffect, useRef, useState } from "react";
import { VideoPreview } from "./video-preview";
import { Icon } from "@/src/components/ui/icon";
import { Button } from "@/src/components/ui/button";
import type { Project } from "@/src/types/project";
import type { PreviewOrigin } from "@/src/components/generate/studio-video-card";

type Props = { project: Project; origin?: PreviewOrigin; onClose: () => void; onReuse: (project: Project) => void };

export function VideoDetailDialog({ project, origin, onClose, onReuse }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const closing = useRef(false);
  const originTransform = useRef("scale(.96)");
  const [copyStatus, setCopyStatus] = useState("");

  useEffect(() => {
    const element = dialog.current;
    if (!element) return;
    const previousFocus = document.activeElement as HTMLElement | null;
    element.showModal();
    const rect = element.getBoundingClientRect();
    if (origin) {
      const dx = origin.x + origin.width / 2 - rect.x - rect.width / 2;
      const dy = origin.y + origin.height / 2 - rect.y - rect.height / 2;
      originTransform.current = `translate(${dx}px, ${dy}px) scale(${Math.max(.3, origin.width / rect.width)})`;
    }
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      element.animate([{ transform: originTransform.current, opacity: .1 }, { transform: "none", opacity: 1 }], { duration: 300, easing: "cubic-bezier(.22,1,.36,1)" });
    }
    return () => { element.close(); previousFocus?.focus({ preventScroll: true }); };
  }, [origin]);

  async function close() {
    if (closing.current) return;
    closing.current = true;
    if (dialog.current && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      await dialog.current.animate([{ transform: "none", opacity: 1 }, { transform: originTransform.current, opacity: 0 }], { duration: 180, easing: "ease-in", fill: "forwards" }).finished.catch(() => {});
    }
    onClose();
  }

  async function copyPrompt() {
    try { await navigator.clipboard.writeText(project.prompt || ""); setCopyStatus("Prompt copied"); }
    catch { setCopyStatus("Copy unavailable. Select the prompt text to copy it."); }
  }

  return (
    <dialog ref={dialog} className="video-detail-dialog" aria-labelledby="video-detail-title" onCancel={event => { event.preventDefault(); void close(); }} onClick={event => { if (event.target === event.currentTarget) void close(); }}>
      <div className="video-detail-layout">
        <section className="video-detail-stage" aria-label="Video player"><VideoPreview project={project} expanded /></section>
        <aside className="video-detail-panel">
          <header><span className="video-detail-eyebrow">{project.videoUrl ? "VIDEO" : "PROJECT PREVIEW"}</span><button className="icon-button" aria-label="Close video" onClick={() => void close()}><Icon name="close" /></button></header>
          <h2 id="video-detail-title">{project.title}</h2>
          <div className="video-detail-tags"><span>{project.detail}</span>{project.videoUrl && <span>{project.duration}</span>}</div>
          <div className="video-prompt-heading"><h3>Prompt</h3><button className="text-button" onClick={copyPrompt} disabled={!project.prompt}>Copy</button></div>
          <p className="video-full-prompt">{project.prompt || "No prompt attached to this video."}</p>
          {project.source && <div className="video-source"><h3>Source</h3><p>{project.source}</p></div>}
          <p className="copy-status" role="status">{copyStatus}</p>
          <div className="video-detail-actions">
            <Button disabled={!project.prompt} onClick={() => onReuse(project)}><Icon name="refresh" size={17} /> Reuse prompt</Button>
            {project.videoUrl && <a className="button button--secondary" href={project.videoUrl} download={project.source || `${project.title}.mp4`}>Download video</a>}
          </div>
          {!project.videoUrl && <p className="video-detail-note">This project has preview artwork only. Import a video to try playback; AI generation is not connected yet.</p>}
        </aside>
      </div>
    </dialog>
  );
}

