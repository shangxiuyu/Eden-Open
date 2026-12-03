export interface FileReference {
  path: string;
  line?: number;
  column?: number;
}

const FILE_LOCATION_SUFFIX = /^(.*?)(?::(\d+)(?::(\d+))?|#L(\d+)(?::(\d+))?)$/i;

function hasFileExtension(path: string): boolean {
  const name = path.replace(/[/\\]+$/, "").split(/[/\\]/).pop() || "";
  return /^(?:\.[^./\\]+|.+\.[^./\\]+)$/u.test(name);
}

/**
 * Separates source-location suffixes commonly emitted by coding agents from
 * their actual file paths. Only paths with a filename extension are split, so
 * prose such as "P0:218" remains untouched.
 */
export function parseFileReference(value: string): FileReference {
  const path = value.trim();
  const match = path.match(FILE_LOCATION_SUFFIX);
  if (!match || !hasFileExtension(match[1])) return { path };

  const line = Number(match[2] || match[4]);
  const columnValue = match[3] || match[5];
  const column = columnValue ? Number(columnValue) : undefined;

  return {
    path: match[1],
    line: Number.isFinite(line) ? line : undefined,
    column: Number.isFinite(column) ? column : undefined,
  };
}
