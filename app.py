import os
import json
import time
import importlib
import streamlit as st
import agent_explorer

importlib.reload(agent_explorer)
from agent_explorer import AgentExplorer, normalize_url

# Set up page config
st.set_page_config(
    page_title="Aegis Flow - Explorer",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Premium dark slate / violet styling
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;800&family=Space+Mono&display=swap');
    
    html, body, [class*="css"] {
        font-family: 'Outfit', sans-serif;
    }
    
    .main-title {
        background: linear-gradient(135deg, #6D28D9 0%, #3B82F6 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        font-weight: 800;
        font-size: 3rem;
        margin-bottom: 0.5rem;
    }
    
    .subtitle {
        color: #9CA3AF;
        font-size: 1.1rem;
        margin-bottom: 2rem;
    }
    
    .card {
        background-color: #1F2937;
        border-radius: 12px;
        padding: 1.5rem;
        border: 1px solid #374151;
        box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -1px rgba(0, 0, 0, 0.06);
        margin-bottom: 1rem;
    }
    
    .log-box {
        background-color: #111827;
        border-radius: 8px;
        padding: 1rem;
        font-family: 'Space Mono', monospace;
        font-size: 0.85rem;
        color: #10B981;
        height: 250px;
        overflow-y: auto;
        border: 1px solid #374151;
    }
    
    .thought-box {
        background-color: #1E1B4B;
        border-left: 4px solid #818CF8;
        padding: 1rem;
        border-radius: 4px;
        margin-bottom: 1rem;
        font-style: italic;
    }
</style>
""", unsafe_allow_html=True)

# Application Data Directory
RUN_DATA_DIR = os.path.join(os.path.dirname(__file__), "run_data")
os.makedirs(RUN_DATA_DIR, exist_ok=True)

# Main layout
st.markdown("<h1 class='main-title'>🤖 Aegis Flow</h1>", unsafe_allow_html=True)
st.markdown("<p class='subtitle'>Autonomous Visual-Semantic Web Explorer & DSL Flow Compiler</p>", unsafe_allow_html=True)

# Sidebar configurations
with st.sidebar:
    st.markdown("### ⚙️ Engine Configurations")

    PROVIDER_OPTIONS = [
        "Gemini",
        "OpenAI",
        "Anthropic",
        "OpenAI-Compatible (Custom / Ollama / OpenRouter / Groq)",
    ]
    provider = st.selectbox("LLM Provider", PROVIDER_OPTIONS, index=0)

    base_url = None
    if provider.startswith("OpenAI-Compatible"):
        base_url = st.text_input(
            "Base URL",
            value="https://openrouter.ai/api/v1",
            help="OpenAI-compatible API base URL (e.g. http://localhost:11434/v1, https://api.groq.com/openai/v1, https://openrouter.ai/api/v1).",
        )

    api_key = st.text_input(
        "API Key",
        type="password",
        help="Stored in memory only and not saved on disk. Optional for local servers (e.g. Ollama / LM Studio).",
    )

    DEFAULT_MODELS = {
        "Gemini": ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash", "gemini-2.5-flash", "gemini-2.5-pro", "gemma-3-27b-it", "gemma-3-12b-it", "gemma-3-4b-it"],
        "OpenAI": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1", "gpt-3.5-turbo"],
        "Anthropic": ["claude-sonnet-4-20250514", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"],
        "OpenAI-Compatible (Custom / Ollama / OpenRouter / Groq)": ["google/gemma-3-27b-it", "openai/gpt-4o-mini", "meta-llama/llama-3.2-11b-vision-instruct", "gemma3:12b", "llama3.2-vision"],
    }

    fetch_col1, fetch_col2 = st.columns([1, 1])
    config_scope = (provider, base_url or "")
    if "fetched_models_cache" not in st.session_state:
        st.session_state["fetched_models_cache"] = {}

    if st.button("🔄 Fetch Available Models", use_container_width=True):
        with st.spinner("Fetching models from provider..."):
            fetched, fetch_err = AgentExplorer.list_available_models(provider, api_key, base_url)
        if fetch_err:
            st.warning(f"Could not fetch model list: {fetch_err}")
        elif fetched:
            st.session_state["fetched_models_cache"][config_scope] = fetched
            st.success(f"Loaded {len(fetched)} models from API.")
        else:
            st.info("No models returned by endpoint. Enter a custom model name below.")

    available_choices = st.session_state["fetched_models_cache"].get(config_scope) or DEFAULT_MODELS.get(provider, [])
    CUSTOM_SENTINEL = "✏️ Custom (enter any model ID)..."
    model_choice = st.selectbox("Model Preset / List", available_choices + [CUSTOM_SENTINEL])

    if model_choice == CUSTOM_SENTINEL:
        model = st.text_input(
            "Custom Model ID",
            placeholder="e.g. gpt-4.1, o3-mini, qwen2.5-vl:7b, gemini-2.5-pro",
            help="Enter any model identifier supported by your selected provider or endpoint.",
        ).strip()
    else:
        model = model_choice

    check_key = (provider, base_url or "", model, api_key)
    if st.session_state.get("model_check_key") != check_key:
        st.session_state["model_check_result"] = None

    if st.button("🔍 Check Model & Image Support", use_container_width=True):
        if not model:
            st.error("Please select or enter a model ID first.")
        else:
            with st.spinner(f"Probing '{model}' for compatibility & image support..."):
                probe_explorer = AgentExplorer(
                    api_key=api_key,
                    provider=provider,
                    model=model,
                    base_url=base_url,
                    run_data_dir=RUN_DATA_DIR,
                )
                result = probe_explorer.check_model_capabilities()
            st.session_state["model_check_key"] = check_key
            st.session_state["model_check_result"] = result

    check_result = st.session_state.get("model_check_result")
    if check_result:
        if not check_result["model_supported"]:
            st.error(f"❌ Model Not Supported: {check_result['message']}")
        elif not check_result["supports_image"]:
            st.warning(f"⚠️ No Image Support: {check_result['message']}")
        else:
            st.success(f"✅ Vision Supported: {check_result['message']}")

    allow_text_only = st.checkbox(
        "Allow DOM text-only fallback if model has no image support",
        value=False,
        help="If checked and the model does not support images, exploration can still proceed using DOM element metadata only.",
    )

    headless = st.checkbox("Run Headless Browser", value=True, help="If checked, Chrome will run in the background. Screenshots will still be captured.")
    
    max_steps = st.slider("Maximum Steps Limit", min_value=5, max_value=30, value=15)
    
    st.markdown("---")
    st.markdown("### 🛠️ Chrome Extension Player")
    st.info("The Chrome Extension folder is located inside this project at `chrome_extension/`. Load it in developer mode in Chrome to run your compiled flows!")

# Main panels
col_left, col_right = st.columns([1, 1])

with col_left:
    st.markdown("### 🎯 Define Exploration Target")
    start_url = st.text_input("Start URL", placeholder="https://example.com or https://duckduckgo.com")
    goal = st.text_area(
        "Automation Goal", 
        placeholder="e.g. Search for 'Gemini AI', click on the first link, and print the title."
    )
    
    start_btn = st.button("🚀 Start Autonomous Exploration", use_container_width=True)

# Run logic
if start_btn:
    is_custom_endpoint = provider.startswith("OpenAI-Compatible")
    if not api_key and not is_custom_endpoint:
        st.error("Please enter a valid API Key in the sidebar.")
    elif is_custom_endpoint and not (base_url or "").strip():
        st.error("Please enter a Base URL for your OpenAI-compatible endpoint.")
    elif not model:
        st.error("Please select or enter a Model ID in the sidebar.")
    elif not start_url:
        st.error("Please enter a starting URL.")
    elif not goal:
        st.error("Please define a target goal for the agent.")
    else:
        # Dynamically check model & image support if not yet checked for this exact configuration
        check_result = st.session_state.get("model_check_result")
        if st.session_state.get("model_check_key") != check_key or check_result is None:
            with st.spinner(f"Dynamically checking '{model}' compatibility & image support..."):
                probe_explorer = AgentExplorer(
                    api_key=api_key,
                    provider=provider,
                    model=model,
                    base_url=base_url,
                    run_data_dir=RUN_DATA_DIR,
                )
                check_result = probe_explorer.check_model_capabilities()
            st.session_state["model_check_key"] = check_key
            st.session_state["model_check_result"] = check_result

        if not check_result["model_supported"]:
            st.error(
                f"❌ Model Not Supported: `{model}` could not be used.\n\n"
                f"**Details:** {check_result['message']}\n\n"
                "Please choose another model, check your API key/Base URL, or click **🔄 Fetch Available Models** in the sidebar."
            )
            st.stop()

        if not check_result["supports_image"] and not allow_text_only:
            st.warning(
                f"⚠️ Image/Vision Not Supported by `{model}`!\n\n"
                f"**Details:** {check_result['message']}\n\n"
                "**Prompt:** Visual Set-of-Mark screenshot analysis cannot be used with this model. "
                "Please either:\n"
                "1. Switch to a vision-capable model (e.g. `gemini-3.5-flash`, `gpt-4o-mini`, `claude-sonnet-4-20250514`, `llama3.2-vision`), **OR**\n"
                "2. Check **'Allow DOM text-only fallback if model has no image support'** in the sidebar and click **Start Autonomous Exploration** again to run without images."
            )
            st.stop()

        if check_result["supports_image"]:
            st.info(f"👁️ Vision mode active for `{model}` (screenshots + DOM elements will be sent).")
        else:
            st.warning(f"📝 Running `{model}` in DOM text-only mode (no images sent).")

        # We will run the agent loop step-by-step to update the Streamlit UI in real-time
        explorer = None
        try:
            target_start_url = normalize_url(start_url)
            explorer = AgentExplorer(
                api_key=api_key,
                provider=provider,
                model=model,
                base_url=base_url,
                supports_image=check_result["supports_image"],
                run_data_dir=RUN_DATA_DIR,
            )
            explorer.init_driver(headless=headless)
            try:
                explorer.driver.get(target_start_url)
            except Exception as nav_err:
                st.error(f"Could not open Start URL `{target_start_url}`: {nav_err}")
                st.stop()
            time.sleep(3)
            explorer.history.append(f"Started at {target_start_url}")

            # Prepare initial step
            explorer.flow_steps.append({
                "step": 1,
                "action": "navigate",
                "description": f"Navigate to start URL: {target_start_url}",
                "url": target_start_url
            })

            st.success("Webdriver initialized and navigated to start URL.")

            # Streamlit placeholders for live view
            step_status = st.empty()
            thought_placeholder = st.empty()

            c1, c2 = st.columns(2)
            with c1:
                st.markdown("#### 📸 Live Browser View")
                screenshot_placeholder = st.empty()
            with c2:
                st.markdown("#### 📋 Current Thoughts & Log")
                decision_placeholder = st.empty()
                log_placeholder = st.empty()

            step_count = 1
            agent_finished = False

            while step_count <= max_steps and not agent_finished:
                step_status.markdown(f"### ⚙️ Executing Agent Step {step_count}...")

                # Extract DOM elements
                elements = explorer.get_elements_js()

                # Take screenshot with badge overlays
                screenshot_path = explorer.capture_screenshot("step_current")
                if screenshot_path and os.path.exists(screenshot_path):
                    screenshot_placeholder.image(screenshot_path, width="stretch")

                # Clear badges so browser returns to normal DOM state
                explorer.clear_badges_js()

                # Format prompt and call LLM (attaching screenshot when vision is supported)
                prompt = explorer.build_prompt(goal, elements)

                try:
                    decision = explorer.call_llm(prompt, image_path=screenshot_path)
                except Exception as e:
                    st.error(f"Failed to communicate with LLM: {e}")
                    explorer.status = "error"
                    break

                # Display decision
                thought_placeholder.markdown(f"<div class='thought-box'><b>Thoughts:</b> {decision.get('thoughts', 'Thinking...')}</div>", unsafe_allow_html=True)
                decision_placeholder.json(decision)

                action = decision.get("action")
                if action == "complete":
                    explorer.status = "completed"
                    explorer.log("Goal successfully achieved according to LLM!")
                    agent_finished = True
                    break
                elif action == "fail":
                    explorer.status = "failed"
                    explorer.log("Agent declared failure to reach goal.")
                    agent_finished = True
                    break

                # Execute action with state-change progress tracking
                state_before = explorer.get_page_state()
                success = explorer.execute_action(decision, elements)
                time.sleep(1.0)
                state_after = explorer.get_page_state()
                explorer.track_progress(state_before, state_after, decision, success)

                if not success:
                    explorer.log("Action execution failed. Retrying in next step...")

                # Update logs in Streamlit
                log_content = "\n".join(explorer.log_messages[-10:])
                log_placeholder.markdown(f"<div class='log-box'>{log_content}</div>", unsafe_allow_html=True)

                step_count += 1
                time.sleep(2)
        except Exception as run_err:
            st.error(f"Exploration error: {run_err}")
            st.stop()
        finally:
            if explorer:
                explorer.cleanup()
        
        # Compile successful flow
        flow_file = os.path.join(RUN_DATA_DIR, "compiled_flow.json")
        with open(flow_file, "w") as f:
            json.dump(explorer.flow_steps, f, indent=2)
            
        st.balloons()
        st.success(f"Agent finished exploration with status: **{explorer.status.upper()}**!")
        
        # Display compile result & download button
        st.markdown("## 📜 Compiled Flow DSL")
        st.json(explorer.flow_steps)
        
        flow_json_str = json.dumps(explorer.flow_steps, indent=2)
        st.download_button(
            label="💾 Download Compiled Flow JSON",
            data=flow_json_str,
            file_name="flow_dsl.json",
            mime="application/json",
            use_container_width=True
        )

# Show existing flow if it exists
if os.path.exists(os.path.join(RUN_DATA_DIR, "compiled_flow.json")):
    with col_right:
        st.markdown("### 📂 Last Compiled Flow")
        try:
            with open(os.path.join(RUN_DATA_DIR, "compiled_flow.json"), "r") as f:
                last_flow = json.load(f)
            st.json(last_flow)
            
            flow_json_str = json.dumps(last_flow, indent=2)
            st.download_button(
                label="💾 Download Last Compiled Flow JSON",
                data=flow_json_str,
                file_name="flow_dsl.json",
                mime="application/json"
            )
        except Exception:
            pass
            
# Instructions Panel
st.markdown("---")
st.markdown("""
### 💡 How to Replay the Flow in Chrome
1. **Download** the compiled flow JSON.
2. In Google Chrome, navigate to `chrome://extensions/`.
3. Enable **Developer mode** in the top right corner.
4. Click **Load unpacked** in the top left and select the `chrome_extension` folder located inside your workspace project:
   chrome_extension
5. Go to the start page of the website (e.g. the website you automated).
6. Click the extension icon in your Chrome toolbar, **Upload the Flow JSON**, and click **Play Flow**!
7. The extension will automatically run the recorded steps semantically on the page.
""")

# `C:\\Users\\gaura\\.gemini\\antigravity\\scratch\\semantic-flow-agent\\