import { Icon } from "@/src/components/ui/icon";

export function Topbar({ dark, onToggleTheme }: { dark: boolean; onToggleTheme: () => void }) {
  return (
    <header className="topbar">
      <button className="icon-button" aria-label={dark ? "Switch to light theme" : "Switch to dark theme"} onClick={onToggleTheme}>
        <Icon name={dark ? "sun" : "moon"} size={19} />
      </button>
    </header>
  );
}
