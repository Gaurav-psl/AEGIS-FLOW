import os
import json
import time
import base64
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select
from selenium.webdriver.common.action_chains import ActionChains

class AgentExplorer:
    def __init__(self, api_key, provider="gemini", model=None, run_data_dir=None):
        self.api_key = api_key
        self.provider = provider.lower()
        if model:
            self.model = model
        else:
            self.model = "gemini-3.5-flash" if self.provider == "gemini" else "gpt-4o-mini"
            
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
            import hashlib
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
            
    def call_llm(self, prompt):
        self.log(f"Calling LLM ({self.provider} - {self.model})...")
        
        if self.provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent?key={self.api_key}"
            headers = {"Content-Type": "application/json"}
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json"
                }
            }
            try:
                res = requests.post(url, headers=headers, json=payload, timeout=30)
                res.raise_for_status()
                data = res.json()
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(text)
            except Exception as e:
                self.log(f"LLM Call error: {e}")
                if 'res' in locals() and res:
                    self.log(f"Response content: {res.text}")
                raise e
        elif self.provider == "openai":
            import openai
            client = openai.OpenAI(api_key=self.api_key)
            try:
                response = client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": "You are a web automation assistant. You must output responses in JSON format."},
                        {"role": "user", "content": prompt}
                    ],
                    response_format={"type": "json_object"}
                )
                return json.loads(response.choices[0].message.content)
            except Exception as e:
                self.log(f"LLM Call error: {e}")
                raise e
        else:
            raise ValueError(f"Unknown provider: {self.provider}")
            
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
            self.driver.get(url)
            time.sleep(3) # Wait for page load
            step_record["url"] = url
            self.flow_steps.append(step_record)
            self.history.append(f"Navigated to {url}")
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
        prompt = f"""
You are an autonomous web agent. Your objective is to achieve the following goal on the website.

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
            self.log(f"Navigating to start URL: {start_url}")
            self.driver.get(start_url)
            time.sleep(3)
            self.history.append(f"Started at {start_url}")
            
            step_record = {
                "step": 1,
                "action": "navigate",
                "description": f"Navigate to start URL: {start_url}",
                "url": start_url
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
                
                # 4. Ask LLM
                prompt = self.build_prompt(goal, elements)
                
                # Save prompt for reference
                with open(os.path.join(self.run_data_dir, "last_prompt.txt"), "w", encoding="utf-8") as f:
                    f.write(prompt)
                    
                response_data = self.call_llm(prompt)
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
                    
                # 5. Execute action
                state_before = self.get_page_state()
                success = self.execute_action(response_data, elements)
                # Wait 1s for DOM updates before checking state change
                time.sleep(1.0)
                state_after = self.get_page_state()
                
                # Check for state change / progress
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
