"""
MiniMax Music Generation Provider
API Docs: https://platform.minimaxi.com/docs/api-reference/music-generation
"""
import os
import asyncio
import base64
import httpx
from typing import Optional, Literal

MUSIC_ENDPOINT = "https://api.minimaxi.com/v1/music_generation"
STATUS_ENDPOINT = "https://api.minimaxi.com/v1/music_generation/result"


class MiniMaxMusicProvider:
    """MiniMax music generation provider (async polling)."""

    def __init__(self, api_key: str, group_id: str):
        self.api_key = api_key
        self.group_id = group_id

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def generate(
        self,
        prompt: str,
        model: str = "music-2.6",
        lyrics: Optional[str] = None,
        is_instrumental: bool = False,
        output_format: Literal["url", "hex"] = "url",
        timeout: float = 120.0,
        poll_interval: float = 2.0,
        max_wait: float = 300.0,
    ) -> dict:
        """
        Generate music (async - polls until ready).

        Args:
            prompt: Music description (style, mood, scene)
            model: Model to use (music-2.6, music-cover)
            lyrics: Song lyrics with \\n line breaks (for singing songs)
            is_instrumental: Generate instrumental only (no vocals)
            output_format: Return format - "url" (URL) or "hex" (raw bytes via hex)
            timeout: HTTP request timeout in seconds
            poll_interval: Seconds between status checks
            max_wait: Max seconds to wait for generation

        Returns:
            dict with keys:
                - status: "completed" or "processing"
                - audio_url: URL to the generated audio (if output_format=url)
                - audio_hex: hex-encoded audio bytes (if output_format=hex)
                - task_id: Task ID for this generation

        Raises:
            Exception if generation fails or times out
        """
        # 1. Submit generation task
        payload = {
            "model": model,
            "prompt": prompt,
            "is_instrumental": is_instrumental,
            "output_format": output_format,
        }
        if lyrics:
            payload["lyrics"] = lyrics

        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                MUSIC_ENDPOINT,
                headers=self._headers(),
                json=payload,
            )

        if resp.status_code != 200:
            raise Exception(f"MiniMax Music error: {resp.status_code} - {resp.text}")

        data = resp.json()
        base_resp = data.get("base_resp", {})
        if base_resp.get("status_code", 0) != 0:
            raise Exception(f"MiniMax Music API error: {base_resp.get('status_msg')}")

        task_info = data.get("data", {})
        task_id = task_info.get("task_id")
        status = task_info.get("status")

        if status == 2:
            # Already done (rare)
            return self._parse_result(task_info, output_format)

        # 2. Poll until done
        start_time = asyncio.get_event_loop().time()
        while (asyncio.get_event_loop().time() - start_time) < max_wait:
            await asyncio.sleep(poll_interval)

            status_info = await self._check_status(task_id, timeout)
            status = status_info.get("status")
            if status == 2:
                return self._parse_result(status_info, output_format)

        raise Exception(f"Music generation timed out after {max_wait}s")

    async def _check_status(self, task_id: str, timeout: float) -> dict:
        """Check generation status."""
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(
                f"{STATUS_ENDPOINT}?task_id={task_id}",
                headers=self._headers(),
            )
        if resp.status_code != 200:
            raise Exception(f"Status check error: {resp.status_code} - {resp.text}")
        return resp.json().get("data", {})

    def _parse_result(self, data: dict, output_format: str) -> dict:
        """Parse completed result."""
        result = {"status": "completed", "task_id": data.get("task_id")}

        if output_format == "url":
            result["audio_url"] = data.get("audio_url")
        else:
            hex_data = data.get("audio")
            if hex_data:
                result["audio_hex"] = hex_data
                result["audio_bytes"] = bytes.fromhex(hex_data)

        return result


# -----------------------------------------------------------------------------
# Factory helper
# -----------------------------------------------------------------------------
def create_music_provider() -> MiniMaxMusicProvider:
    """Create music provider from environment variables."""
    api_key = os.environ.get("MINIMAX_API_KEY")
    group_id = os.environ.get("MINIMAX_GROUP_ID")

    if not api_key or not group_id:
        raise ValueError("MINIMAX_API_KEY and MINIMAX_GROUP_ID must be set")

    return MiniMaxMusicProvider(api_key=api_key, group_id=group_id)