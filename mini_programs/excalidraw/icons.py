"""Built-in hand-drawn / flat-color SVG illustrations for Excalidraw cards.

Includes curated 64x64 icons plus 731 MIT-licensed folk-art SVGs bundled in
`naive_icons/` so every newly installed instance works offline out of the box.
"""

import os
import re

_NAIVE_ICONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "naive_icons")
_NAIVE_CACHE: dict[str, str] = {}

ICONS = {
    "brain": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M24 14c-6 0-10 4-10 10 0 2 .6 3.8 1.6 5.3C13 31 11.5 34 11.5 37.5c0 5.5 4.2 9.8 9.5 10.3V50c0 2.2 1.8 4 4 4h5V14h-6z" fill="#e5dbff" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M40 14c6 0 10 4 10 10 0 2-.6 3.8-1.6 5.3 2.6 1.7 4.1 4.7 4.1 8.2 0 5.5-4.2 9.8-9.5 10.3V50c0 2.2-1.8 4-4 4h-5V14h6z" fill="#d0bfff" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M22 24c3 0 5 2 5 4.5M20 35c3.5 0 6 2.2 6 5M42 24c-3 0-5 2-5 4.5M44 35c-3.5 0-6 2.2-6 5" fill="none" stroke="#1e1e1e" stroke-width="2.2" stroke-linecap="round"/>'
        '<circle cx="32" cy="10" r="3" fill="#ffd43b" stroke="#1e1e1e" stroke-width="2"/>'
        '</svg>'
    ),
    "robot": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<line x1="32" y1="8" x2="32" y2="17" stroke="#1e1e1e" stroke-width="2.5" stroke-linecap="round"/>'
        '<circle cx="32" cy="7" r="3.5" fill="#ff922b" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<rect x="14" y="17" width="36" height="30" rx="8" fill="#a5d8ff" stroke="#1e1e1e" stroke-width="2.5"/>'
        '<rect x="20" y="25" width="24" height="10" rx="4" fill="#ffffff" stroke="#1e1e1e" stroke-width="2"/>'
        '<circle cx="26" cy="30" r="2.5" fill="#1971c2"/>'
        '<circle cx="38" cy="30" r="2.5" fill="#1971c2"/>'
        '<path d="M24 41h16" stroke="#1e1e1e" stroke-width="2.4" stroke-linecap="round"/>'
        '<rect x="9" y="27" width="5" height="11" rx="2.5" fill="#ffd43b" stroke="#1e1e1e" stroke-width="2"/>'
        '<rect x="50" y="27" width="5" height="11" rx="2.5" fill="#ffd43b" stroke="#1e1e1e" stroke-width="2"/>'
        '<path d="M22 47v7M42 47v7" stroke="#1e1e1e" stroke-width="2.5" stroke-linecap="round"/>'
        '</svg>'
    ),
    "rocket": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M32 8c9 8 13 20 12 32H20C19 28 23 16 32 8z" fill="#fff3bf" stroke="#1e1e1e" stroke-width="2.5" stroke-linejoin="round"/>'
        '<path d="M20 31l-9 7 3 8 7-4zM44 31l9 7-3 8-7-4z" fill="#ff8787" stroke="#1e1e1e" stroke-width="2.3" stroke-linejoin="round"/>'
        '<circle cx="32" cy="25" r="5.5" fill="#74c0fc" stroke="#1e1e1e" stroke-width="2.3"/>'
        '<path d="M26 40l2 12 4-5 4 5 2-12z" fill="#ffa94d" stroke="#1e1e1e" stroke-width="2.2" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "truck": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<rect x="7" y="18" width="32" height="24" rx="4" fill="#a5d8ff" stroke="#1e1e1e" stroke-width="2.4"/>'
        '<path d="M39 24h11l7 8v10H39V24z" fill="#ffd8a8" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M43 27h6l4 5h-10z" fill="#ffffff" stroke="#1e1e1e" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="18" cy="45" r="6" fill="#495057" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<circle cx="18" cy="45" r="2.2" fill="#dee2e6"/>'
        '<circle cx="48" cy="45" r="6" fill="#495057" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<circle cx="48" cy="45" r="2.2" fill="#dee2e6"/>'
        '<line x1="13" y1="26" x2="31" y2="26" stroke="#1e1e1e" stroke-width="2" stroke-linecap="round"/>'
        '<line x1="13" y1="32" x2="25" y2="32" stroke="#1e1e1e" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "lock": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M21 28v-7c0-6.1 4.9-11 11-11s11 4.9 11 11v7" fill="none" stroke="#1e1e1e" stroke-width="3" stroke-linecap="round"/>'
        '<rect x="14" y="28" width="36" height="26" rx="6" fill="#ffd43b" stroke="#1e1e1e" stroke-width="2.5"/>'
        '<circle cx="32" cy="39" r="4" fill="#1e1e1e"/>'
        '<path d="M32 42v6" stroke="#1e1e1e" stroke-width="3" stroke-linecap="round"/>'
        '</svg>'
    ),
    "chart": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<rect x="10" y="10" width="44" height="44" rx="6" fill="#fff9db" stroke="#1e1e1e" stroke-width="2.4"/>'
        '<rect x="17" y="34" width="7" height="13" rx="1.5" fill="#74c0fc" stroke="#1e1e1e" stroke-width="2"/>'
        '<rect x="28" y="26" width="7" height="21" rx="1.5" fill="#69db7c" stroke="#1e1e1e" stroke-width="2"/>'
        '<rect x="39" y="19" width="7" height="28" rx="1.5" fill="#ffa94d" stroke="#1e1e1e" stroke-width="2"/>'
        '<path d="M16 25l12-6 9 4 10-8" fill="none" stroke="#e03131" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "database": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M14 17v30c0 4.4 8.1 8 18 8s18-3.6 18-8V17" fill="#c3fae8" stroke="#1e1e1e" stroke-width="2.5"/>'
        '<ellipse cx="32" cy="17" rx="18" ry="7" fill="#63e6be" stroke="#1e1e1e" stroke-width="2.5"/>'
        '<path d="M14 27c0 4 8.1 7 18 7s18-3 18-7M14 37c0 4 8.1 7 18 7s18-3 18-7" fill="none" stroke="#1e1e1e" stroke-width="2.2"/>'
        '</svg>'
    ),
    "code": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<rect x="8" y="12" width="48" height="40" rx="6" fill="#e7f5ff" stroke="#1e1e1e" stroke-width="2.5"/>'
        '<path d="M8 22h48" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<circle cx="15" cy="17" r="2" fill="#ff6b6b"/>'
        '<circle cx="22" cy="17" r="2" fill="#ffd43b"/>'
        '<circle cx="29" cy="17" r="2" fill="#51cf66"/>'
        '<path d="M23 31l-7 6 7 6M41 31l7 6-7 6M35 29l-6 16" fill="none" stroke="#1971c2" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "book": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M10 15c7-2 15-1 22 4 7-5 15-6 22-4v34c-7-2-15-1-22 4-7-5-15-6-22-4V15z" fill="#fff3bf" stroke="#1e1e1e" stroke-width="2.5" stroke-linejoin="round"/>'
        '<line x1="32" y1="19" x2="32" y2="53" stroke="#1e1e1e" stroke-width="2.4"/>'
        '<path d="M16 25h10M16 32h10M38 25h10M38 32h10" stroke="#1e1e1e" stroke-width="2.1" stroke-linecap="round"/>'
        '</svg>'
    ),
    "map": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M8 17l16-5 16 6 16-5v34l-16 5-16-6-16 5V17z" fill="#d3f9d8" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<line x1="24" y1="12" x2="24" y2="46" stroke="#1e1e1e" stroke-width="2"/>'
        '<line x1="40" y1="18" x2="40" y2="52" stroke="#1e1e1e" stroke-width="2"/>'
        '<circle cx="32" cy="27" r="6" fill="#ff6b6b" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<circle cx="32" cy="27" r="2" fill="#ffffff"/>'
        '</svg>'
    ),
    "shop": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<rect x="12" y="26" width="40" height="26" rx="3" fill="#fff4e6" stroke="#1e1e1e" stroke-width="2.4"/>'
        '<path d="M8 26l5-13h38l5 13c0 3.5-3 6-6.5 6s-6-2.5-6-6c0 3.5-2.8 6-6 6s-5.5-2.5-5.5-6c0 3.5-2.8 6-6 6s-6-2.5-6-6c0 3.5-2.8 6-6 6S8 29.5 8 26z" fill="#ffa94d" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<rect x="26" y="36" width="12" height="16" rx="2" fill="#74c0fc" stroke="#1e1e1e" stroke-width="2.2"/>'
        '</svg>'
    ),
    "users": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<circle cx="24" cy="23" r="7.5" fill="#ffd8a8" stroke="#1e1e1e" stroke-width="2.3"/>'
        '<path d="M10 47c0-7.7 6.3-13 14-13s14 5.3 14 13z" fill="#74c0fc" stroke="#1e1e1e" stroke-width="2.3" stroke-linejoin="round"/>'
        '<circle cx="42" cy="26" r="6" fill="#ffdeeb" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<path d="M35 47c1-6 5.5-10 11-10 5.5 0 9.5 4 10 10z" fill="#b2f2bb" stroke="#1e1e1e" stroke-width="2.2" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "sparkle": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M32 8l5.5 16.5L54 30l-16.5 5.5L32 52l-5.5-16.5L10 30l16.5-5.5z" fill="#ffd43b" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M50 10l2 5 5 2-5 2-2 5-2-5-5-2 5-2z" fill="#ffa94d" stroke="#1e1e1e" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="14" cy="48" r="3.5" fill="#74c0fc" stroke="#1e1e1e" stroke-width="1.8"/>'
        '</svg>'
    ),
    "clock": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<circle cx="32" cy="34" r="20" fill="#e7f5ff" stroke="#1e1e1e" stroke-width="2.5"/>'
        '<circle cx="32" cy="34" r="15" fill="#ffffff" stroke="#1e1e1e" stroke-width="1.8"/>'
        '<path d="M32 23v11l8 5" fill="none" stroke="#e8590c" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M26 10h12" stroke="#1e1e1e" stroke-width="2.8" stroke-linecap="round"/>'
        '</svg>'
    ),
    "shield": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M32 9l19 7v15c0 12.5-8 21.5-19 25-11-3.5-19-12.5-19-25V16z" fill="#b2f2bb" stroke="#1e1e1e" stroke-width="2.5" stroke-linejoin="round"/>'
        '<path d="M23 32l6 6 12-12" fill="none" stroke="#1e1e1e" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "layers": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M32 10l22 10-22 10-22-10z" fill="#a5d8ff" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M10 31l22 10 22-10" fill="none" stroke="#1e1e1e" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M10 42l22 10 22-10" fill="none" stroke="#1e1e1e" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "box": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M32 10l21 10v24L32 54 11 44V20z" fill="#ffd8a8" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M11 20l21 10 21-10M32 30v24" fill="none" stroke="#1e1e1e" stroke-width="2.2" stroke-linejoin="round"/>'
        '<path d="M21 15l21 10" stroke="#1e1e1e" stroke-width="2"/>'
        '</svg>'
    ),
    "target": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<circle cx="32" cy="32" r="21" fill="#ffc9c9" stroke="#1e1e1e" stroke-width="2.4"/>'
        '<circle cx="32" cy="32" r="13" fill="#ffffff" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<circle cx="32" cy="32" r="5.5" fill="#e03131" stroke="#1e1e1e" stroke-width="2"/>'
        '<path d="M47 17L34 30" stroke="#1e1e1e" stroke-width="2.6" stroke-linecap="round"/>'
        '<path d="M45 11l2 6 6 2" fill="none" stroke="#1e1e1e" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "message": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M10 16c0-3.3 2.7-6 6-6h32c3.3 0 6 2.7 6 6v22c0 3.3-2.7 6-6 6H25l-10 9v-9h1c-3.3 0-6-2.7-6-6z" fill="#ffdeeb" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<circle cx="24" cy="27" r="2.8" fill="#1e1e1e"/>'
        '<circle cx="32" cy="27" r="2.8" fill="#1e1e1e"/>'
        '<circle cx="40" cy="27" r="2.8" fill="#1e1e1e"/>'
        '</svg>'
    ),
    "flame": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M33 8c3 9-3 13-1 20 2-3 5-5 7-8 5 6 8 12 8 19 0 9-6.7 16-15 16s-15-7-15-16c0-10 8-19 16-31z" fill="#ffa94d" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M32 34c3 4 5 7 5 11 0 3.5-2.2 6-5 6s-5-2.5-5-6c0-4 2-7 5-11z" fill="#fff3bf" stroke="#1e1e1e" stroke-width="2"/>'
        '</svg>'
    ),
    "server": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<rect x="12" y="10" width="40" height="13" rx="3" fill="#d0ebff" stroke="#1e1e1e" stroke-width="2.3"/>'
        '<rect x="12" y="26" width="40" height="13" rx="3" fill="#a5d8ff" stroke="#1e1e1e" stroke-width="2.3"/>'
        '<rect x="12" y="42" width="40" height="13" rx="3" fill="#e7f5ff" stroke="#1e1e1e" stroke-width="2.3"/>'
        '<circle cx="20" cy="16.5" r="2.2" fill="#51cf66"/>'
        '<circle cx="20" cy="32.5" r="2.2" fill="#ffd43b"/>'
        '<circle cx="20" cy="48.5" r="2.2" fill="#51cf66"/>'
        '<line x1="28" y1="16.5" x2="45" y2="16.5" stroke="#1e1e1e" stroke-width="2" stroke-linecap="round"/>'
        '<line x1="28" y1="32.5" x2="45" y2="32.5" stroke="#1e1e1e" stroke-width="2" stroke-linecap="round"/>'
        '<line x1="28" y1="48.5" x2="45" y2="48.5" stroke="#1e1e1e" stroke-width="2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "cloud": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M18 46h29c5.5 0 9.5-3.8 9.5-9 0-4.7-3.3-8.4-7.8-9-.8-7.4-7-13-14.7-13-6.5 0-12.1 4.1-14.1 10-5.4.8-9.4 5.1-9.4 10.6C10.5 41.5 14 46 18 46z" fill="#e7f5ff" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "terminal": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<rect x="8" y="12" width="48" height="40" rx="6" fill="#2b2d42" stroke="#1e1e1e" stroke-width="2.4"/>'
        '<path d="M18 25l8 7-8 7" fill="none" stroke="#69db7c" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>'
        '<line x1="30" y1="39" x2="45" y2="39" stroke="#74c0fc" stroke-width="2.8" stroke-linecap="round"/>'
        '</svg>'
    ),
    "workflow": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<rect x="8" y="10" width="18" height="14" rx="4" fill="#b2f2bb" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<rect x="38" y="10" width="18" height="14" rx="4" fill="#a5d8ff" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<rect x="23" y="40" width="18" height="14" rx="4" fill="#ffd8a8" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<path d="M17 24v8h15v8M47 24v8H32" fill="none" stroke="#1e1e1e" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>'
        '</svg>'
    ),
    "globe": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<circle cx="32" cy="32" r="22" fill="#d0ebff" stroke="#1e1e1e" stroke-width="2.4"/>'
        '<ellipse cx="32" cy="32" rx="10" ry="22" fill="none" stroke="#1e1e1e" stroke-width="2"/>'
        '<line x1="10" y1="32" x2="54" y2="32" stroke="#1e1e1e" stroke-width="2"/>'
        '<path d="M13 21h38M13 43h38" stroke="#1e1e1e" stroke-width="1.8"/>'
        '</svg>'
    ),
    "search": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<circle cx="28" cy="28" r="16" fill="#fff3bf" stroke="#1e1e1e" stroke-width="2.5"/>'
        '<circle cx="28" cy="28" r="9" fill="#ffffff" stroke="#1e1e1e" stroke-width="1.8"/>'
        '<line x1="40" y1="40" x2="54" y2="54" stroke="#1e1e1e" stroke-width="4" stroke-linecap="round"/>'
        '</svg>'
    ),
    "plug": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M24 10v11M40 10v11" stroke="#1e1e1e" stroke-width="3" stroke-linecap="round"/>'
        '<path d="M17 21h30v12c0 8.3-6.7 15-15 15s-15-6.7-15-15V21z" fill="#ffd43b" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<line x1="32" y1="48" x2="32" y2="57" stroke="#1e1e1e" stroke-width="3" stroke-linecap="round"/>'
        '</svg>'
    ),
    "doc": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M16 10h22l10 10v34H16V10z" fill="#ffffff" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M38 10v10h10" fill="#e9ecef" stroke="#1e1e1e" stroke-width="2.2" stroke-linejoin="round"/>'
        '<line x1="23" y1="28" x2="41" y2="28" stroke="#1971c2" stroke-width="2.2" stroke-linecap="round"/>'
        '<line x1="23" y1="36" x2="41" y2="36" stroke="#495057" stroke-width="2.2" stroke-linecap="round"/>'
        '<line x1="23" y1="44" x2="34" y2="44" stroke="#495057" stroke-width="2.2" stroke-linecap="round"/>'
        '</svg>'
    ),
    "bell": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">'
        '<path d="M32 10c-9 0-15 6.5-15 15v12l-5 7h40l-5-7V25c0-8.5-6-15-15-15z" fill="#ffec99" stroke="#1e1e1e" stroke-width="2.4" stroke-linejoin="round"/>'
        '<path d="M26 44c0 3.3 2.7 6 6 6s6-2.7 6-6" fill="#ffa94d" stroke="#1e1e1e" stroke-width="2.2"/>'
        '<circle cx="46" cy="18" r="5" fill="#ff6b6b" stroke="#1e1e1e" stroke-width="1.8"/>'
        '</svg>'
    ),
}

ICON_ALIASES = {
    "bot": "robot",
    "sparkles": "sparkle",
    "ai": "brain",
    "file": "doc",
    "document": "doc",
    "network": "globe",
    "api": "plug",
    "mcp": "plug",
    "pipeline": "workflow",
    "db": "database",
}


def _load_naive_icon(key: str):
    """Load an SVG from the bundled `naive_icons/` directory if present."""
    if not re.fullmatch(r"[a-z0-9-]+", key):
        return None
    if key in _NAIVE_CACHE:
        return _NAIVE_CACHE[key]
    svg_path = os.path.join(_NAIVE_ICONS_DIR, f"{key}.svg")
    if os.path.isfile(svg_path):
        with open(svg_path, "r", encoding="utf-8") as f:
            content = f.read().strip()
        _NAIVE_CACHE[key] = content
        return content
    return None


def get_icon_svg(name: str):
    """Return built-in SVG markup for an icon name, alias, or bundled naive-icon."""
    if not name or not isinstance(name, str):
        return None
    raw_key = name.strip().lower().replace("_", "-")
    aliased = ICON_ALIASES.get(raw_key, raw_key)
    if aliased in ICONS:
        return ICONS[aliased]
    return _load_naive_icon(aliased) or _load_naive_icon(raw_key)


def list_icons() -> list:
    """Return sorted list of all built-in + bundled naive-icons names."""
    names = set(ICONS.keys())
    if os.path.isdir(_NAIVE_ICONS_DIR):
        for fname in os.listdir(_NAIVE_ICONS_DIR):
            if fname.endswith(".svg"):
                names.add(fname[:-4])
    return sorted(names)

