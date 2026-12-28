const LANGUAGES: Record<string, string> = {
  ja: "Japanese",
  bn: "Bangla",
  en: "English",
  ko: "Korean",
  hi: "Hindi",
  zh: "Chinese",
};
// Video files use three-letter codes.
const LONG: Record<string, string> = {
  jpn: "ja",
  ben: "bn",
  eng: "en",
  kor: "ko",
  hin: "hi",
  zho: "zh",
  chi: "zh",
};

export function languageName(code: string | null | undefined): string {
  if (!code) return "Unknown";
  return LANGUAGES[LONG[code] ?? code] ?? code;
}

export function LanguageSelect({
  name,
  value,
  optional,
}: {
  name: string;
  value?: string | null;
  optional?: boolean;
}) {
  const current = value ? (LONG[value] ?? value) : "";
  return (
    <select name={name} className="field" defaultValue={current}>
      {optional && <option value="">Find out from the video</option>}
      {current && !LANGUAGES[current] && <option value={current}>{current}</option>}
      {Object.entries(LANGUAGES).map(([code, label]) => (
        <option key={code} value={code}>
          {label}
        </option>
      ))}
    </select>
  );
}
