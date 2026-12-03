import json
import re
from typing import List, Dict, Any, Optional

class JsonStreamParser:
    """
    Parses a stream of text that may contain one or more JSON objects,
    possibly fragmented across chunks.
    """
    def __init__(self):
        self.buffer = ""

    def parse(self, chunk: str) -> List[Dict[str, Any]]:
        self.buffer += chunk
        results = []
        
        while self.buffer:
            # 1. Use regex to find the first potential JSON object start '{'
            # This helps skip ANSI escape codes and other terminal noise
            match = re.search(r'\{', self.buffer)
            if not match:
                # No JSON start found. If buffer is huge, clear it cautiously.
                if len(self.buffer) > 20000:
                    self.buffer = self.buffer[-1000:]
                break
            
            # Move buffer to the start of the detected JSON
            start_idx = match.start()
            self.buffer = self.buffer[start_idx:]

            # 2. Match braces to find the end of the object
            depth = 0
            found_end = -1
            in_string = False
            escape = False
            
            for i, char in enumerate(self.buffer):
                if escape:
                    escape = False
                    continue
                if char == '\\':
                    escape = True
                    continue
                if char == '"':
                    in_string = not in_string
                    continue
                
                if not in_string:
                    if char == '{':
                        depth += 1
                    elif char == '}':
                        depth -= 1
                        if depth == 0:
                            found_end = i + 1
                            break
            
            if found_end != -1:
                json_str = self.buffer[:found_end]
                try:
                    # Try to load the extracted string
                    data = json.loads(json_str)
                    results.append(data)
                    self.buffer = self.buffer[found_end:]
                except json.JSONDecodeError:
                    # If this failed, it might have been a false start inside an ANSI sequence or similar.
                    # Skip the first character and try again.
                    self.buffer = self.buffer[1:]
            else:
                # No complete JSON object yet in the current buffer
                break
                
        return results

class RawTextParser:
    """
    Simple parser that returns text as is, or optionally splits by lines.
    """
    def __init__(self, line_based: bool = False):
        self.line_based = line_based
        self.buffer = ""

    def parse(self, chunk: str) -> List[str]:
        # Strip ANSI escape codes
        ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
        chunk = ansi_escape.sub('', chunk)

        if not self.line_based:
            return [chunk]
            
        self.buffer += chunk
        lines = self.buffer.split("\n")
        # Keep the last partial line in the buffer
        self.buffer = lines[-1]
        # Return all complete lines (even empty ones if they were explicitly \n)
        return [l for l in lines[:-1]]
