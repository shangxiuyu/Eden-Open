from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, AsyncGenerator, Union
from dataclasses import dataclass, field

@dataclass
class ProviderMessage:
    role: str
    # str for plain text, or a list of OpenAI multimodal parts (text/image_url).
    content: Optional[Union[str, list]] = None
    name: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None
    # A prior assistant turn's chain of thought. Some vendors (DeepSeek) require
    # this echoed back verbatim on the next request or they refuse the call --
    # see OpenAIProvider._format_messages and local_model_gateway.responses_request_to_chat.
    reasoning_content: Optional[str] = None

@dataclass
class CompletionEvent:
    type: str  # "text_delta", "thinking_delta", "tool_call", "done", "error"
    content: str = ""
    index: int = 0
    tool_call: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    # Token usage, carried on the terminal "done" event when the provider
    # reports it (e.g. {"prompt_tokens", "completion_tokens", "total_tokens"}).
    # None when the backend/proxy doesn't return usage — billing tolerates that.
    usage: Optional[Dict[str, Any]] = None
    # The upstream's own finish reason ("stop", "length", "tool_calls"), also on
    # the terminal "done" event. Anthropic's `stop_reason` cannot be told apart
    # for `max_tokens` without it.
    finish_reason: Optional[str] = None

class BaseProvider(ABC):
    """
    Base class for all LLM providers in Ahub.
    """
    @abstractmethod
    async def chat(self, 
                   model: str, 
                   messages: List[ProviderMessage], 
                   tools: Optional[List[Dict[str, Any]]] = None,
                   **kwargs) -> Dict[str, Any]:
        """Non-streaming completion."""
        pass

    @abstractmethod
    async def stream(self, 
                     model: str, 
                     messages: List[ProviderMessage], 
                     tools: Optional[List[Dict[str, Any]]] = None,
                     **kwargs) -> AsyncGenerator[CompletionEvent, None]:
        """Streaming completion."""
        pass
