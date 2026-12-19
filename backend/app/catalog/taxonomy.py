"""Derived classifications: genres, historical periods and literary movements.

PG metadata has no explicit genre, period or movement fields, so these are derived:
  * genres  - from PG's own "Category: ..." bookshelves, with LCSH fallbacks;
  * period  - from the author's dates (floruit estimate), else the original
              publication year in marc260, else none;
  * movement - from a small curated author list (CURATED_MOVEMENTS). It is
              deliberately conservative: authors not on the list get no movement.
"""
from __future__ import annotations

import re

GENRE_FROM_CATEGORY = {
    "Novels": "Novels",
    "Adventure": "Adventure",
    "Children & Young Adult Reading": "Children & Young Adult",
    "Historical Novels": "Historical Fiction",
    "Humour": "Humour",
    "Poetry": "Poetry",
    "Short Stories": "Short Stories",
    "Science-Fiction & Fantasy": "Science Fiction & Fantasy",
    "Mythology, Legends & Folklore": "Myth & Folklore",
    "Plays/Films/Dramas": "Drama",
    "Romance": "Romance",
    "Crime, Thrillers and Mystery": "Crime & Mystery",
    "Biographies": "Biography",
    "Essays, Letters & Speeches": "Essays & Letters",
    "Travel Writing": "Travel",
    "Philosophy & Ethics": "Philosophy",
    "Religion/Spirituality": "Religion & Spirituality",
    "Politics": "Politics",
    "Art": "Art",
    "Music": "Music",
    "Architecture": "Architecture",
    "Cooking & Drinking": "Cooking",
    "Nature/Gardening/Animals": "Nature",
    "Archaeology & Anthropology": "Archaeology & Anthropology",
    "Health & Medicine": "Health & Medicine",
    "Economics": "Economics",
    "Law & Criminology": "Law",
    "Encyclopedias/Dictionaries/Reference": "Reference",
    "How To ...": "How-To",
    "Journals": "Periodicals",
    "Mathematics": "Mathematics",
    "Engineering & Technology": "Technology",
    "Sports/Hobbies": "Sports & Hobbies",
    "Teaching & Education": "Education",
    "Language & Communication": "Language",
    "Psychiatry/Psychology": "Psychology",
    "Sociology": "Sociology",
    "Classics of Literature": "Classics",
}
_HISTORY_PREFIX = "History - "
_SCIENCE_PREFIX = "Science - "


def derive_genres(bookshelves: list[str], subjects: list[str]) -> list[str]:
    out: list[str] = []
    for shelf in bookshelves:
        if not shelf.startswith("Category: "):
            continue
        cat = shelf[len("Category: "):]
        if cat in GENRE_FROM_CATEGORY:
            out.append(GENRE_FROM_CATEGORY[cat])
        elif cat.startswith(_HISTORY_PREFIX):
            out.append("History")
        elif cat.startswith(_SCIENCE_PREFIX):
            out.append("Science")
    if not out:
        joined = " | ".join(subjects).lower()
        if "poetry" in joined or "poems" in joined:
            out.append("Poetry")
        if "drama" in joined or "plays" in joined:
            out.append("Drama")
        if "juvenile" in joined:
            out.append("Children & Young Adult")
        if "-- fiction" in joined or "fiction" in joined:
            out.append("Fiction")
        if "biography" in joined:
            out.append("Biography")
        if "history" in joined:
            out.append("History")
    seen: set[str] = set()
    return [g for g in out if not (g in seen or seen.add(g))]


PERIODS = [
    ("antiquity", "Antiquity", -10000, 499),
    ("medieval", "Middle Ages", 500, 1499),
    ("early-modern", "16th–17th century", 1500, 1699),
    ("18th-century", "18th century", 1700, 1799),
    ("early-19th", "Early 19th century", 1800, 1849),
    ("late-19th", "Late 19th century", 1850, 1899),
    ("early-20th", "Early 20th century", 1900, 1945),
    ("modern", "Since 1945", 1946, 3000),
]
PERIOD_LABELS = {k: label for k, label, _, _ in PERIODS}


def period_for_year(year: int | None) -> str | None:
    if year is None:
        return None
    for key, _, lo, hi in PERIODS:
        if lo <= year <= hi:
            return key
    return None


def floruit(birth: int | None, death: int | None) -> int | None:
    """Estimate when an author was active (roughly age 40, capped at death)."""
    if birth is not None and death is not None:
        return min(birth + 40, death)
    if birth is not None:
        return birth + 40
    if death is not None:
        return death - 15
    return None


_YEAR = re.compile(r"\b(1[4-9]\d\d|20[0-2]\d)\b")


def derive_period(primary_author: tuple[int | None, int | None] | None, publication_info: str | None) -> str | None:
    if publication_info:
        m = _YEAR.search(publication_info)
        if m:
            return period_for_year(int(m.group(1)))
    if primary_author:
        return period_for_year(floruit(*primary_author))
    return None


# Curated, conservative literary movement assignments keyed by PG agent name.
CURATED_MOVEMENTS: dict[str, list[str]] = {
    "Romanticism": [
        "Wordsworth, William", "Coleridge, Samuel Taylor", "Byron, George Gordon Byron, Baron",
        "Shelley, Percy Bysshe", "Keats, John", "Blake, William", "Scott, Walter",
        "Hugo, Victor", "Goethe, Johann Wolfgang von", "Schiller, Friedrich",
        "Pushkin, Aleksandr Sergeevich", "Heine, Heinrich", "Lamb, Charles", "Hazlitt, William",
        "De Quincey, Thomas", "Novalis", "Hoffmann, E. T. A. (Ernst Theodor Amadeus)",
    ],
    "Gothic": [
        "Shelley, Mary Wollstonecraft", "Radcliffe, Ann Ward", "Walpole, Horace",
        "Lewis, M. G. (Matthew Gregory)", "Stoker, Bram", "Le Fanu, Joseph Sheridan",
        "Maturin, Charles Robert", "Poe, Edgar Allan",
    ],
    "Victorian literature": [
        "Dickens, Charles", "Eliot, George", "Brontë, Charlotte", "Brontë, Emily",
        "Brontë, Anne", "Thackeray, William Makepeace", "Trollope, Anthony", "Gaskell, Elizabeth Cleghorn",
        "Tennyson, Alfred Tennyson, Baron", "Browning, Robert", "Browning, Elizabeth Barrett",
        "Carroll, Lewis", "Hardy, Thomas", "Collins, Wilkie", "Kipling, Rudyard",
        "Stevenson, Robert Louis", "Rossetti, Christina Georgina", "Arnold, Matthew",
    ],
    "Aestheticism": ["Wilde, Oscar", "Pater, Walter", "Swinburne, Algernon Charles"],
    "Transcendentalism": [
        "Emerson, Ralph Waldo", "Thoreau, Henry David", "Fuller, Margaret", "Alcott, Amos Bronson",
    ],
    "American Renaissance": [
        "Hawthorne, Nathaniel", "Melville, Herman", "Whitman, Walt", "Dickinson, Emily",
    ],
    "Realism": [
        "Twain, Mark", "Howells, William Dean", "James, Henry", "Flaubert, Gustave",
        "Balzac, Honoré de", "Tolstoy, Leo, graf", "Turgenev, Ivan Sergeevich", "Chekhov, Anton Pavlovich",
        "Dostoyevsky, Fyodor", "Gogol, Nikolai Vasilevich", "Wharton, Edith", "Galdós, Benito Pérez",
    ],
    "Naturalism": [
        "Zola, Émile", "Crane, Stephen", "Norris, Frank", "Dreiser, Theodore", "London, Jack",
        "Maupassant, Guy de", "Gissing, George",
    ],
    "Symbolism": ["Baudelaire, Charles", "Verlaine, Paul", "Rimbaud, Arthur", "Mallarmé, Stéphane", "Maeterlinck, Maurice"],
    "Modernism": [
        "Joyce, James", "Woolf, Virginia", "Conrad, Joseph", "Lawrence, D. H. (David Herbert)",
        "Eliot, T. S. (Thomas Stearns)", "Kafka, Franz", "Proust, Marcel", "Fitzgerald, F. Scott (Francis Scott)",
        "Hemingway, Ernest", "Faulkner, William", "Stein, Gertrude", "Mansfield, Katherine",
        "Forster, E. M. (Edward Morgan)", "Pound, Ezra", "Anderson, Sherwood",
    ],
    "Enlightenment": [
        "Voltaire", "Rousseau, Jean-Jacques", "Swift, Jonathan", "Defoe, Daniel", "Pope, Alexander",
        "Fielding, Henry", "Sterne, Laurence", "Johnson, Samuel", "Franklin, Benjamin",
        "Diderot, Denis", "Montesquieu, Charles de Secondat, baron de", "Hume, David", "Locke, John",
        "Richardson, Samuel", "Smollett, T. (Tobias)",
    ],
    "Renaissance": [
        "Shakespeare, William", "Marlowe, Christopher", "Spenser, Edmund", "Jonson, Ben",
        "Cervantes Saavedra, Miguel de", "Montaigne, Michel de", "Rabelais, François",
        "More, Thomas, Saint", "Machiavelli, Niccolò", "Donne, John", "Milton, John", "Bacon, Francis",
    ],
    "Regency literature": ["Austen, Jane", "Edgeworth, Maria", "Burney, Fanny"],
    "Golden Age of detective fiction": [
        "Christie, Agatha", "Doyle, Arthur Conan", "Chesterton, G. K. (Gilbert Keith)", "Sayers, Dorothy L. (Dorothy Leigh)",
        "Freeman, R. Austin (Richard Austin)", "Leblanc, Maurice",
    ],
    "Pulp & Golden Age science fiction": [
        "Piper, H. Beam", "Leinster, Murray", "Smith, E. E. (Edward Elmer)", "Burroughs, Edgar Rice",
        "Wells, H. G. (Herbert George)", "Verne, Jules", "Dick, Philip K.", "Garrett, Randall",
        "Nourse, Alan Edward", "Sheckley, Robert", "Del Rey, Lester", "Anderson, Poul",
    ],
    "Harlem Renaissance": [
        "Johnson, James Weldon", "McKay, Claude", "Toomer, Jean", "Dunbar, Paul Laurence", "Du Bois, W. E. B. (William Edward Burghardt)",
    ],
}
MOVEMENT_BY_AUTHOR: dict[str, str] = {name: mv for mv, names in CURATED_MOVEMENTS.items() for name in names}


def movement_for(author_name: str) -> str | None:
    return MOVEMENT_BY_AUTHOR.get(author_name)


def display_name(pg_name: str) -> str:
    """'Austen, Jane' -> 'Jane Austen'; 'Tolstoy, Leo, graf' -> 'Leo Tolstoy'."""
    name = re.sub(r"\s*\[[^\]]*\]", "", pg_name).strip()
    expanded = re.match(r"^([^,]+),\s*[^,(]+?\s*\(([^)]+)\)$", name)
    if expanded:  # "Wells, H. G. (Herbert George)" -> "H. G. Wells"
        surname = expanded.group(1)
        first = name.split(",", 1)[1].split("(")[0].strip()
        return f"{first} {surname}".strip()
    parts = [p.strip() for p in name.split(",")]
    if len(parts) >= 2 and parts[1] and not re.match(r"^\d", parts[1]):
        return f"{parts[1]} {parts[0]}".strip()
    return parts[0]


def sort_title(title: str) -> str:
    t = title.lower()
    t = re.sub(r"^(the|a|an|le|la|les|l'|der|die|das|el|los|las|il|lo|de|het|een)\s+", "", t)
    return re.sub(r"[^\w\s]", "", t).strip()[:200]
