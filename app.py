import os
import json
import time
import streamlit as st
from agent_explorer import AgentExplorer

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
    
    provider = st.selectbox("LLM Provider", ["Gemini", "OpenAI"], index=0)
    
    api_key = st.text_input(
        f"{provider} API Key", 
        type="password",
        help=f"Enter your private {provider} API key. This is stored in memory and not saved on disk."
    )
    
    if provider == "Gemini":
        model = st.selectbox("Model", ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash", "gemini-3.5-flash"])
    else:
        model = st.selectbox("Model", ["gpt-4o-mini", "gpt-4o"])
        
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
    if not api_key:
        st.error("Please enter a valid API Key in the sidebar.")
    elif not start_url:
        st.error("Please enter a starting URL.")
    elif not goal:
        st.error("Please define a target goal for the agent.")
    else:
        # Initialize Explorer
        explorer = AgentExplorer(
            api_key=api_key, 
            provider=provider, 
            model=model,
            run_data_dir=RUN_DATA_DIR
        )
        
        # We will run the agent loop step-by-step to update the Streamlit UI in real-time
        explorer.init_driver(headless=headless)
        explorer.driver.get(start_url)
        time.sleep(3)
        explorer.history.append(f"Started at {start_url}")
        
        # Prepare initial step
        explorer.flow_steps.append({
            "step": 1,
            "action": "navigate",
            "description": f"Navigate to start URL: {start_url}",
            "url": start_url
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
                screenshot_placeholder.image(screenshot_path, use_column_width=True)
                
            # Clear badges so browser returns to normal DOM state
            explorer.clear_badges_js()
            
            # Format prompt and call LLM
            prompt = explorer.build_prompt(goal, elements)
            
            try:
                decision = explorer.call_llm(prompt)
            except Exception as e:
                st.error(f"Failed to communicate with LLM: {e}")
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
                
            # Execute action
            success = explorer.execute_action(decision, elements)
            if not success:
                explorer.log("Action execution failed. Retrying in next step...")
                
            # Update logs in Streamlit
            log_content = "\n".join(explorer.log_messages[-10:])
            log_placeholder.markdown(f"<div class='log-box'>{log_content}</div>", unsafe_allow_html=True)
            
            step_count += 1
            time.sleep(2)
            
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
   `C:\\Users\\gaura\\.gemini\\antigravity\\scratch\\semantic-flow-agent\\chrome_extension`
5. Go to the start page of the website (e.g. the website you automated).
6. Click the extension icon in your Chrome toolbar, **Upload the Flow JSON**, and click **Play Flow**!
7. The extension will automatically run the recorded steps semantically on the page.
""")
