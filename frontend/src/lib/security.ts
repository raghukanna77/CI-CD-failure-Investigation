/** URL and content-safety helpers.
 *
 * The backend already strips control characters and redacts secrets, but the
 * frontend never trusts log text as markup and only links to approved hosts.
 */

const GITHUB_HOSTS = new Set(["github.com", "www.github.com"]);
const AVATAR_HOSTS = new Set(["avatars.githubusercontent.com"]);

export function safeGitHubUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:") return null;
    if (!GITHUB_HOSTS.has(url.hostname)) return null;
    return url.toString();
  } catch {
    return null;
  }
}

export function safeAvatarUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:") return null;
    if (!AVATAR_HOSTS.has(url.hostname)) return null;
    return url.toString();
  } catch {
    return null;
  }
}

export function safeGitHubInstallUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if (url.protocol !== "https:") return null;
    if (!GITHUB_HOSTS.has(url.hostname)) return null;
    return url.toString();
  } catch {
    return null;
  }
}
