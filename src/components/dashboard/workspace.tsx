"use client";
import { useEffect, useState } from "react";
import { Sidebar } from "@/src/components/sidebar/sidebar";
import { Topbar } from "@/src/components/layout/topbar";
import { PromptComposer } from "@/src/components/composer/prompt-composer";
import { ProjectLibrary } from "@/src/components/projects/project-library";
import { GenerateStudio } from "@/src/components/generate/generate-studio";
import { Dialog } from "@/src/components/ui/dialog";
import { Icon } from "@/src/components/ui/icon";
import { exampleProjects } from "@/src/lib/projects";
import type { CreationMode, Project, WorkspaceView } from "@/src/types/project";

export function Workspace() {
  const [view, setView] = useState<WorkspaceView>("home");
  const [mode, setMode] = useState<CreationMode>("generate");
  const [dark, setDark] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [projects, setProjects] = useState<Project[]>(exampleProjects);
  const [selected, setSelected] = useState<Project | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const hasGenerating = projects.some(p => p.status === "Generating");
    if (!hasGenerating) return;

    const timer = setInterval(() => {
      setProjects(current =>
        current.map(p => {
          if (p.status !== "Generating") return p;
          const currentProgress = p.progress ?? 10;
          const nextProgress = currentProgress + Math.floor(Math.random() * 8) + 6;
          if (nextProgress >= 100) {
            return {
              ...p,
              status: "Completed",
              progress: 100,
              duration: "0:10",
              createdAt: "Just now",
            };
          }
          return {
            ...p,
            progress: nextProgress,
          };
        })
      );
    }, 1100);

    return () => clearInterval(timer);
  }, [projects]);

  function navigate(next: WorkspaceView) {
    setView(next);
    if (next === "highlights" || next === "generate") setMode(next);
    setExpanded(false);
  }

  function saveProject(project: Project) {
    setProjects(current => [project, ...current]);
    if (project.status === "Generating" || project.kind === "generate") {
      setView("generate");
      setNotice("Video generation started! Progress is tracking in your studio.");
    } else {
      setView("projects");
      setNotice("Draft created. Ready in your projects.");
    }
  }

  function handleStudioGenerate(project: Project) {
    setProjects(current => [project, ...current]);
    setNotice("Generating new video scene…");
  }

  return (
    <div className={`app-shell ${dark ? "dark" : ""} ${expanded ? "nav-expanded" : ""}`}>
      <a className="skip-link" href="#main">Skip to content</a>
      <Sidebar view={view} expanded={expanded} onToggle={() => setExpanded(!expanded)} onNavigate={navigate} onHelp={() => setHelpOpen(true)} />
      <div className="workspace-main">
        <Topbar dark={dark} onToggleTheme={() => setDark(!dark)} />
        <main id="main" className={view === "generate" ? "generate-page-wrap" : (view === "projects" ? "projects-page" : "prompt-home")}>
          {view === "generate" ? (
            <GenerateStudio
              projects={projects}
              onOpen={setSelected}
              onGenerate={handleStudioGenerate}
              mode={mode}
              onModeChange={setMode}
            />
          ) : view === "projects" ? (
            <ProjectLibrary projects={projects} view="projects" onOpen={setSelected} onViewAll={() => setView("projects")} />
          ) : (
            <section className="creation-stage" aria-labelledby="home-title">
              <div className="composer-heading"><p>cliploom<span>.</span></p><h1 id="home-title">What will you create?</h1></div>
              <PromptComposer mode={mode} onModeChange={setMode} onSave={saveProject} />
            </section>
          )}
        </main>
      </div>
      {selected && (
        <Dialog title={selected.title} onClose={() => setSelected(null)}>
          <div className="project-detail-art" style={{ backgroundImage: `url(/art/${selected.artwork}.svg)` }} />
          <div className="detail-body">
            <span className={`status-badge ${selected.status.toLowerCase()}`}>{selected.status}</span>
            <p>{selected.detail}</p>
            {selected.source && <p className="source-text"><strong>Source:</strong> {selected.source}</p>}
            {selected.prompt && <blockquote>{selected.prompt}</blockquote>}
            <p className="form-note">
              {selected.status === "Generating"
                ? `Currently rendering: ${selected.progress ?? 0}% completed.`
                : selected.status === "Example"
                ? "An illustrative sample project. No generated video is attached."
                : "Saved for this session. AI processing and uploads are preview-mode."}
            </p>
          </div>
        </Dialog>
      )}
      {helpOpen && (
        <Dialog title="From idea to video" onClose={() => setHelpOpen(false)}>
          <div className="help-content">
            <h3>One place to start</h3>
            <p>Paste a video link or use + to add a video. Choose AI highlights to find moments, or switch to Video generation and describe a new scene.</p>
            <h3>Generate studio</h3>
            <p>Click Generate in the sidebar to view active and completed video generations, with the prompt composer anchored at the bottom.</p>
          </div>
        </Dialog>
      )}
      {notice && <div className="toast" role="status"><Icon name="check" size={18} />{notice}<button className="icon-button" aria-label="Dismiss notification" onClick={() => setNotice("")}><Icon name="close" size={17} /></button></div>}
    </div>
  );
}
