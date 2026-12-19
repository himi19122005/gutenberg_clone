export const LANG: Record<string, string> = {
  en: "English", fr: "French", fi: "Finnish", de: "German", nl: "Dutch", it: "Italian", es: "Spanish", pt: "Portuguese",
  hu: "Hungarian", zh: "Chinese", sv: "Swedish", el: "Greek", la: "Latin", eo: "Esperanto", da: "Danish", tl: "Tagalog",
  ca: "Catalan", pl: "Polish", ja: "Japanese", no: "Norwegian", ru: "Russian", cy: "Welsh", cs: "Czech", ga: "Irish", he: "Hebrew",
};
export const langName = (c: string) => LANG[c] ?? c;
export const fmtNum = (n: number) => new Intl.NumberFormat("en").format(n);
export const fmtSize = (b: number | null | undefined) =>
  !b ? "" : b > 1_000_000 ? `${(b / 1_000_000).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1000))} KB`;
export const lifespan = (b: number | null, d: number | null) =>
  b == null && d == null ? "" : `${b != null ? (b < 0 ? `${-b} BC` : b) : "?"}–${d != null ? (d < 0 ? `${-d} BC` : d) : ""}`;

const PALETTES = [
  ["#2d3a33", "#e9e2cf"], ["#6b2a22", "#f3e6d3"], ["#1f3550", "#e6e3d6"], ["#4a3b2a", "#efe1c6"], ["#3d2f4a", "#ebe2ee"],
  ["#20463f", "#eaf0e4"], ["#7a5a1e", "#fbf1d7"], ["#2b2b2b", "#e7e1d3"], ["#5c3a3a", "#f1e4dc"], ["#33485e", "#f0ead9"],
  ["#e8dcc2", "#3a2f22"], ["#d9e1d4", "#2c3b2f"], ["#efe3d0", "#7a2e1d"],
];
export function palette(id: number): [string, string] {
  const p = PALETTES[Math.abs(id * 2654435761) % PALETTES.length];
  return [p[0], p[1]];
}
export function initials(name: string) {
  return name.split(/\s+/).filter(Boolean).slice(-2).map((p) => p[0]).join("").toUpperCase();
}
