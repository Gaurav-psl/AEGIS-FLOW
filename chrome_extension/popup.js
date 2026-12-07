document.addEventListener('DOMContentLoaded', () => {
  const fileInput = document.getElementById('flow-file');
  const uploadContainer = document.getElementById('upload-container');
  const uploadLabel = document.getElementById('upload-label');
  const statusBox = document.getElementById('status-box');
  const stepsList = document.getElementById('steps-list');
  const playBtn = document.getElementById('play-btn');
  const stopBtn = document.getElementById('stop-btn');

  let activeFlow = [];
  let currentStepIndex = 0;
  let isPlaying = false;

  // Initialize UI on popup load
  updateUI();

  // Handle file select
  fileInput.addEventListener('change', (e) => {
    const file = e.target.files[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (event) => {
      try {
        const flow = JSON.parse(event.target.result);
        if (!Array.isArray(flow)) {
          alert("Invalid flow format: Top-level should be a JSON array.");
          return;
        }

        activeFlow = flow;
        currentStepIndex = 0;
        isPlaying = false;

        chrome.storage.local.set({
          activeFlow: flow,
          currentStepIndex: 0,
          isPlaying: false,
          skippedSteps: []
        }, () => {
          uploadLabel.innerText = `📁 Flow: ${flow.length} steps loaded`;
          statusBox.style.display = 'block';
          stepsList.style.display = 'block';
          updateUI();
        });
      } catch (err) {
        alert("Failed to parse JSON flow: " + err.message);
      }
    };
    reader.readAsText(file);
  });

  // Start flow execution
  playBtn.addEventListener('click', () => {
    if (activeFlow.length === 0) return;
    
    isPlaying = true;
    currentStepIndex = 0;

    chrome.storage.local.set({ 
      isPlaying: true, 
      currentStepIndex: 0, 
      skippedSteps: [] 
    }, () => {
      updateUI();
      
      // Send message to content script of current active tab to initiate play
      chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
        if (tabs[0]) {
          chrome.tabs.sendMessage(tabs[0].id, { action: "play_step" });
        }
      });
    });
  });

  // Stop flow execution
  stopBtn.addEventListener('click', () => {
    isPlaying = false;
    chrome.storage.local.set({ isPlaying: false }, () => {
      updateUI();
      
      // Message content script to stop
      chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
        if (tabs[0]) {
          chrome.tabs.sendMessage(tabs[0].id, { action: "stop_flow" });
        }
      });
    });
  });

  // Listener to receive updates from Content Script
  chrome.runtime.onMessage.addListener((message) => {
    if (message.action === "update_ui") {
      updateUI();
    }
  });

  function updateUI() {
    chrome.storage.local.get(['activeFlow', 'currentStepIndex', 'isPlaying', 'skippedSteps'], (res) => {
      activeFlow = res.activeFlow || [];
      currentStepIndex = res.currentStepIndex || 0;
      isPlaying = res.isPlaying || false;
      const skippedSteps = res.skippedSteps || [];
      
      if (activeFlow.length > 0) {
        uploadLabel.innerText = `📁 Flow: ${activeFlow.length} steps loaded`;
        statusBox.style.display = 'block';
        stepsList.style.display = 'block';
        playBtn.disabled = false;
        
        if (isPlaying) {
          playBtn.style.display = 'none';
          stopBtn.style.display = 'block';
        } else {
          playBtn.style.display = 'block';
          stopBtn.style.display = 'none';
        }
        
        renderSteps(skippedSteps);
        updateStatusPanel(skippedSteps);
      }
    });
  }

  function renderSteps(skippedSteps) {
    stepsList.innerHTML = '';
    activeFlow.forEach((step, index) => {
      const el = document.createElement('div');
      el.className = 'step-item';
      
      let badgeStyle = '';
      let statusLabel = '';
      if (skippedSteps.includes(index)) {
        el.classList.add('done');
        el.style.opacity = '0.5';
        badgeStyle = 'background: #4b5563;'; // Dark grey
        statusLabel = ' <span style="color: #9ca3af; font-size: 0.7rem; font-weight: bold; border: 1px solid #4b5563; padding: 1px 3px; border-radius: 3px; margin-left: 5px;">SKIPPED</span>';
      } else if (index === currentStepIndex && isPlaying) {
        el.classList.add('active');
        badgeStyle = 'background: #4f46e5;'; // Blue
      } else if (index < currentStepIndex) {
        el.classList.add('done');
        badgeStyle = 'background: #10b981;'; // Green
      } else {
        badgeStyle = 'background: #4b5563;'; // Grey
      }
      
      el.innerHTML = `
        <span class="step-badge" style="${badgeStyle}">${step.step || (index + 1)}</span>
        <div class="step-desc">
          <strong>${step.action.toUpperCase()}</strong>: ${step.description || ''} ${statusLabel}
        </div>
      `;
      stepsList.appendChild(el);
    });
  }

  function updateStatusPanel(skippedSteps) {
    if (isPlaying) {
      statusBox.className = "status-panel";
      statusBox.innerText = `Running step ${currentStepIndex + 1} of ${activeFlow.length}...`;
    } else {
      if (currentStepIndex >= activeFlow.length && activeFlow.length > 0) {
        statusBox.className = "status-panel";
        const skippedCount = skippedSteps.length;
        if (skippedCount > 0) {
          statusBox.innerText = `🎉 Completed! (Ran: ${activeFlow.length - skippedCount}, Skipped: ${skippedCount})`;
        } else {
          statusBox.innerText = "🎉 Flow completed successfully!";
        }
      } else {
        statusBox.className = "status-panel stopped";
        statusBox.innerText = "Execution stopped.";
      }
    }
  }
});
