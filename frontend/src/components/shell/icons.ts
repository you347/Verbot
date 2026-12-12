/**
 * 侧栏图标集：纯 SVG 几何，不引入图标库。
 * 路径来源：chatgpt_ui/src/components/Icons.jsx（Pencil/Search/Library/Grid/PanelLeft/Sun/Moon/
 * Help/Clock/User/Sliders/Mic/Sparkle/Code/Lightbulb/Doc/Plus/ChevronDown），
 * 另补 list / bell / chart / archive / logout / logo 六个本侧栏独有的形状。
 *
 * 统一画布 24×24、stroke 取 1.7、圆头圆角 —— 与 clone 的 Svg 基座一致。
 */

export type IconShape =
  | { t: 'path'; d: string }
  | { t: 'circle'; cx: number; cy: number; r: number; solid?: boolean }
  | { t: 'rect'; x: number; y: number; w: number; h: number; rx: number }
  | { t: 'ellipse'; cx: number; cy: number; rx: number; ry: number; rotate?: number }

const path = (d: string): IconShape => ({ t: 'path', d })

export const icons = {
  logo: [
    { t: 'ellipse', cx: 12, cy: 8.6, rx: 3.3, ry: 4.9 },
    { t: 'ellipse', cx: 12, cy: 8.6, rx: 3.3, ry: 4.9, rotate: 60 },
    { t: 'ellipse', cx: 12, cy: 8.6, rx: 3.3, ry: 4.9, rotate: 120 },
    { t: 'circle', cx: 12, cy: 12, r: 1.1, solid: true }
  ],
  pencil: [path('M12.5 20H21'), path('M16.6 3.6a2.2 2.2 0 0 1 3.1 3.1L7.4 19l-4.2 1 1-4.2Z')],
  search: [{ t: 'circle', cx: 11, cy: 11, r: 7 }, path('m16.6 16.6 4 4')],
  library: [
    path('M5 19.2A2.7 2.7 0 0 1 7.7 16.5H20'),
    path('M7.7 2.5H20v19H7.7A2.7 2.7 0 0 1 5 18.8V5.2a2.7 2.7 0 0 1 2.7-2.7Z')
  ],
  grid: [
    { t: 'rect', x: 3.5, y: 3.5, w: 7, h: 7, rx: 1.6 },
    { t: 'rect', x: 13.5, y: 3.5, w: 7, h: 7, rx: 1.6 },
    { t: 'rect', x: 3.5, y: 13.5, w: 7, h: 7, rx: 1.6 },
    { t: 'rect', x: 13.5, y: 13.5, w: 7, h: 7, rx: 1.6 }
  ],
  list: [
    path('M8.5 6h12M8.5 12h12M8.5 18h12'),
    { t: 'circle', cx: 4.4, cy: 6, r: 1.1, solid: true },
    { t: 'circle', cx: 4.4, cy: 12, r: 1.1, solid: true },
    { t: 'circle', cx: 4.4, cy: 18, r: 1.1, solid: true }
  ],
  doc: [
    path('M13.5 2.5H6.5A2 2 0 0 0 4.5 4.5v15a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V8.5Z'),
    path('M13.5 2.5v6h6M8.5 13h7M8.5 17h5')
  ],
  panelLeft: [{ t: 'rect', x: 3, y: 4, w: 18, h: 16, rx: 2.5 }, path('M9.5 4v16')],
  sparkle: [
    path('M12 3.5c.6 4 2 5.4 6 6-4 .6-5.4 2-6 6-.6-4-2-5.4-6-6 4-.6 5.4-2 6-6Z'),
    path('M18.5 16.5c.3 1.6.9 2.2 2.5 2.5-1.6.3-2.2.9-2.5 2.5-.3-1.6-.9-2.2-2.5-2.5 1.6-.3 2.2-.9 2.5-2.5Z')
  ],
  code: [path('m8.5 8-4 4 4 4M15.5 8l4 4-4 4')],
  archive: [
    path('M4 9h16v9a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2Z'),
    path('M3 4.5h18V9H3z'),
    path('M10 13h4')
  ],
  mic: [{ t: 'rect', x: 9, y: 3, w: 6, h: 11, rx: 3 }, path('M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3')],
  clock: [{ t: 'circle', cx: 12, cy: 12, r: 8.5 }, path('M12 7.5V12l3 2')],
  bell: [
    path('M18 8a6 6 0 1 0-12 0c0 6-2 7-2 7h16s-2-1-2-7'),
    path('M13.7 20a2 2 0 0 1-3.4 0')
  ],
  chart: [path('M4 19h16'), path('M7 19V9M12 19V5M17 19v-6')],
  help: [
    { t: 'circle', cx: 12, cy: 12, r: 9 },
    path('M9.6 9.3A2.5 2.5 0 0 1 14.5 10c0 1.7-2.5 2-2.5 3.6M12 17h.01')
  ],
  user: [{ t: 'circle', cx: 12, cy: 8.2, r: 3.7 }, path('M4.8 20.5a7.4 7.4 0 0 1 14.4 0')],
  sliders: [
    path('M4 7h9M17 7h3M4 12h3M11 12h9M4 17h9M17 17h3'),
    { t: 'circle', cx: 15, cy: 7, r: 2 },
    { t: 'circle', cx: 9, cy: 12, r: 2 },
    { t: 'circle', cx: 15, cy: 17, r: 2 }
  ],
  plus: [path('M12 5v14M5 12h14')],
  check: [path('m5 12.5 4.5 4.5L19 7')],
  chevronDown: [path('m6 9 6 6 6-6')],
  logout: [path('M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4'), path('m16 17 5-5-5-5'), path('M21 12H9')],
  sun: [
    { t: 'circle', cx: 12, cy: 12, r: 4 },
    path('M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.2 5.2l1.4 1.4M17.4 17.4l1.4 1.4M18.8 5.2l-1.4 1.4M6.6 17.4l-1.4 1.4')
  ],
  moon: [path('M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z')],
  folder: [path('M3.5 7.5A2 2 0 0 1 5.5 5.5h3.4l2 2h7.6a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2Z')],
  more: [
    { t: 'circle', cx: 5.5, cy: 12, r: 1.3, solid: true },
    { t: 'circle', cx: 12, cy: 12, r: 1.3, solid: true },
    { t: 'circle', cx: 18.5, cy: 12, r: 1.3, solid: true }
  ],
  external: [path('M14 4h6v6'), path('M20 4 10.5 13.5'), path('M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5')],
  pin: [path('M9 3.5h6l-1 5 3.5 3.5H6.5L10 8.5Z'), path('M12 12v8')],
  plug: [path('M9 3v4M15 3v4'), path('M6 7h12v3a6 6 0 0 1-12 0Z'), path('M12 16v5')],
  trash: [path('M4 7h16M9.5 7V4.5h5V7M6 7l1 13h10l1-13M10 11v5M14 11v5')]
} as const satisfies Record<string, readonly IconShape[]>

export type IconName = keyof typeof icons