import type { LineId } from "./railMap";

const acronyms = new Set(["DFW", "EBJ", "LBJ", "MLK", "SMU", "TC", "TRE", "UNT", "UT", "VA"]);
const lowercaseWords = new Set(["and", "of", "the"]);

export function formatTransitName(name: string): string {
  return name.replace(/[\p{L}\p{N}][\p{L}\p{N}\p{M}'’]*/gu, (word, offset: number) => {
    const uppercase = word.toUpperCase();
    if (acronyms.has(uppercase)) return uppercase;
    const lowercase = word.toLowerCase();
    if (/^\d+(st|nd|rd|th)$/.test(lowercase) || (offset > 0 && lowercaseWords.has(lowercase))) {
      return lowercase;
    }
    return lowercase.charAt(0).toUpperCase() + lowercase.slice(1);
  });
}

const directions: Record<string, string> = {
  N: "Northbound", NORTH: "Northbound",
  S: "Southbound", SOUTH: "Southbound",
  E: "Eastbound", EAST: "Eastbound",
  W: "Westbound", WEST: "Westbound"
};

export function parseHeadsign(headsign: string | null, route: LineId | undefined): {
  destination: string;
  direction?: string;
} {
  if (!headsign) return { destination: "Destination unavailable" };

  // DART uses both direction–line–destination and line–direction–destination.
  // Keep the entire suffix, including any dashes that are part of the destination.
  const match = headsign.match(/^(.+?)\s+-\s*(.+?)\s+-\s*(\S.*)$/);
  if (match && route) {
    const [, first, second, destination] = match;
    const firstToken = first.trim().toUpperCase();
    const secondToken = second.trim().toUpperCase();
    const lineMatches = (token: string) => token === route || token === `${route} LINE`;
    const direction = lineMatches(firstToken) ? directions[secondToken]
      : lineMatches(secondToken) ? directions[firstToken] : undefined;
    if (direction) return { destination: formatTransitName(destination), direction };
  }

  return { destination: headsign };
}
