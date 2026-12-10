// Source attribution required by data providers' terms.
//
// Remotive (remotive.com/api-documentation): every listing must name Remotive as the source
// and link back to the job's Remotive URL.
// OpenStreetMap data is ODbL-licensed: credit "© OpenStreetMap contributors".

export const OSM_COPYRIGHT_URL = "https://www.openstreetmap.org/copyright";

function hostOf(url?: string | null): string {
  if (!url) return "";
  try {
    return new URL(url).hostname.toLowerCase();
  } catch {
    return "";
  }
}

export function isRemotiveJob(job: { application_url?: string | null; source_platform?: string | null }): boolean {
  const host = hostOf(job.application_url);
  return host === "remotive.com" || host.endsWith(".remotive.com") || /remotive/i.test(job.source_platform ?? "");
}

// Google Maps Platform: show "Google Maps" attribution and link to the place's Maps listing.
export function isGoogleRecord(record: { original_source_url?: string | null }): boolean {
  const url = (record.original_source_url ?? "").toLowerCase();
  return url.includes("maps.google.") || url.includes("google.com/maps");
}

export function isOsmRecord(record: { original_source_url?: string | null }): boolean {
  const host = hostOf(record.original_source_url);
  return host === "openstreetmap.org" || host.endsWith(".openstreetmap.org");
}
