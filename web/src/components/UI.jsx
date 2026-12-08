import { useEffect, useRef } from "react";
const paths = {
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  plus: "M12 5v14 M5 12h14",
  search: "M21 21l-5-5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
  inbox: "M4 4h16l2 13v3H2v-3L4 4z M2 15h6l2 3h4l2-3h6",
  chart: "M4 3v18h17 M8 16v-4 M13 16V7 M18 16v-7",
  shield: "M12 2l9 4v6c0 5-9 10-9 10S3 17 3 12V6l9-4z M8 12l3 3 5-6",
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0V5z M5 10v2a7 7 0 0 0 14 0v-2 M12 19v3 M8 22h8",
  image: "M3 3h18v18H3z M3 17l6-6 5 5 3-3 4 4 M16 7h.01",
  text: "M4 5h16 M12 5v15 M8 20h8",
  pin: "M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0z M15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
  clock: "M12 7v5l3 2 M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0",
  check: "M5 12l4 4L19 6",
  close: "M6 6l12 12 M6 18L18 6",
  layers: "M12 3L2 8l10 5 10-5-10-5z M2 12l10 5 10-5 M2 16l10 5 10-5",
  refresh:
    "M20 7v5h-5 M4 17v-5h5 M5 7a8 8 0 0 1 13-2l2 3 M4 16l2 3a8 8 0 0 0 13-2",
  volume: "M11 4L6 8H2v8h4l5 4V4z M15 8a6 6 0 0 1 0 8 M18 4a11 11 0 0 1 0 16",
  menu: "M3 6h18 M3 12h18 M3 18h18",
  file: "M14 2H4v20h16V8l-6-6z M14 2v6h6 M8 13h8 M8 17h6",
  upload: "M12 16V3 M7 8l5-5 5 5 M4 16v5h16v-5",
  people:
    "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M19 8a3 3 0 0 1 0 6 M22 21v-2a4 4 0 0 0-3-4",
};
export function Icon({ name = "grid", size = 20, ...props }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d={paths[name] || paths.grid} />
    </svg>
  );
}
export function PageHeading({ eyebrow, title, description, actions }) {
  return (
    <div className="page-heading">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="heading-actions">{actions}</div>}
    </div>
  );
}
export function Badge({ children, tone = "neutral" }) {
  return <span className={`badge tone-${tone}`}>{children}</span>;
}
export function Status({ value }) {
  const tone = ["closed", "approve"].includes(value)
    ? "green"
    : ["critical", "reopened", "overdue"].includes(value)
      ? "red"
      : ["high", "review", "awaiting_verification"].includes(value)
        ? "amber"
        : "neutral";
  return <Badge tone={tone}>{humanize(value)}</Badge>;
}
export function Stat({ label, value, note, icon = "chart", tone = "green" }) {
  return (
    <div className="stat-card">
      <div className="stat-top">
        <span>{label}</span>
        <span className={`stat-icon ${tone}`}>
          <Icon name={icon} size={19} />
        </span>
      </div>
      <strong>{value ?? "—"}</strong>
      <small>{note}</small>
    </div>
  );
}
export function Empty({
  title = "No results yet",
  description,
  icon = "inbox",
  children,
}) {
  return (
    <div className="empty-state">
      <span className="empty-icon">
        <Icon name={icon} size={28} />
      </span>
      <h3>{title}</h3>
      <p>{description}</p>
      {children}
    </div>
  );
}
export function Notice({ children, tone = "info" }) {
  return children ? (
    <div
      className={`notice ${tone}`}
      role={tone === "error" ? "alert" : "status"}
    >
      {children}
    </div>
  ) : null;
}
export function Loading({ text = "Loading your workspace…" }) {
  return (
    <div className="loading-state" role="status">
      <span className="spinner" />
      {text}
    </div>
  );
}
export function humanize(value) {
  return String(value || "Unassigned")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
export function dateTime(value) {
  return value
    ? new Date(value).toLocaleString("en-IN", {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "Asia/Kolkata",
      })
    : "Not available";
}
export function Drawer({ title, onClose, children }) {
  const ref = useRef();
  useEffect(() => {
    const previous = document.activeElement,
      old = document.body.style.overflow,
      oldRoot = document.documentElement.style.overflow;
    document.body.style.overflow = "hidden";
    document.documentElement.style.overflow = "hidden";
    ref.current?.focus();
    const key = (e) => {
      if (e.key === "Escape") onClose();
      if (e.key === "Tab") {
        const controls = [
            ...ref.current.querySelectorAll(
              'button,input,select,textarea,a[href],[tabindex="0"]',
            ),
          ].filter((el) => !el.disabled),
          first = controls[0],
          last = controls.at(-1);
        if (
          e.shiftKey &&
          (document.activeElement === first ||
            document.activeElement === ref.current)
        ) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener("keydown", key);
    return () => {
      document.body.style.overflow = old;
      document.documentElement.style.overflow = oldRoot;
      document.removeEventListener("keydown", key);
      previous?.focus();
    };
  }, []);
  return (
    <div
      className="drawer-backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <section
        ref={ref}
        tabIndex={-1}
        className="drawer"
        role="dialog"
        aria-modal="true"
        aria-label={title}
      >
        <header>
          <h2>{title}</h2>
          <button
            className="icon-btn"
            onClick={onClose}
            aria-label="Close details"
          >
            <Icon name="close" />
          </button>
        </header>
        <div className="drawer-body">{children}</div>
      </section>
    </div>
  );
}
