export interface EpisodeGuess {
  season: number | null;
  episode: number | null;
  title: string;
}

const PAIRS = [
  /\bs(\d{1,3})[\s._-]*e(?:p(?:isode)?)?[\s._-]*(\d{1,4})/i,
  /\bseason[\s._-]*(\d{1,3}).*?\bep(?:isode)?[\s._-]*(\d{1,4})/i,
  /\b(\d{1,2})x(\d{2,3})\b/i,
];
const EPISODES = [/\bep(?:isode)?[\s._-]*(\d{1,4})/i, /\be(\d{1,4})\b/i, /[\s_]-[\s_]*(\d{1,4})(?:v\d)?\b/];
const SEASON = [/\bs(?:eason)?[\s._-]*(\d{1,3})\b/i, /\b(\d)(?:st|nd|rd|th)[\s._-]+season\b/i];

/** Guess season and episode from a file name. The user checks the result before uploading. */
export function guessEpisode(filename: string): EpisodeGuess {
  const title = filename.replace(/\.[^.]+$/, "").trim();
  // Release tags, resolutions, codecs and years look like episode numbers, so drop them first.
  const text = title
    .replace(/\[[^\]]*\]|\([^)]*\)/g, " ")
    .replace(/\b(?:\d{3,4}[pi]|[xh][\s.]?26[45]|(?:19|20)\d{2}|\d{1,2}[\s-]?bit|[257]\.1)\b/gi, " ")
    .replace(/_/g, " ")
    .trim();

  for (const pattern of PAIRS) {
    const found = pattern.exec(text);
    if (found) return { season: Number(found[1]), episode: Number(found[2]), title };
  }
  const season = first(SEASON, text);
  const episode = first(EPISODES, text) ?? (season === null ? lastNumber(text) : null);
  return { season, episode, title };
}

function first(patterns: RegExp[], text: string): number | null {
  for (const pattern of patterns) {
    const found = pattern.exec(text);
    if (found) return Number(found[1]);
  }
  return null;
}

function lastNumber(text: string): number | null {
  const numbers = text.match(/\b\d{1,4}\b/g);
  return numbers ? Number(numbers.at(-1)) : null;
}
