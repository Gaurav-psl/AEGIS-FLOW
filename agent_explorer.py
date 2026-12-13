import os
import re
import json
import time
import zlib
import struct
import base64
import hashlib
import pathlib
from urllib.parse import urljoin
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select
from selenium.webdriver.common.action_chains import ActionChains


def normalize_url(raw_url, base_url=None):
    """Normalize user or LLM-supplied URLs so Selenium driver.get() always receives a valid scheme."""
    cleaned = (raw_url or "").strip().strip('"').strip("'")
    if not cleaned:
        raise ValueError("URL cannot be empty.")

    # Handle relative path during navigation actions when current page URL is known
    if base_url and cleaned.startswith("/") and not cleaned.startswith("//"):
        return urljoin(base_url, cleaned)

    # Windows local path (e.g. C:\path\file.html or C:/path/file.html)
    if re.match(r"^[a-zA-Z]:[\\/]", cleaned):
        return pathlib.Path(cleaned).resolve().as_uri()

    # Already has a valid browser URL scheme (http://, https://, file://, about:, data:)
    if re.match(r"^(?:https?|file)://|^(?:about|data):", cleaned, re.IGNORECASE):
        return cleaned

    if cleaned.startswith("//"):
        return "https:" + cleaned

    # Bare localhost / IP defaults to http://, public domains default to https://
    if re.match(r"^(localhost|\d{1,3}(?:\.\d{1,3}){3})(:\d+)?(/|$)", cleaned, re.IGNORECASE):
        return "http://" + cleaned
    return "https://" + cleaned


def _normalize_provider(provider):
    p = (provider or "gemini").strip().lower()
    if "compatible" in p or p == "custom":
        return "openai_compatible"
    if "anthropic" in p or "claude" in p:
        return "anthropic"
    if "openai" in p:
        return "openai"
    return "gemini"


def _make_probe_image_b64(width=64, height=64):
    """Create a tiny valid RGB red PNG in base64 using only stdlib."""
    def _chunk(chunk_type, data):
        chunk = chunk_type + data
        return struct.pack("!I", len(data)) + chunk + struct.pack("!I", zlib.crc32(chunk) & 0xFFFFFFFF)

    ihdr = struct.pack("!IIBBBBB", width, height, 8, 2, 0, 0, 0)
    row = b"\x00" + (b"\xff\x00\x00" * width)
    raw_data = row * height
    idat = zlib.compress(raw_data)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    return base64.b64encode(png_bytes).decode("ascii")


def _extract_json(text):
    """Parse JSON from raw text, stripping markdown code fences or surrounding prose if present."""
    cleaned = (text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start:end + 1])
        raise


class AgentExplorer:
    def __init__(self, api_key="", provider="gemini", model=None, run_data_dir=None, base_url=None, supports_image=True):
        self.api_key = (api_key or "").strip()
        self.provider = _normalize_provider(provider)
        self.base_url = base_url.strip().rstrip("/") if base_url and base_url.strip() else None
        self.supports_image = supports_image
        if model and model.strip():
            self.model = model.strip()
        else:
            defaults = {
                "gemini": "gemini-3.5-flash",
                "openai": "gpt-4o-mini",
                "anthropic": "claude-sonnet-4-20250514",
                "openai_compatible": "",
            }
            self.model = defaults.get(self.provider, "gemini-3.5-flash")
            
        self.run_data_dir = run_data_dir or os.path.join(os.path.dirname(__file__), "run_data")
        os.makedirs(self.run_data_dir, exist_ok=True)
        
        self.driver = None
        self.history = []
        self.flow_steps = []
        self.status = "idle"
        self.current_url = ""
        self.log_messages = []
        self.no_progress_count = 0
        self.loop_warning = ""
        self.no_progress_actions = []
        
    def log(self, message):
        timestamp = time.strftime("%H:%M:%S")
        msg = f"[{timestamp}] {message}"
        print(msg)
        self.log_messages.append(msg)
        # Write to log file
        with open(os.path.join(self.run_data_dir, "agent.log"), "a", encoding="utf-8") as f:
            f.write(msg + "\n")
            
    def init_driver(self, headless=True):
        self.log("Initializing WebDriver...")
        chrome_options = Options()
        if headless:
            chrome_options.add_argument("--headless")
        chrome_options.add_argument("--no-sandbox")
        chrome_options.add_argument("--disable-dev-shm-usage")
        chrome_options.add_argument("--window-size=1280,800")
        chrome_options.add_argument("--disable-gpu")
        
        self.driver = webdriver.Chrome(options=chrome_options)
        self.log("WebDriver initialized.")
        
    def cleanup(self):
        if self.driver:
            self.log("Quitting WebDriver...")
            self.driver.quit()
            self.driver = None
            
    def get_page_state(self):
        try:
            url = self.driver.current_url
            body_text = self.driver.execute_script("return document.body.innerText;")
            text_hash = hashlib.md5(body_text.encode('utf-8')).hexdigest()
            inputs_count = len(self.driver.find_elements(By.CSS_SELECTOR, "input, button, a, select, textarea"))
            return {
                "url": url,
                "text_hash": text_hash,
                "inputs_count": inputs_count
            }
        except Exception as e:
            self.log(f"Error getting page state: {e}")
            return {"url": "", "text_hash": "", "inputs_count": 0}
            
    @staticmethod
    def list_available_models(provider, api_key="", base_url=None):
        """Fetch available model IDs from the selected provider endpoint."""
        norm_provider = _normalize_provider(provider)
        key = (api_key or "").strip()
        clean_base = base_url.strip().rstrip("/") if base_url and base_url.strip() else None

        try:
            if norm_provider == "gemini":
                if not key:
                    return [], "API key is required to list Gemini models."
                res = requests.get(
                    f"https://generativelanguage.googleapis.com/v1beta/models?key={key}",
                    timeout=15,
                )
                res.raise_for_status()
                models = []
                for m in res.json().get("models", []):
                    methods = m.get("supportedGenerationMethods", [])
                    if "generateContent" in methods:
                        name = m.get("name", "")
                        if name.startswith("models/"):
                            name = name[len("models/"):]
                        if name:
                            models.append(name)
                return sorted(set(models)), None

            if norm_provider in ("openai", "openai_compatible"):
                endpoint = f"{clean_base or 'https://api.openai.com/v1'}/models"
                headers = {}
                if key:
                    headers["Authorization"] = f"Bearer {key}"
                res = requests.get(endpoint, headers=headers, timeout=15)
                res.raise_for_status()
                data = res.json()
                models = [m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
                return sorted(set(models)), None

            if norm_provider == "anthropic":
                if not key:
                    return [], "API key is required to list Anthropic models."
                res = requests.get(
                    "https://api.anthropic.com/v1/models",
                    headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                    timeout=15,
                )
                res.raise_for_status()
                models = [m["id"] for m in res.json().get("data", []) if isinstance(m, dict) and m.get("id")]
                return sorted(set(models)), None

            return [], f"Unsupported provider: {provider}"
        except Exception as e:
            return [], str(e)

    def _encode_image_b64(self, image_path):
        with open(image_path, "rb") as f:
            return base64.b64encode(f.read()).decode("ascii")

    def _invoke_raw_llm(self, prompt, image_b64=None, mime_type="image/png", expect_json=True):
        """Low-level multimodal/text invocation across Gemini, OpenAI, OpenAI-compatible, and Anthropic."""
        if not self.model:
            raise ValueError("Model name cannot be empty.")

        if self.provider == "gemini":
            if not self.api_key:
                raise ValueError("Gemini API key is required.")
            model_name = self.model[len("models/"):] if self.model.startswith("models/") else self.model
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={self.api_key}"
            parts = [{"text": prompt}]
            if image_b64:
                parts.append({"inlineData": {"mimeType": mime_type, "data": image_b64}})
            payload = {"contents": [{"parts": parts}]}
            if expect_json:
                payload["generationConfig"] = {"responseMimeType": "application/json"}

            res = requests.post(url, headers={"Content-Type": "application/json"}, json=payload, timeout=45)
            if not res.ok and expect_json and res.status_code == 400:
                # Gemma and some custom models on Gemini API do not support JSON mode (responseMimeType);
                # they return errors like "JSON mode is not enabled for models/gemma-..."
                payload.pop("generationConfig", None)
                res = requests.post(url, headers={"Content-Type": "application/json"}, json=payload, timeout=45)
            if not res.ok:
                raise RuntimeError(f"HTTP {res.status_code}: {res.text}")
            data = res.json()
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Empty Gemini response: {json.dumps(data)}")
            parts_out = candidates[0].get("content", {}).get("parts", [])
            return "\n".join([p.get("text", "") for p in parts_out if "text" in p])

        if self.provider in ("openai", "openai_compatible"):
            import openai
            client_kwargs = {"api_key": self.api_key or "not-needed"}
            if self.base_url:
                client_kwargs["base_url"] = self.base_url
            client = openai.OpenAI(**client_kwargs)

            system_instruction = "You are a web automation assistant. Follow instructions carefully."

            def _build_messages(include_system=True):
                if image_b64:
                    text_part = prompt if include_system else f"{system_instruction}\n\n{prompt}"
                    user_content = [
                        {"type": "text", "text": text_part},
                        {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{image_b64}"}},
                    ]
                else:
                    user_content = prompt if include_system else f"{system_instruction}\n\n{prompt}"
                if include_system:
                    return [
                        {"role": "system", "content": system_instruction},
                        {"role": "user", "content": user_content},
                    ]
                return [{"role": "user", "content": user_content}]

            use_system = True
            kwargs = {"model": self.model, "messages": _build_messages(include_system=True)}
            if expect_json:
                kwargs["response_format"] = {"type": "json_object"}

            for _ in range(3):
                try:
                    response = client.chat.completions.create(**kwargs)
                    return response.choices[0].message.content
                except Exception as e:
                    err_str = str(e).lower()
                    retried = False
                    # Gemma and several open models reject system/developer instructions
                    if use_system and any(tok in err_str for tok in ("developer instruction", "system", "role")):
                        use_system = False
                        kwargs["messages"] = _build_messages(include_system=False)
                        retried = True
                    # Many open/Gemma models reject response_format={"type": "json_object"}
                    if "response_format" in kwargs and any(
                        tok in err_str for tok in ("response_format", "json_object", "json mode", "structured", "not enabled", "unsupported")
                    ):
                        kwargs.pop("response_format", None)
                        retried = True
                    if not retried:
                        raise
            raise RuntimeError("LLM call failed after compatibility fallbacks.")

        if self.provider == "anthropic":
            if not self.api_key:
                raise ValueError("Anthropic API key is required.")
            url = f"{self.base_url or 'https://api.anthropic.com/v1'}/messages"
            content = []
            if image_b64:
                content.append({
                    "type": "image",
                    "source": {"type": "base64", "media_type": mime_type, "data": image_b64},
                })
            content.append({"type": "text", "text": prompt})
            payload = {
                "model": self.model,
                "max_tokens": 1024,
                "messages": [{"role": "user", "content": content}],
            }
            res = requests.post(
                url,
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json=payload,
                timeout=45,
            )
            if not res.ok:
                raise RuntimeError(f"HTTP {res.status_code}: {res.text}")
            data = res.json()
            text_blocks = [b.get("text", "") for b in data.get("content", []) if b.get("type") == "text"]
            return "\n".join(text_blocks)

        raise ValueError(f"Unknown provider: {self.provider}")

    def _is_image_error(self, error_msg):
        msg = (error_msg or "").lower()
        indicators = [
            "image",
            "vision",
            "multimodal",
            "media",
            "inlinedata",
            "image_url",
            "content must be a string",
            "expected a string",
            "cannot read",
            "does not support",
            "not supported for this model",
            "unsupported content",
            "modality",
        ]
        return any(tok in msg for tok in indicators)

    def _check_metadata_hints(self):
        """Check provider metadata endpoints when available. Returns (supported_hint, image_hint, note)."""
        try:
            if self.provider == "gemini" and self.api_key:
                model_name = self.model[len("models/"):] if self.model.startswith("models/") else self.model
                res = requests.get(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}?key={self.api_key}",
                    timeout=10,
                )
                if res.status_code == 404:
                    return False, False, f"Model '{self.model}' was not found on Gemini API (404)."
                if res.ok:
                    meta = res.json()
                    methods = meta.get("supportedGenerationMethods", [])
                    if methods and "generateContent" not in methods:
                        return False, False, (
                            f"Model '{self.model}' does not support generateContent "
                            f"(supported methods: {', '.join(methods)})."
                        )
            elif self.provider == "openai_compatible" and self.base_url and "openrouter.ai" in self.base_url:
                headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
                res = requests.get(f"{self.base_url}/models", headers=headers, timeout=10)
                if res.ok:
                    for item in res.json().get("data", []):
                        if item.get("id") == self.model:
                            modalities = item.get("architecture", {}).get("input_modalities", [])
                            if modalities:
                                has_img = "image" in modalities
                                return True, has_img, f"OpenRouter metadata input_modalities={modalities}"
        except Exception:
            pass
        return None, None, None

    def check_model_capabilities(self):
        """
        Dynamically test whether the configured model is supported and whether it accepts image inputs.
        Returns a dict with: model_supported, supports_image, status, message, probe_reply.
        """
        if not self.model:
            return {
                "model_supported": False,
                "supports_image": False,
                "status": "unsupported",
                "message": "No model name specified.",
                "probe_reply": "",
            }

        meta_supported, meta_image, meta_note = self._check_metadata_hints()
        if meta_supported is False:
            return {
                "model_supported": False,
                "supports_image": False,
                "status": "unsupported",
                "message": meta_note,
                "probe_reply": "",
            }

        probe_b64 = _make_probe_image_b64()
        vision_prompt = (
            "What color is the attached image? Reply with ONLY the single color word "
            "(such as blue, green, red, or yellow). Reply UNKNOWN only if no image is visible."
        )

        # 1. Live multimodal probe
        try:
            reply = self._invoke_raw_llm(vision_prompt, image_b64=probe_b64, mime_type="image/png", expect_json=False)
            reply_clean = (reply or "").strip()
            reply_lower = reply_clean.lower()
            no_vision_phrases = (
                "unknown",
                "no_image",
                "no image",
                "cannot view",
                "can't view",
                "cannot see",
                "can't see",
                "unable to see",
                "unable to view",
                "text-only",
                "text only",
            )
            saw_color = any(c in reply_lower for c in ("red", "crimson", "scarlet"))

            if meta_image is False or (not saw_color and any(p in reply_lower for p in no_vision_phrases)):
                return {
                    "model_supported": True,
                    "supports_image": False,
                    "status": "text_only",
                    "message": (
                        f"Model '{self.model}' is reachable for text, but it does NOT support image/vision inputs"
                        + (f" ({meta_note})" if meta_note else ".")
                    ),
                    "probe_reply": reply_clean,
                }

            return {
                "model_supported": True,
                "supports_image": True,
                "status": "vision_supported",
                "message": f"Model '{self.model}' is supported and confirmed to accept image inputs.",
                "probe_reply": reply_clean,
            }

        except Exception as vision_err:
            err_msg = str(vision_err)
            err_lower = err_msg.lower()
            is_transient = any(tok in err_lower for tok in ("429", "too many requests", "503", "service unavailable", "timed out", "timeout"))
            if is_transient:
                return {
                    "model_supported": False,
                    "supports_image": False,
                    "status": "unsupported",
                    "message": f"Temporary rate-limit or network error while probing '{self.model}': {err_msg}",
                    "probe_reply": "",
                }
            # 2. If the image probe failed, test text-only to distinguish text-only models from completely unsupported models
            try:
                text_reply = self._invoke_raw_llm("Reply with the single word OK.", image_b64=None, expect_json=False)
                return {
                    "model_supported": True,
                    "supports_image": False,
                    "status": "text_only",
                    "message": (
                        f"Model '{self.model}' works for text, but rejected the image input "
                        f"({'image/vision not supported' if self._is_image_error(err_msg) else 'vision probe failed'}): {err_msg}"
                    ),
                    "probe_reply": (text_reply or "").strip(),
                }
            except Exception as text_err:
                return {
                    "model_supported": False,
                    "supports_image": False,
                    "status": "unsupported",
                    "message": f"Model '{self.model}' is not supported or unreachable: {text_err}",
                    "probe_reply": "",
                }

    def call_llm(self, prompt, image_path=None):
        mode = "vision+DOM" if (self.supports_image and image_path and os.path.exists(image_path)) else "DOM text-only"
        self.log(f"Calling LLM ({self.provider} - {self.model} [{mode}])...")

        image_b64 = None
        if self.supports_image and image_path and os.path.exists(image_path):
            image_b64 = self._encode_image_b64(image_path)

        try:
            raw_text = self._invoke_raw_llm(prompt, image_b64=image_b64, mime_type="image/png", expect_json=True)
            return _extract_json(raw_text)
        except Exception as e:
            self.log(f"LLM Call error: {e}")
            raise e
            
    def get_elements_js(self):
        # Inject JavaScript to analyze elements and return their semantic data + selectors
        js_code = """
        function getCssSelector(el) {
            if (el.id) return '#' + el.id;
            let path = [];
            while (el && el.nodeType === Node.ELEMENT_NODE) {
                let selector = el.nodeName.toLowerCase();
                if (el.className) {
                    let classes = el.className.trim().split(/\\s+/).filter(c => c.length > 0).join('.');
                    if (classes) selector += '.' + classes;
                }
                let sibling = el;
                let sibCount = 0;
                let sibIndex = 0;
                while (sibling) {
                    if (sibling.nodeType === Node.ELEMENT_NODE && sibling.nodeName === el.nodeName) {
                        sibCount++;
                    }
                    if (sibling === el) {
                        sibIndex = sibCount;
                    }
                    sibling = sibling.previousSibling;
                }
                if (sibCount > 1) {
                    selector += ':nth-of-type(' + sibIndex + ')';
                }
                path.unshift(selector);
                el = el.parentNode;
            }
            return path.join(' > ');
        }

        function getXPath(el) {
            let path = [];
            while (el && el.nodeType === Node.ELEMENT_NODE) {
                let index = 0;
                let sibling = el.previousSibling;
                while (sibling) {
                    if (sibling.nodeType === Node.ELEMENT_NODE && sibling.nodeName === el.nodeName) {
                        index++;
                    }
                    sibling = sibling.previousSibling;
                }
                let tagName = el.nodeName.toLowerCase();
                let pathIndex = index > 0 ? '[' + (index + 1) + ']' : '';
                
                let nextSibling = el.nextSibling;
                let hasSameSiblingsAfter = false;
                while (nextSibling) {
                    if (nextSibling.nodeType === Node.ELEMENT_NODE && nextSibling.nodeName === el.nodeName) {
                        hasSameSiblingsAfter = true;
                        break;
                    }
                    nextSibling = nextSibling.nextSibling;
                }
                if (index === 0 && !hasSameSiblingsAfter) {
                    pathIndex = '';
                } else if (index === 0 && hasSameSiblingsAfter) {
                    pathIndex = '[1]';
                }
                path.unshift(tagName + pathIndex);
                el = el.parentNode;
            }
            return path.length ? '/' + path.join('/') : '';
        }

        const elements = [];
        const tags = ['button', 'a', 'input', 'select', 'textarea'];
        const selector = tags.join(',') + ',[role="button"],[role="link"],[onclick]';
        const candidates = document.querySelectorAll(selector);

        let index = 0;
        candidates.forEach(el => {
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) return;
            const style = window.getComputedStyle(el);
            if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return;
            
            // Check if element is clickable or input
            index++;
            const css = getCssSelector(el);
            const xpath = getXPath(el);
            
            elements.push({
                id: index,
                tag: el.tagName.toLowerCase(),
                text: el.innerText.trim().substring(0, 100),
                placeholder: el.getAttribute('placeholder') || '',
                name: el.getAttribute('name') || '',
                type: el.getAttribute('type') || '',
                role: el.getAttribute('role') || '',
                idAttr: el.getAttribute('id') || '',
                css: css,
                xpath: xpath,
                rect: {
                    x: rect.left + window.scrollX,
                    y: rect.top + window.scrollY,
                    w: rect.width,
                    h: rect.height
                }
            });
            
            // Draw a temporary badge on the page for visual reference
            const badge = document.createElement('div');
            badge.className = 'agent-element-badge';
            badge.style.position = 'absolute';
            badge.style.left = (rect.left + window.scrollX) + 'px';
            badge.style.top = (rect.top + window.scrollY) + 'px';
            badge.style.backgroundColor = 'rgba(255, 0, 0, 0.85)';
            badge.style.color = 'white';
            badge.style.padding = '2px 4px';
            badge.style.fontSize = '10px';
            badge.style.fontFamily = 'monospace';
            badge.style.fontWeight = 'bold';
            badge.style.border = '1px solid white';
            badge.style.borderRadius = '3px';
            badge.style.zIndex = '2147483647';
            badge.style.pointerEvents = 'none';
            badge.innerText = index;
            document.body.appendChild(badge);
        });

        return elements;
        """
        try:
            return self.driver.execute_script(js_code)
        except Exception as e:
            self.log(f"Error extracting DOM elements: {e}")
            return []
            
    def clear_badges_js(self):
        try:
            self.driver.execute_script("""
            const badges = document.querySelectorAll('.agent-element-badge');
            badges.forEach(b => b.remove());
            """)
        except Exception as e:
            self.log(f"Error clearing badges: {e}")
            
    def capture_screenshot(self, name):
        filepath = os.path.join(self.run_data_dir, f"{name}.png")
        try:
            self.driver.save_screenshot(filepath)
            self.log(f"Screenshot saved to {filepath}")
            return filepath
        except Exception as e:
            self.log(f"Error taking screenshot: {e}")
            return None
            
    def execute_action(self, action_data, elements):
        action = action_data.get("action")
        el_id = action_data.get("element_id")
        value = action_data.get("value", "")
        url = action_data.get("url", "")
        
        self.log(f"Executing Action: {action} on ID {el_id} (val: {value}, url: {url})")
        
        # Keep track of the flow for compile output
        step_record = {
            "step": len(self.flow_steps) + 1,
            "action": action,
            "description": action_data.get("description", f"Perform {action}")
        }
        if action_data.get("optional") or action in ["type", "select"]:
            step_record["optional"] = True
        
        if action == "navigate":
            try:
                target_url = normalize_url(url, base_url=self.driver.current_url if self.driver else None)
                self.driver.get(target_url)
            except Exception as e:
                self.log(f"Navigation error for URL '{url}': {e}")
                return False
            time.sleep(3) # Wait for page load
            step_record["url"] = target_url
            self.flow_steps.append(step_record)
            self.history.append(f"Navigated to {target_url}")
            return True
            
        if action == "wait":
            time.sleep(int(value or 3))
            self.history.append("Waited 3 seconds")
            return True
            
        if action in ["click", "type", "select"]:
            # Find the element from metadata list
            matched_el = next((e for e in elements if e["id"] == el_id), None)
            if not matched_el:
                self.log(f"Error: Element ID {el_id} not found in current DOM metadata.")
                return False
                
            # Populate flow selector details
            step_record["semanticTarget"] = {
                "tag": matched_el["tag"],
                "text": matched_el["text"],
                "placeholder": matched_el["placeholder"],
                "name": matched_el["name"],
                "role": matched_el["role"],
                "idAttr": matched_el["idAttr"]
            }
            step_record["selectors"] = [
                matched_el["css"],
                matched_el["xpath"]
            ]
            if matched_el["idAttr"]:
                step_record["selectors"].insert(0, f"#{matched_el['idAttr']}")
            
            # Locate element in Selenium
            selenium_el = None
            try:
                # Try CSS selector
                selenium_el = self.driver.find_element(By.CSS_SELECTOR, matched_el["css"])
            except Exception:
                try:
                    # Try XPath
                    selenium_el = self.driver.find_element(By.XPATH, matched_el["xpath"])
                except Exception as e:
                    self.log(f"Selenium could not find element using CSS/XPath: {e}")
                    return False
                    
            if not selenium_el:
                return False
                
            try:
                # Scroll element into view
                self.driver.execute_script("arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});", selenium_el)
                time.sleep(0.5)
                
                if action == "click":
                    try:
                        selenium_el.click()
                    except Exception:
                        # Fallback: Click via JS if standard click fails (e.g. element obscured)
                        self.driver.execute_script("arguments[0].click();", selenium_el)
                    self.history.append(f"Clicked element: {matched_el['tag']} '{matched_el['text']}'")
                    
                elif action == "type":
                    selenium_el.clear()
                    selenium_el.send_keys(value)
                    step_record["value"] = value
                    self.history.append(f"Typed '{value}' into input name='{matched_el['name']}'")
                    
                elif action == "select":
                    select_obj = Select(selenium_el)
                    try:
                        select_obj.select_by_visible_text(value)
                    except Exception:
                        try:
                            select_obj.select_by_value(value)
                        except Exception:
                            # Index fallback
                            select_obj.select_by_index(int(value))
                    step_record["value"] = value
                    self.history.append(f"Selected option '{value}' from dropdown")
                    
                self.flow_steps.append(step_record)
                return True
                
            except Exception as e:
                self.log(f"Action execution error on element: {e}")
                return False
                
        return False

    def build_prompt(self, goal, elements_list):
        history_str = "\n".join([f"- {h}" for h in self.history])
        
        elements_str = ""
        for el in elements_list:
            elements_str += f"[{el['id']}] Tag: <{el['tag']}>"
            if el['text']:
                elements_str += f" Text: \"{el['text']}\""
            if el['placeholder']:
                elements_str += f" Placeholder: \"{el['placeholder']}\""
            if el['name']:
                elements_str += f" Name: \"{el['name']}\""
            if el['type']:
                elements_str += f" Type: \"{el['type']}\""
            if el['role']:
                elements_str += f" Role: \"{el['role']}\""
            if el['idAttr']:
                elements_str += f" ID: \"{el['idAttr']}\""
            elements_str += "\n"
            
        warning_str = f"\n{self.loop_warning}\n" if self.loop_warning else ""
        vision_note = (
            "An annotated screenshot of the current webpage (with red numbered badges matching element IDs) is attached.\n"
            if self.supports_image
            else "Running in DOM text-only mode (no screenshot attached).\n"
        )
        prompt = f"""
You are an autonomous web agent. Your objective is to achieve the following goal on the website.
{vision_note}
GOAL: {goal}
CURRENT URL: {self.driver.current_url}
{warning_str}
ACTION HISTORY:
{history_str}

AVAILABLE INTERACTIVE ELEMENTS:
{elements_str}

Analyze the page and historical actions to select the NEXT correct step to move towards the goal.
If the goal is fully achieved, select the action "complete".
If you are stuck and cannot proceed or achieve the goal, select the action "fail".

You MUST reply with a JSON object in this format:
{{
  "thoughts": "Brief explanation of what you see and what your plan is",
  "description": "Short human description of what this step does (e.g. 'Click Search button')",
  "action": "click" | "type" | "select" | "navigate" | "wait" | "complete" | "fail",
  "element_id": number (optional, the index of the element to interact with),
  "value": "string" (optional, text to type or option label to select, or wait duration in seconds),
  "url": "string" (optional, URL to navigate to),
  "optional": boolean (optional, set to true if this step is optional/dynamic and can be skipped during replay if the element is not visible)
}}

Make sure element_id matches one of the indices in the AVAILABLE INTERACTIVE ELEMENTS list.
Do not wrap your response in markdown code blocks; return raw JSON only.
"""
        return prompt

    def track_progress(self, state_before, state_after, response_data, success):
        """Compare webpage states before/after an action and build anti-loop warnings when stagnant."""
        state_changed = False
        if state_before and state_after:
            state_changed = (
                (state_before["url"] != state_after["url"]) or
                (state_before["text_hash"] != state_after["text_hash"]) or
                (state_before["inputs_count"] != state_after["inputs_count"])
            )

        action_desc = response_data.get("description", "")
        action_type = response_data.get("action", "")
        el_id = response_data.get("element_id")

        if success and not state_changed and action_type in ["click", "type", "select"]:
            action_id = f"{action_type.upper()} on Element ID {el_id} ({action_desc})"
            if action_id not in self.no_progress_actions:
                self.no_progress_actions.append(action_id)

            self.no_progress_count += 1
            self.log(f"Warning: Action executed but page state did not change. Failed actions: {self.no_progress_actions}")

            warning_lines = "\n".join([f"- {act}" for act in self.no_progress_actions])
            self.loop_warning = f"""
> [!WARNING]
> CRITICAL WARNING: The following actions have recently resulted in NO changes to the webpage state:
{warning_lines}
> You MUST NOT repeat any of these actions! Choose a different element, different inputs, or check if you need to do something else.
"""
        else:
            self.no_progress_count = 0
            self.loop_warning = ""
            self.no_progress_actions = []

    def explore(self, start_url, goal, max_steps=15):
        # Reset logs
        with open(os.path.join(self.run_data_dir, "agent.log"), "w", encoding="utf-8") as f:
            f.write("")
            
        self.history = []
        self.flow_steps = []
        self.status = "running"
        self.log(f"Starting exploration. Goal: {goal}")
        
        # Create metadata manifest for Streamlit
        status_file = os.path.join(self.run_data_dir, "status.json")
        with open(status_file, "w") as f:
            json.dump({"status": "running", "current_step": 0, "history": []}, f)
            
        try:
            if not self.driver:
                self.init_driver(headless=True)
                
            # Initial navigation
            target_start_url = normalize_url(start_url)
            self.log(f"Navigating to start URL: {target_start_url}")
            self.driver.get(target_start_url)
            time.sleep(3)
            self.history.append(f"Started at {target_start_url}")
            
            step_record = {
                "step": 1,
                "action": "navigate",
                "description": f"Navigate to start URL: {target_start_url}",
                "url": target_start_url
            }
            self.flow_steps.append(step_record)
            
            step_count = 1
            while step_count <= max_steps:
                self.log(f"--- Step {step_count} ---")
                
                # Update status
                with open(status_file, "w") as f:
                    json.dump({
                        "status": "running",
                        "current_step": step_count,
                        "history": self.history
                    }, f)
                
                # 1. Extract Elements & Highlight them
                elements = self.get_elements_js()
                self.log(f"Found {len(elements)} interactive elements on page.")
                
                # 2. Take Screenshot with overlays
                screenshot_path = self.capture_screenshot("step_current")
                # Also copy to history log of screenshots
                if screenshot_path:
                    history_screenshot_path = os.path.join(self.run_data_dir, f"step_{step_count}.png")
                    try:
                        import shutil
                        shutil.copy(screenshot_path, history_screenshot_path)
                    except Exception:
                        pass
                
                # 3. Clear badges
                self.clear_badges_js()
                
                # 4. Ask LLM (pass screenshot when image support is enabled)
                prompt = self.build_prompt(goal, elements)
                
                # Save prompt for reference
                with open(os.path.join(self.run_data_dir, "last_prompt.txt"), "w", encoding="utf-8") as f:
                    f.write(prompt)
                    
                response_data = self.call_llm(prompt, image_path=screenshot_path)
                self.log(f"LLM decision: {json.dumps(response_data, indent=2)}")
                
                # Save decision for UI
                with open(os.path.join(self.run_data_dir, "last_decision.json"), "w") as f:
                    json.dump(response_data, f)
                    
                action = response_data.get("action")
                if action == "complete":
                    self.status = "completed"
                    self.log("Goal successfully achieved according to LLM!")
                    break
                elif action == "fail":
                    self.status = "failed"
                    self.log("Agent declared failure to reach goal.")
                    break
                    
                # 5. Execute action and check progress
                state_before = self.get_page_state()
                success = self.execute_action(response_data, elements)
                time.sleep(1.0)
                state_after = self.get_page_state()
                self.track_progress(state_before, state_after, response_data, success)
                    
                if not success:
                    self.log("Action execution failed. Retrying or wait...")
                    time.sleep(2)
                    
                step_count += 1
                time.sleep(2) # Stability wait
                
            if step_count > max_steps:
                self.status = "timeout"
                self.log("Max steps limit reached.")
                
            # Compile successful flow
            flow_file = os.path.join(self.run_data_dir, "compiled_flow.json")
            with open(flow_file, "w") as f:
                json.dump(self.flow_steps, f, indent=2)
            self.log(f"Flow successfully compiled and saved to {flow_file}!")
            
            with open(status_file, "w") as f:
                json.dump({
                    "status": self.status,
                    "current_step": step_count,
                    "history": self.history,
                    "flow": self.flow_steps
                }, f)
                
        except Exception as e:
            self.status = "error"
            self.log(f"Exploration crashed: {e}")
            with open(status_file, "w") as f:
                json.dump({
                    "status": "error",
                    "error_message": str(e),
                    "history": self.history
                }, f)
        finally:
            self.cleanup()
            
        return self.status
