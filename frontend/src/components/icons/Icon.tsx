export type IconName =
  | "activity"
  | "arrow-left"
  | "menu"
  | "moon"
  | "overview"
  | "server"
  | "services"
  | "sun";

type IconProps = {
  name: IconName;
  size?: number;
};

export default function Icon({ name, size = 18 }: IconProps) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {name === "activity" && <path d="M3 12h4l2.2-6 4.2 12 2.1-6H21" />}
      {name === "arrow-left" && <path d="m14 5-7 7 7 7M7 12h14" />}
      {name === "menu" && <path d="M4 7h16M4 12h16M4 17h16" />}
      {name === "moon" && <path d="M20.4 15.2A8.5 8.5 0 0 1 8.8 3.6 8.5 8.5 0 1 0 20.4 15.2Z" />}
      {name === "overview" && (
        <>
          <path d="M4 13h4l2.1-5 3.8 9 2.1-5H20" />
          <path d="M3 5h18v14H3z" opacity="0.35" />
        </>
      )}
      {name === "server" && (
        <>
          <rect x="4" y="4" width="16" height="6" rx="1.5" />
          <rect x="4" y="14" width="16" height="6" rx="1.5" />
          <path d="M7.5 7h.01M7.5 17h.01M11 7h5M11 17h5" />
        </>
      )}
      {name === "services" && (
        <>
          <path d="M5 5h14v14H5z" />
          <path d="M8 9h8M8 12h8M8 15h5" />
        </>
      )}
      {name === "sun" && (
        <>
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
        </>
      )}
    </svg>
  );
}
