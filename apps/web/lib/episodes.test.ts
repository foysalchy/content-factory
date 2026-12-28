import assert from "node:assert/strict";
import { test } from "node:test";
import { guessEpisode } from "./episodes.ts";

const cases: [string, number | null, number | null][] = [
  ["My Anime S01E02.mkv", 1, 2],
  ["my.anime.s2.e13.1080p.x265.mkv", 2, 13],
  ["My Anime Season 3 Episode 07.mp4", 3, 7],
  ["My Anime 2x05.mp4", 2, 5],
  ["[Group] My Anime - 05 [1080p][ABCD1234].mkv", null, 5],
  ["[Group] My Anime S2 - 11v2 (720p).mkv", 2, 11],
  ["My_Anime_-_24.mkv", null, 24],
  ["My Anime 2nd Season EP03.mp4", 2, 3],
  ["12.mp4", null, 12],
  ["My Anime 2024 1080p.mkv", null, null],
  ["Opening.mov", null, null],
];

for (const [name, season, episode] of cases) {
  test(name, () => {
    const guess = guessEpisode(name);
    assert.deepEqual([guess.season, guess.episode], [season, episode]);
  });
}
