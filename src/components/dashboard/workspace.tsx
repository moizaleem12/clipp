"use client";
import { useEffect, useRef, useState } from "react";
import { Sidebar } from "@/src/components/sidebar/sidebar";

import { PromptComposer } from "@/src/components/composer/prompt-composer";
import { ProjectLibrary } from "@/src/components/projects/project-library";
import { GenerateStudio } from "@/src/components/generate/generate-studio";
import { VideoDetailDialog } from "@/src/components/media/video-detail-dialog";
import type { PreviewOrigin } from "@/src/components/generate/studio-video-card";
import { Dialog } from "@/src/components/ui/dialog";
import { Icon } from "@/src/components/ui/icon";
import { ApiClientError, checkHealth, createProject, listProjects } from "@/src/lib/api-client";
import {
  isProjectIngestionActive,
  mapBackendProjectToUi,
  toCreateProjectRequest,
} from "@/src/lib/project-mapper";
import type { CreationMode, Project, WorkspaceView } from "@/src/types/project";

export function Workspace() {
  const [view, setView] = useState<WorkspaceView>("home");
  const [mode, setMode] = useState<CreationMode>("generate");
  const [dark, setDark] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const [isLoadingProjects, setIsLoadingProjects] = useState(true);
  const [selected, setSelected] = useState<Project | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [notice, setNotice] = useState("");
  const [previewOrigin, setPreviewOrigin] = useState<PreviewOrigin>();
  const [promptRequest, setPromptRequest] = useState({ text: "", key: 0 });
  const creatingRef = useRef(false);

  useEffect(() => {
    let active = true;

    async function loadInitialData() {
      setIsLoadingProjects(true);
      try {
        const [health, response] = await Promise.all([
          checkHealth(),
          listProjects(),
        ]);
        if (!active) return;

        if (health.status !== "ok") {
          setNotice("Backend API reported a non-healthy status.");
        }
        const mapped = response.projects.map(mapBackendProjectToUi);
        setProjects(mapped);
      } catch (err) {
        if (!active) return;
        setNotice(
          err instanceof ApiClientError
            ? err.message
            : "Could not load projects from the backend API.",
        );
      } finally {
        if (active) {
          setIsLoadingProjects(false);
        }
      }
    }

    void loadInitialData();
    return () => {
      active = false;
    };
  }, []);

  const hasActiveIngestion = projects.some(isProjectIngestionActive);
  const projectsRef = useRef(projects);
  useEffect(() => {
    projectsRef.current = projects;
  }, [projects]);

  useEffect(() => {
    if (!hasActiveIngestion) return;
    let cancelled = false;
    let timerId: ReturnType<typeof setTimeout> | undefined;

    async function pollProjects() {
      try {
        const previousById = new Map(projectsRef.current.map(p => [p.id, p]));
        const response = await listProjects();
        if (cancelled) return;
        const mapped = response.projects.map(mapBackendProjectToUi);
        setProjects(mapped);
        setSelected(current =>
          current ? (mapped.find(p => p.id === current.id) ?? current) : null,
        );

        for (const nextProject of mapped) {
          const prev = previousById.get(nextProject.id);
          if (prev && isProjectIngestionActive(prev) && !isProjectIngestionActive(nextProject)) {
            if (nextProject.status === "Ready") {
              setNotice(`Source video ready for playback: ${nextProject.title}`);
            } else if (nextProject.status === "Failed") {
              setNotice(nextProject.errorMessage || `Ingestion failed for ${nextProject.title}`);
            }
          }
        }
      } catch {
        // Keep polling quietly on transient poll failures while a job is active.
      } finally {
        if (!cancelled) {
          timerId = setTimeout(() => {
            void pollProjects();
          }, 1500);
        }
      }
    }

    timerId = setTimeout(() => {
      void pollProjects();
    }, 1500);

    return () => {
      cancelled = true;
      if (timerId !== undefined) clearTimeout(timerId);
    };
  }, [hasActiveIngestion]);

  function openProject(project: Project, origin?: PreviewOrigin) {
    setPreviewOrigin(origin);
    setSelected(project);
  }

  function reusePrompt(project: Project) {
    setSelected(null);
    setMode(project.kind);
    setView("generate");
    setPromptRequest(current => ({ text: project.prompt || "", key: current.key + 1 }));
    setNotice("Prompt loaded. Adjust it in the composer.");
  }

  function importVideo() {
    setNotice("Local video uploads are not supported yet. Paste a video URL or create a draft instead.");
  }

  function navigate(next: WorkspaceView) {
    setView(next);
    if (next === "highlights" || next === "generate") setMode(next);
    setExpanded(false);
  }

  async function persistProject(draft: Project, nextView?: WorkspaceView): Promise<void> {
    if (creatingRef.current) {
      throw new Error("A project submission is already in progress.");
    }
    creatingRef.current = true;

    try {
      const requestPayload = toCreateProjectRequest({
        title: draft.title,
        kind: draft.kind,
        sourceUrl: draft.source,
        rightsConfirmed: draft.rightsConfirmed,
        ratio: draft.aspectRatio ?? "9:16",
        mood: draft.contentStyle ?? "Auto",
        prompt: draft.prompt,
      });
      const response = await createProject(requestPayload);
      const created = mapBackendProjectToUi(response.project);
      setProjects(current => [created, ...current]);
      if (nextView) {
        setView(nextView);
      }
      setNotice(
        response.project.job_status === "queued"
          ? "Project saved and queued for source video download."
          : "Draft created and saved to backend.",
      );
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? err.message
          : "Failed to create project in the backend API.";
      setNotice(message);
      throw err instanceof Error ? err : new Error(message);
    } finally {
      creatingRef.current = false;
    }
  }

  async function saveProject(project: Project) {
    await persistProject(
      project,
      project.kind === "generate" ? "generate" : "projects",
    );
  }

  async function handleStudioGenerate(project: Project) {
    await persistProject(project);
  }

  return (
    <div className={`app-shell ${dark ? "dark" : ""} ${expanded ? "nav-expanded" : ""}`}>
      <a className="skip-link" href="#main">Skip to content</a>
      <Sidebar view={view} expanded={expanded} onToggle={() => setExpanded(!expanded)} onNavigate={navigate} onHelp={() => setHelpOpen(true)} dark={dark} onToggleTheme={() => setDark(current => !current)} />
      <div className="workspace-main">

        <main id="main" aria-busy={isLoadingProjects} className={view === "generate" ? "generate-page-wrap" : (view === "projects" ? "projects-page" : "prompt-home")}>
          {view === "generate" ? (
            <GenerateStudio
              projects={projects}
              onOpen={openProject}
              onGenerate={handleStudioGenerate}
              onImport={importVideo}
              onReuse={reusePrompt}
              promptRequest={promptRequest}
              mode={mode}
              onModeChange={setMode}
            />
          ) : view === "projects" ? (
            <ProjectLibrary projects={projects} view="projects" onOpen={openProject} onViewAll={() => setView("projects")} />
          ) : (
            <section className="creation-stage" aria-labelledby="home-title">
              <div className="composer-heading"><p>cliploom<span>.</span></p><h1 id="home-title">What will you create?</h1></div>
              <PromptComposer mode={mode} onModeChange={setMode} onSave={saveProject} />
            </section>
          )}
        </main>
      </div>
      {selected && <VideoDetailDialog project={selected} origin={previewOrigin} onClose={() => setSelected(null)} onReuse={reusePrompt} />}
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


