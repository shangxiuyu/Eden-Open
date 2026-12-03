import os
import asyncio
from typing import Dict, Any, List, Optional
import requests
from bs4 import BeautifulSoup
import urllib.parse

def _sync_search(query: str):
    try:
        # Use Yahoo Search - more reliable for simple scraping
        encoded_query = urllib.parse.quote_plus(query)
        url = f"https://search.yahoo.com/search?p={encoded_query}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
        }
        
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.text, 'html.parser')
        results = []
        
        # Yahoo results are in 'div' with class 'algo' or 'dd'
        for res in soup.find_all('div', class_='algo'):
            title_tag = res.find('h3')
            link_tag = res.find('a')
            
            if not link_tag:
                continue
                
            title = title_tag.get_text(strip=True) if title_tag else link_tag.get_text(strip=True)
            raw_url = link_tag.get('href', '')
            
            # Extract actual URL from Yahoo redirect if possible
            actual_url = raw_url
            if "RU=" in raw_url:
                try:
                    parts = raw_url.split("RU=")
                    if len(parts) > 1:
                        target = parts[1].split("/")[0]
                        actual_url = urllib.parse.unquote(target)
                except:
                    pass
            
            snippet_tag = res.find('div', class_='compText') or res.find('p')
            snippet = snippet_tag.get_text(strip=True) if snippet_tag else ""
            
            results.append({"title": title, "href": actual_url, "body": snippet})
            if len(results) >= 5:
                break
        
        if not results:
            print(f"[Crawler] No results found for query: {query}. URL: {url}")
            
        return results
    except Exception as e:
        print(f"[Crawler] Search Error (query: {query}): {e}")
        return []

async def search_web(query: str):
    """
    Searches the web using DuckDuckGo.
    """
    try:
        loop = asyncio.get_running_loop()
        results = await loop.run_in_executor(None, _sync_search, query)
            
        if not results:
            return "No results found."
            
        formatted = ""
        for i, res in enumerate(results, 1):
            formatted += f"{i}. {res.get('title')} - {res.get('href')}\n   {res.get('body')}\n"
            
        return formatted
    except Exception as e:
        return f"Error executing search: {str(e)}"

DEFINED_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Search the web for information (e.g. find github repos)",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "The search query"}
                },
                "required": ["query"]
            }
        }
    }
]

TOOL_FUNCTIONS = {
    "search_web": search_web
}
