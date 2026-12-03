"""
MiniMax TTS (Text-to-Speech) Provider
API Docs: https://www.minimaxi.chat/document/T2A
"""
import os
import httpx
from typing import Optional

TTS_ENDPOINT = "https://api.minimax.chat/v1/t2a_v2"


class MinimaxTTSProvider:
    """MiniMax TTS provider for text-to-speech generation."""

    def __init__(self, api_key: str, group_id: str):
        self.api_key = api_key
        self.group_id = group_id

    async def speech(
        self,
        text: str,
        model: str = "speech-02",
        voice: str = "male-qn-qingse",
        speed: float = 1.0,
        vol: float = 1.0,
        pitch: float = 0.0,
        format: str = "mp3",
        timeout: float = 60.0,
    ) -> bytes:
        """
        Generate speech from text.

        Args:
            text: Text to synthesize (max ~1000 chars)
            model: Model to use (speech-02, speech-02-hd, etc.)
            voice: Voice ID (male-qn-qingse, female-qn-qingse, etc.)
            speed: Speech rate (0.5-2.0)
            vol: Volume (0.5-2.0)
            pitch: Pitch adjustment (-12 to 12)
            format: Output format (mp3, wav, flac)
            timeout: Request timeout in seconds

        Returns:
            Audio data as bytes
        """
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "model": model,
            "text": text,
            "stream": False,
            "voice_setting": {
                "voice_id": voice,
                "speed": speed,
                "vol": vol,
                "pitch": pitch,
            },
            "audio_setting": {
                "format": format,
            },
        }

        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                TTS_ENDPOINT,
                headers=headers,
                json=payload,
            )

        if response.status_code != 200:
            raise Exception(f"MiniMax TTS error: {response.status_code} - {response.text}")

        # Response is audio binary data
        return response.content


# -----------------------------------------------------------------------------
# Supported voices for reference
# -----------------------------------------------------------------------------
VOICES = {
    # Male voices
    "male-qn-qingse": "Male - Clear (male-qn-qingse)",
    "male-tianmei": "Male - Sweet (male-tianmei)",
    "male-yunyang": "Male - Professional (male-yunyang)",
    # Female voices
    "female-tianmei": "Female - Sweet (female-tianmei)",
    "female-yunyang": "Female - Professional (female-yunyang)",
    "female-qingse": "Female - Clear (female-qingse)",
}

# -----------------------------------------------------------------------------
# Factory helper
# -----------------------------------------------------------------------------
def create_tts_provider() -> MinimaxTTSProvider:
    """Create TTS provider from environment variables."""
    api_key = os.environ.get("MINIMAX_API_KEY")
    group_id = os.environ.get("MINIMAX_GROUP_ID")

    if not api_key or not group_id:
        raise ValueError("MINIMAX_API_KEY and MINIMAX_GROUP_ID must be set")

    return MinimaxTTSProvider(api_key=api_key, group_id=group_id)
