export type BookCard = {
  id: number;
  title: string;
  authors: string;
  languages: string[];
  downloads: number;
  cover: string | null;
  media_type: string;
  issued: string | null;
  genres: string[];
  available: boolean;
  shelf?: string;
  percent?: number;
};

export type AuthorCard = { id: number; name: string; sort_name: string; birth: number | null; death: number | null; books: number; movement: string | null };

export type Facet = { value: string; label: string; count: number };

export type SearchResult = {
  total: number;
  page: number;
  per_page: number;
  pages: number;
  results: BookCard[];
  facets: { languages: Facet[]; genres: Facet[]; periods: Facet[] };
  did_you_mean: string | null;
};

export type User = { id: number; email: string; display_name: string; role: string; volunteer_level: number; reader_prefs: Record<string, unknown>; show_on_leaderboard: boolean };
