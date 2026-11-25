"use client";
import { useRef, useState } from "react";
import Image from "next/image";
import { Icon } from "@/src/components/ui/icon";
import { PromptComposer } from "@/src/components/composer/prompt-composer";
import { StudioVideoCard, type PreviewOrigin } from "./studio-video-card";
import type { CreationMode, Project } from "@/src/types/project";

type Props = {
  projects: Project[];
  onOpen: (project: Project, origin?: PreviewOrigin) => void;
  onReuse: (project: Project) => void;
  onImport: (file: File) => void;
  promptRequest: { text: string; key: number };
  onGenerate: (project: Project) => void;
  mode: CreationMode;
  onModeChange: (mode: CreationMode) => void;
};

export function GenerateStudio({
  projects,
  onOpen,
  onReuse,
  onImport,
  promptRequest,
  onGenerate,
  mode,
  onModeChange,
}: Props) {
  const importInput = useRef<HTMLInputElement>(null);
  const [importError, setImportError] = useState("");
  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [activeGroup, setActiveGroup] = useState("Default creation");
  const [groups, setGroups] = useState(["Default creation", "Social teasers", "Cinematic shots"]);

  const generateProjects = projects.filter(p => p.kind === "generate");

  function handleCreateNewGroup() {
    const name = `Creation ${groups.length + 1}`;
    setGroups(prev => [...prev, name]);
    setActiveGroup(name);
  }

  return (
    <div className="studio-container">
      {/* Secondary Left Sidebar: Groups / Creations */}
      <aside className={`studio-subsidebar ${sidebarOpen ? "open" : "collapsed"}`}>
        <div className="subsidebar-header">
          <div className="subsidebar-title">
            <span className="brand-dot" />
            <h3>Default creation</h3>
          </div>
          <button
            type="button"
            className="collapse-subsidebar-btn"
            onClick={() => setSidebarOpen(!sidebarOpen)}
            title={sidebarOpen ? "Collapse sidebar" : "Expand sidebar"}
          >
            <Icon name="menu" size={16} />
          </button>
        </div>

        {sidebarOpen && (
          <div className="subsidebar-body">
            <button
              type="button"
              className="create-group-btn"
              onClick={handleCreateNewGroup}
            >
              <Icon name="plus" size={15} />
              <span>Create Group</span>
            </button>

            <div className="groups-list">
              {groups.map(groupName => {
                const isActive = activeGroup === groupName;
                return (
                  <button
                    key={groupName}
                    type="button"
                    className={`group-item ${isActive ? "active" : ""}`}
                    onClick={() => setActiveGroup(groupName)}
                  >
                    <div className="group-thumb">
                      <Image
                        src="/art/mountains.svg"
                        alt=""
                        width={30}
                        height={30}
                        className="group-thumb-img"
                      />
                    </div>
                    <span className="group-name">{groupName}</span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </aside>

      {/* Main Studio Viewport */}
      <section className="studio-viewport">
        {/* Top Control Bar */}
        <div className="studio-topbar">
          <div className="topbar-left">
            {!sidebarOpen && (
              <button
                type="button"
                className="expand-subsidebar-btn"
                onClick={() => setSidebarOpen(true)}
                title="Open creation groups"
              >
                <Icon name="menu" size={16} />
              </button>
            )}
          </div>

          {/* Center: Grid vs List view switcher */}
          <div className="view-mode-switcher" role="group" aria-label="View layout">
            <button
              type="button"
              className={`view-switch-btn ${viewMode === "grid" ? "active" : ""}`}
              onClick={() => setViewMode("grid")}
            >
              <Icon name="grid" size={15} />
              <span>Grid</span>
            </button>
            <button
              type="button"
              className={`view-switch-btn ${viewMode === "list" ? "active" : ""}`}
              onClick={() => setViewMode("list")}
            >
              <Icon name="list" size={15} />
              <span>List</span>
            </button>
          </div>

          {/* Right Tools / Meta */}
          <div className="topbar-right">
            <button type="button" className="topbar-icon-btn" title="Search">
              <Icon name="search" size={16} />
            </button>
            <input ref={importInput} type="file" hidden accept="video/mp4,video/webm,video/quicktime" onChange={event => { const file = event.target.files?.[0]; if (file) { if (file.type.startsWith("video/")) { onImport(file); setImportError(""); } else setImportError("Choose a video file."); } event.target.value = ""; }} />
            <button type="button" className="topbar-icon-btn" title="Import video" aria-label="Import video" onClick={() => importInput.current?.click()}>
              <Icon name="upload" size={16} />
            </button>
            <button type="button" className="topbar-icon-btn" title="Settings">
              <Icon name="settings" size={16} />
            </button>
            <button type="button" className="timeline-badge-btn">
              <span>Timeline</span>
              <span className="count-pill">0</span>
            </button>
            <button type="button" className="agent-badge-btn">
              <Icon name="sparkle" size={14} />
              <span>Agent</span>
            </button>
          </div>
        </div>

        {/* Video Canvas Gallery */}
        <div className="studio-canvas">
          {importError && <p role="alert">{importError}</p>}
          {viewMode === "grid" ? (
            <div className="studio-grid-layout">
              {generateProjects.map(project => <StudioVideoCard key={project.id} project={project} onOpen={onOpen} onReuse={onReuse} />)}
            </div>
          ) : (
            /* List Mode */
            <div className="studio-list-layout">
              {generateProjects.map(project => (
                <div
                  key={project.id}
                  className="studio-list-row"
                  role="button" tabIndex={0} aria-label={`Open ${project.title}`}
                  onKeyDown={event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onOpen(project); } }}
                  onClick={() => onOpen(project)}
                >
                  <div className="list-row-thumb">
                    <Image
                      src={`/art/${project.artwork}.svg`}
                      alt=""
                      fill
                      sizes="80px"
                    />
                    {project.status !== "Generating" && (
                      <span className="list-play-icon">
                        <Icon name="play" size={14} />
                      </span>
                    )}
                  </div>
                  <div className="list-row-main">
                    <h4>{project.title}</h4>
                    <p className="list-prompt">{project.prompt}</p>
                  </div>
                  <div className="list-row-meta">
                    <span className="list-meta-tag">{project.detail}</span>
                    <span className={`status-pill ${project.status.toLowerCase()}`}>
                      {project.status === "Generating" ? `${project.progress ?? 0}%` : project.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Floating Bottom Prompt Composer Bar (Our original prompt composer & options) */}
        <div className="floating-dock-container">
          <div className="floating-prompt-bar">
            <PromptComposer
              key={promptRequest.key}
              initialPrompt={promptRequest.text}
              mode={mode}
              onModeChange={onModeChange}
              onSave={onGenerate}
              variant="bottom"
              submitLabel="Generate"
            />
          </div>
        </div>
      </section>
    </div>
  );
}


