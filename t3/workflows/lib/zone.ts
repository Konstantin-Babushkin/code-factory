// The one place that formats a time in a configured IANA zone and falls back to the default zone when the
// zone is unknown. Pure: no T3 globals, no I/O, no import. watch.ts and budget.ts import it statically, so a
// zone.ts-only edit reaches a running T3 only after the importer's mtime changes (its dynamic import URL).

export const DEFAULT_TIMEZONE = "Asia/Singapore";

export const isKnownZone = (zone: string): boolean => {
  try {
    new Intl.DateTimeFormat("en-GB", { timeZone: zone });
    return true;
  } catch {
    return false;
  }
};

export const zoneFormatter = (locale: string, timeZone: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat =>
  new Intl.DateTimeFormat(locale, { ...options, timeZone: isKnownZone(timeZone) ? timeZone : DEFAULT_TIMEZONE });

// `YYYY-MM-DD` of an instant in the zone; build once, call per instant.
export const localDateFormatter = (timeZone: string): ((at: number) => string) => {
  const format = zoneFormatter("en-CA", timeZone, { year: "numeric", month: "2-digit", day: "2-digit" });
  return (at) => format.format(at);
};
