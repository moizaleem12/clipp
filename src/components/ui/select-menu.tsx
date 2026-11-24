import { useEffect, useLayoutEffect, useId, useRef, useState } from "react";
import { Icon, type IconName } from "./icon";

export type SelectOption<T extends string> = {
  value: T;
  label: string;
  icon?: IconName;
};

type Props<T extends string> = {
  label: string;
  value: T;
  options: readonly SelectOption<T>[];
  onChange: (value: T) => void;
  align?: "left" | "right";
};

export function SelectMenu<T extends string>({ label, value, options, onChange, align = "left" }: Props<T>) {
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ top: number; left: number; maxHeight: number; direction: "up" | "down" } | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const items = useRef<(HTMLButtonElement | null)[]>([]);
  const id = useId();
  const selected = options.find(option => option.value === value) ?? options[0];

  useLayoutEffect(() => {
    if (!open || !panel.current) return;
    const menu = panel.current;
    menu.showPopover();

    function placeMenu() {
      if (!trigger.current) return;
      const rect = trigger.current.getBoundingClientRect();
      const viewport = window.visualViewport;
      const viewportTop = viewport?.offsetTop ?? 0;
      const viewportLeft = viewport?.offsetLeft ?? 0;
      const viewportBottom = viewportTop + (viewport?.height ?? window.innerHeight);
      const viewportRight = viewportLeft + (viewport?.width ?? window.innerWidth);
      const gutter = 12;
      const gap = 8;
      const naturalHeight = menu.scrollHeight + 2;
      const below = Math.max(0, viewportBottom - rect.bottom - gap - gutter);
      const above = Math.max(0, rect.top - viewportTop - gap - gutter);
      const direction = naturalHeight > below && above > below ? "up" : "down";
      const maxHeight = direction === "up" ? above : below;
      const height = Math.min(naturalHeight, maxHeight);
      const width = menu.getBoundingClientRect().width;
      const desiredLeft = align === "right" ? rect.right - width : rect.left;
      setPosition({
        direction,
        maxHeight,
        top: direction === "up" ? rect.top - gap - height : rect.bottom + gap,
        left: Math.max(viewportLeft + gutter, Math.min(desiredLeft, viewportRight - width - gutter)),
      });
    }

    placeMenu();
    window.addEventListener("resize", placeMenu);
    window.addEventListener("scroll", placeMenu, true);
    window.visualViewport?.addEventListener("resize", placeMenu);
    window.visualViewport?.addEventListener("scroll", placeMenu);
    return () => {
      menu.hidePopover();
      window.removeEventListener("resize", placeMenu);
      window.removeEventListener("scroll", placeMenu, true);
      window.visualViewport?.removeEventListener("resize", placeMenu);
      window.visualViewport?.removeEventListener("scroll", placeMenu);
    };
  }, [open, align, options]);
  useEffect(() => {
    if (!open) return;
    items.current[options.findIndex(option => option.value === value)]?.focus({ preventScroll: true });
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    }
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open, options, value]);

  function choose(next: T) {
    if (next !== value) onChange(next);
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  return (
    <div className="select-menu" ref={root} onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget as Node)) setOpen(false);
    }}>
      <button ref={trigger} type="button" className="select-menu-trigger" aria-label={`${label}: ${selected.label}`} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)} onKeyDown={event => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") { event.preventDefault(); setOpen(true); }
      }}>
        {selected.icon && <Icon name={selected.icon} size={18} />}
        <span>{selected.label}</span>
        <Icon name="chevron" size={13} className="select-menu-chevron" />
      </button>
      {open && (
        <div ref={panel} popover="manual" data-placement={position?.direction} style={{ top: position?.top ?? 0, left: position?.left ?? 0, maxHeight: position?.maxHeight, visibility: position ? "visible" : "hidden" }} id={id} className={`select-menu-panel align-${align}`} role="menu" aria-label={label} onKeyDown={event => {
          const index = items.current.indexOf(document.activeElement as HTMLButtonElement);
          let next = index;
          if (event.key === "Escape") { event.preventDefault(); setOpen(false); trigger.current?.focus({ preventScroll: true }); return; }
          if (event.key === "ArrowDown") next = (index + 1) % options.length;
          else if (event.key === "ArrowUp") next = (index - 1 + options.length) % options.length;
          else if (event.key === "Home") next = 0;
          else if (event.key === "End") next = options.length - 1;
          else return;
          event.preventDefault();
          items.current[next]?.focus({ preventScroll: true });
        }}>
          {options.map((option, index) => (
            <button key={option.value} ref={element => { items.current[index] = element; }} type="button" role="menuitemradio" aria-checked={option.value === value} tabIndex={-1} className="select-menu-option" onClick={() => choose(option.value)}>
              {option.icon && <Icon name={option.icon} size={18} />}
              <span className="select-menu-label">{option.label}</span>
              <span className="select-menu-check">{option.value === value && <Icon name="check" size={16} />}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}


