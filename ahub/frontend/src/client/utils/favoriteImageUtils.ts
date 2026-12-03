/**
 * Shared image utilities for favorites — used by both TimelinePage and FavoritePicker.
 */

export function isRenderableImageSrc(src: unknown): src is string {
  return typeof src === "string" && /^(https?:|\/|data:image)/.test(src);
}

export function isImageSnapshot(file: any): boolean {
  const content = String(file?.content || "");
  const type = String(file?.type || "");
  const encoding = String(file?.encoding || "").toLowerCase();
  return isRenderableImageSrc(content) || (encoding === "base64" && type.startsWith("image/"));
}

export function collectFavoriteItemImages(item: any): string[] {
  const sources = [
    ...(Array.isArray(item?.images) ? item.images : []),
    ...((Array.isArray(item?.files) ? item.files : []).filter(isImageSnapshot).map((file: any) => file.content)),
  ].filter(isRenderableImageSrc);
  return Array.from(new Set(sources)).slice(0, 6);
}

export function collectFavoriteImages(favorite: any): string[] {
  const items = Array.isArray(favorite?.items) ? favorite.items : [];
  const sources = [
    ...(Array.isArray(favorite?.images) ? favorite.images : []),
    ...items.flatMap((item: any) => collectFavoriteItemImages(item)),
    ...((Array.isArray(favorite?.files) ? favorite.files : []).filter(isImageSnapshot).map((file: any) => file.content)),
  ].filter(isRenderableImageSrc);
  return Array.from(new Set(sources)).slice(0, 3);
}
