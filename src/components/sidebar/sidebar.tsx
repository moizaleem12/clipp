import { Icon } from "@/src/components/ui/icon";
import type { IconName } from "@/src/components/ui/icon";
import type { WorkspaceView } from "@/src/types/project";

const navigation: { id: WorkspaceView; label: string; icon: IconName }[] = [
  { id: "home", label: "Home", icon: "home" },
  { id: "generate", label: "Generate", icon: "sparkle" },
  { id: "highlights", label: "Highlights", icon: "scissors" },
  { id: "projects", label: "Projects", icon: "folder" },
];

type Props = {
  view: WorkspaceView;
  expanded: boolean;
  onToggle: () => void;
  onNavigate: (view: WorkspaceView) => void;
  onHelp: () => void;
  dark: boolean;
  onToggleTheme: () => void;
};

export function Sidebar({ view, expanded, onToggle, onNavigate, onHelp, dark, onToggleTheme }: Props) {
  return (
    <aside className={`sidebar ${expanded ? "is-expanded" : ""}`} aria-label="Main navigation">
      <button className="rail-brand" onClick={() => onNavigate("home")} aria-label="Cliploom home">
        <span className="brand-mark" aria-hidden="true"><span /><span /><span /></span>
        {expanded && <span className="brand-word">cliploom.</span>}
      </button>
      <button className="rail-toggle" aria-label={expanded ? "Collapse sidebar" : "Expand sidebar"} aria-expanded={expanded} onClick={onToggle} title={expanded ? "Collapse sidebar" : "Expand sidebar"}>
        <Icon name="menu" size={19} />{expanded && <span>Collapse menu</span>}
      </button>
      <nav aria-label="Workspace">
        {navigation.map(item => (
          <button key={item.id} className={`rail-item ${view === item.id ? "active" : ""}`} aria-current={view === item.id ? "page" : undefined} onClick={() => onNavigate(item.id)} title={item.label}>
            <Icon name={item.icon} size={22} /><span>{item.label}</span>
          </button>
        ))}
      </nav>
      <div className="rail-bottom">
        <button className="rail-item" onClick={onToggleTheme} aria-label={dark ? "Switch to light theme" : "Switch to dark theme"} title={dark ? "Switch to light theme" : "Switch to dark theme"}><Icon name={dark ? "sun" : "moon"} size={21} /><span>{dark ? "Light" : "Dark"}</span></button>
        <button className="rail-item" onClick={onHelp} title="Help"><Icon name="help" size={21} /><span>Help</span></button>
        <div className="rail-account"><span className="profile-avatar" aria-label="Creator workspace">CL</span>{expanded && <span>Your workspace</span>}</div>
      </div>
    </aside>
  );
}

