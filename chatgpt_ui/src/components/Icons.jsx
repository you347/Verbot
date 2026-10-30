const Svg = ({ children, size = 18, className = "", strokeWidth = 1.7, fill = "none", ...rest }) => (
  <svg
    viewBox="0 0 24 24"
    width={size}
    height={size}
    fill={fill}
    stroke="currentColor"
    strokeWidth={strokeWidth}
    strokeLinecap="round"
    strokeLinejoin="round"
    className={className}
    aria-hidden="true"
    {...rest}
  >
    {children}
  </svg>
);

export const Logo = ({ size = 20, className = "" }) => (
  <Svg size={size} className={className} strokeWidth={1.5}>
    <ellipse cx="12" cy="8.6" rx="3.3" ry="4.9" />
    <ellipse cx="12" cy="8.6" rx="3.3" ry="4.9" transform="rotate(60 12 12)" />
    <ellipse cx="12" cy="8.6" rx="3.3" ry="4.9" transform="rotate(120 12 12)" />
    <circle cx="12" cy="12" r="1.1" fill="currentColor" stroke="none" />
  </Svg>
);

export const PanelLeft = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <rect x="3" y="4" width="18" height="16" rx="2.5" />
    <path d="M9.5 4v16" />
  </Svg>
);

export const Pencil = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M12.5 20H21" />
    <path d="M16.6 3.6a2.2 2.2 0 0 1 3.1 3.1L7.4 19l-4.2 1 1-4.2Z" />
  </Svg>
);

export const Search = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <circle cx="11" cy="11" r="7" />
    <path d="m16.6 16.6 4 4" />
  </Svg>
);

export const Library = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M5 19.2A2.7 2.7 0 0 1 7.7 16.5H20" />
    <path d="M7.7 2.5H20v19H7.7A2.7 2.7 0 0 1 5 18.8V5.2a2.7 2.7 0 0 1 2.7-2.7Z" />
  </Svg>
);

export const Compass = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <circle cx="12" cy="12" r="9" />
    <path d="m16 8-2.3 5.7L8 16l2.3-5.7Z" />
  </Svg>
);

export const Grid = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <rect x="3.5" y="3.5" width="7" height="7" rx="1.6" />
    <rect x="13.5" y="3.5" width="7" height="7" rx="1.6" />
    <rect x="3.5" y="13.5" width="7" height="7" rx="1.6" />
    <rect x="13.5" y="13.5" width="7" height="7" rx="1.6" />
  </Svg>
);

export const DalleDots = ({ size = 18, className = "" }) => (
  <svg viewBox="0 0 24 24" width={size} height={size} className={className} aria-hidden="true">
    <circle cx="7" cy="7" r="2.6" fill="#10a37f" />
    <circle cx="17" cy="7" r="2.6" fill="#ff5d5d" />
    <circle cx="7" cy="17" r="2.6" fill="#ffd24d" />
    <circle cx="17" cy="17" r="2.6" fill="#5b8cff" />
  </svg>
);

export const CanvasBlob = ({ size = 18, className = "" }) => (
  <span
    className={className}
    style={{
      width: size,
      height: size,
      borderRadius: "50%",
      display: "inline-block",
      background:
        "radial-gradient(circle at 30% 30%, #7ad9ff 0%, #4d8bff 45%, #6b3df5 70%, #1f2a44 100%)",
    }}
  />
);

export const Plus = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M12 5v14M5 12h14" />
  </Svg>
);

export const Sliders = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h9M17 17h3" />
    <circle cx="15" cy="7" r="2" />
    <circle cx="9" cy="12" r="2" />
    <circle cx="15" cy="17" r="2" />
  </Svg>
);

export const Mic = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
  </Svg>
);

export const Waveform = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className} strokeWidth={2}>
    <path d="M5 10v4M9 7v10M13 5v14M17 8v8M21 10v4" />
  </Svg>
);

export const ChevronDown = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="m6 9 6 6 6-6" />
  </Svg>
);

export const Share = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M4 12v7a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7" />
    <path d="M16 6.5 12 2.5l-4 4M12 2.5V15" />
  </Svg>
);

export const Copy = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <rect x="9" y="9" width="12" height="12" rx="2.5" />
    <path d="M5 15H4.5A2.5 2.5 0 0 1 2 12.5v-8A2.5 2.5 0 0 1 4.5 2h8A2.5 2.5 0 0 1 15 4.5V5" />
  </Svg>
);

export const ThumbUp = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M7 22V11l4.7-7.6a2 2 0 0 1 3.1 2.3L13.3 10H19a2 2 0 0 1 2 2.4l-1.5 8A2 2 0 0 1 17.5 22H7Z" />
    <path d="M7 11H3.5v11H7" />
  </Svg>
);

export const ThumbDown = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M7 2v11l4.7 7.6a2 2 0 0 0 3.1-2.3L13.3 14H19a2 2 0 0 0 2-2.4l-1.5-8A2 2 0 0 0 17.5 2H7Z" />
    <path d="M7 13H3.5V2H7" />
  </Svg>
);

export const Speaker = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M11 5 6.5 8.5H3v7h3.5L11 19Z" />
    <path d="M15 8.5a5 5 0 0 1 0 7M17.8 5.7a9 9 0 0 1 0 12.6" />
  </Svg>
);

export const Refresh = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1" />
    <path d="M20.5 3.5V9H15" />
  </Svg>
);

export const More = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className} strokeWidth={2}>
    <path d="M6 12h.01M12 12h.01M18 12h.01" />
  </Svg>
);

export const Sparkle = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M12 3.5c.6 4 2 5.4 6 6-4 .6-5.4 2-6 6-.6-4-2-5.4-6-6 4-.6 5.4-2 6-6Z" />
    <path d="M18.5 16.5c.3 1.6.9 2.2 2.5 2.5-1.6.3-2.2.9-2.5 2.5-.3-1.6-.9-2.2-2.5-2.5 1.6-.3 2.2-.9 2.5-2.5Z" />
  </Svg>
);

export const Lightbulb = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M9 18h6M10 21h4" />
    <path d="M12 3a6 6 0 0 1 3.5 10.9c-.5.4-.8 1-.8 1.6v.5H9.3v-.5c0-.6-.3-1.2-.8-1.6A6 6 0 0 1 12 3Z" />
  </Svg>
);

export const Code = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="m8.5 8-4 4 4 4M15.5 8l4 4-4 4" />
  </Svg>
);

export const Doc = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M13.5 2.5H6.5A2 2 0 0 0 4.5 4.5v15a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V8.5Z" />
    <path d="M13.5 2.5v6h6M8.5 13h7M8.5 17h5" />
  </Svg>
);

export const Shield = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M12 2.5 4.5 5.5v6c0 5 3.2 8.6 7.5 10 4.3-1.4 7.5-5 7.5-10v-6Z" />
    <path d="m9 11.8 2.2 2.2L15.5 9.7" />
  </Svg>
);

export const Help = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <circle cx="12" cy="12" r="9" />
    <path d="M9.6 9.3A2.5 2.5 0 0 1 14.5 10c0 1.7-2.5 2-2.5 3.6M12 17h.01" />
  </Svg>
);

export const Sun = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.2 5.2l1.4 1.4M17.4 17.4l1.4 1.4M18.8 5.2l-1.4 1.4M6.6 17.4l-1.4 1.4" />
  </Svg>
);

export const Moon = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z" />
  </Svg>
);

export const ArrowUp = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className} strokeWidth={2}>
    <path d="M12 19V5M6 11l6-6 6 6" />
  </Svg>
);

export const Clock = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 7.5V12l3 2" />
  </Svg>
);

export const User = ({ size = 18, className = "" }) => (
  <Svg size={size} className={className}>
    <circle cx="12" cy="8.2" r="3.7" />
    <path d="M4.8 20.5a7.4 7.4 0 0 1 14.4 0" />
  </Svg>
);

export const Edit = ({ size = 16, className = "" }) => (
  <Svg size={size} className={className}>
    <path d="M12.5 20H21" />
    <path d="M16.6 3.6a2.2 2.2 0 0 1 3.1 3.1L7.4 19l-4.2 1 1-4.2Z" />
  </Svg>
);
