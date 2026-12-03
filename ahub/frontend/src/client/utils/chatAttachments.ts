type Attachment = Record<string, unknown>;

const IMAGE_NAME_RE = /\.(png|jpe?g|gif|webp|bmp|svg|avif|heic|heif|tiff?)$/i;
export const VIDEO_NAME_RE = /\.(mp4|webm|ogg|mov|m4v)$/i;

export function isProtectedUploadUrl(url: string): boolean {
  return url.startsWith("/uploads/") || url.startsWith("/api/uploads/");
}

export function isVideoAttachment(attachment: Attachment): boolean {
  const kind = String(attachment.kind || "").toLowerCase();
  const type = String(attachment.type || attachment.mime || "").toLowerCase();
  const name = String(attachment.name || attachment.path || attachment.url || "").toLowerCase();
  return kind === "video" || type.startsWith("video/") || VIDEO_NAME_RE.test(name);
}

export function readFileAsAttachment(
  file: File
): Promise<{
  name: string;
  path: string;
  content: string;
  size: number;
  type: string;
  encoding: "utf8" | "base64";
}> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    const isText =
      file.type.startsWith("text/") ||
      /\.(ts|tsx|js|jsx|json|md|txt|css|html|xml|yaml|yml|sh|py|java|go|rs|c|cpp|h|hpp)$/i.test(
        file.name
      );

    if (isText) {
      reader.onload = (e) =>
        resolve({
          name: file.name,
          path: (file as any).webkitRelativePath || file.name,
          content: e.target?.result as string,
          size: file.size,
          type: file.type,
          encoding: "utf8",
        });
      reader.onerror = reject;
      reader.readAsText(file);
    } else {
      reader.onload = (e) => {
        const result = String(e.target?.result || "");
        const base64 = result.includes(",") ? result.split(",")[1] : result;
        resolve({
          name: file.name,
          path: (file as any).webkitRelativePath || file.name,
          content: base64,
          size: file.size,
          type: file.type,
          encoding: "base64",
        });
      };
      reader.onerror = reject;
      reader.readAsDataURL(file);
    }
  });
}

function asAttachments(value: unknown): Attachment[] {
  return Array.isArray(value)
    ? value.filter((item): item is Attachment => !!item && typeof item === "object")
    : [];
}

export function getMessageAttachments(message: unknown): Attachment[] {
  if (!message || typeof message !== "object") return [];
  const { attachments, files } = message as {
    attachments?: unknown;
    files?: unknown;
  };
  const savedAttachments = asAttachments(attachments);
  return savedAttachments.length > 0 ? savedAttachments : asAttachments(files);
}

export function isImageAttachment(attachment: Attachment): boolean {
  const kind = String(attachment.kind || "").toLowerCase();
  const type = String(attachment.type || attachment.mime || "").toLowerCase();
  const name = String(attachment.name || attachment.path || attachment.url || "").toLowerCase();
  return kind === "image" || type.startsWith("image/") || IMAGE_NAME_RE.test(name);
}

function imageMimeFromName(name: string): string {
  const extension = name.split(".").pop()?.toLowerCase();
  switch (extension) {
    case "jpg":
    case "jpeg":
      return "image/jpeg";
    case "gif":
      return "image/gif";
    case "webp":
      return "image/webp";
    case "bmp":
      return "image/bmp";
    case "svg":
      return "image/svg+xml";
    case "avif":
      return "image/avif";
    case "heic":
      return "image/heic";
    case "heif":
      return "image/heif";
    case "tif":
    case "tiff":
      return "image/tiff";
    default:
      return "image/png";
  }
}

export function attachmentResourceUrl(attachment: Attachment): string {
  const url = String(attachment.url || "");
  if (url) return url;

  const content = String(attachment.content || "");
  if (content.startsWith("data:")) return content;
  if (
    !content ||
    String(attachment.encoding || "").toLowerCase() !== "base64" ||
    !isImageAttachment(attachment)
  ) {
    return "";
  }

  const mime = String(attachment.type || attachment.mime || "") ||
    imageMimeFromName(String(attachment.name || attachment.path || ""));
  return `data:${mime};base64,${content}`;
}
