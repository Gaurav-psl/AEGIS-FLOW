// Aegis Flow Player Content Script

console.log("Aegis Flow content script injected.");

// Listen for messages from the popup
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.action === "play_step") {
    console.log("Play flow command received from popup.");
    executeCurrentStep();
  } else if (message.action === "stop_flow") {
    console.log("Stop flow command received.");
  }
});

// Auto-run on page load if active
window.addEventListener('load', () => {
  setTimeout(() => {
    chrome.storage.local.get(['isPlaying'], (res) => {
      if (res.isPlaying) {
        console.log("Resuming active flow on new page load...");
        executeCurrentStep();
      }
    });
  }, 1500); // 1.5 second delay to let dynamic JS frame/DOM load
});

function executeCurrentStep() {
  chrome.storage.local.get(['activeFlow', 'currentStepIndex', 'isPlaying'], (res) => {
    const flow = res.activeFlow || [];
    const index = res.currentStepIndex || 0;
    const isPlaying = res.isPlaying || false;

    if (!isPlaying) return;

    if (index >= flow.length) {
      console.log("Flow completed!");
      chrome.storage.local.set({ isPlaying: false }, () => {
        chrome.runtime.sendMessage({ action: "update_ui" });
      });
      alert("🎉 Aegis Flow completed successfully!");
      return;
    }

    const step = flow[index];
    console.log(`Executing Step ${index + 1}: ${step.action.toUpperCase()} - ${step.description}`);

    // Skip optional step immediately if it doesn't exist in DOM
    if (shouldSkipOptionalStep(step)) {
      console.log(`Skipping optional step ${index + 1} immediately because target element is not in DOM.`);
      skipStep(index, flow.length);
      return;
    }

    // If navigate, execute and let page load handle next
    if (step.action === "navigate") {
      const currentUrl = window.location.href;
      if (currentUrl.replace(/\/$/, "") === step.url.replace(/\/$/, "")) {
        console.log("Already on navigate URL, skipping to next step.");
        nextStep(index, flow.length);
      } else {
        updateStepIndex(index + 1, () => {
          window.location.href = step.url;
        });
      }
      return;
    }

    if (step.action === "wait") {
      const seconds = parseInt(step.value || 3);
      setTimeout(() => {
        nextStep(index, flow.length);
      }, seconds * 1000);
      return;
    }

    // Try finding element with retries
    let attempt = 0;
    const maxAttempts = 3;
    const attemptInterval = 1500;

    function tryFindAndExecute() {
      const el = findTargetElement(step);
      if (el) {
        highlightElement(el);
        setTimeout(() => {
          const success = performAction(el, step);
          if (success) {
            setTimeout(() => {
              nextStep(index, flow.length);
            }, 1000);
          } else {
            if (step.optional) {
              console.log("Action execution failed on optional element. Skipping step.");
              skipStep(index, flow.length);
            } else {
              failFlow("Action execution failed on element.");
            }
          }
        }, 800);
      } else {
        attempt++;
        if (attempt < maxAttempts) {
          console.log(`Element not found, retrying... (Attempt ${attempt + 1}/${maxAttempts})`);
          setTimeout(tryFindAndExecute, attemptInterval);
        } else {
          if (step.optional) {
            console.log("Optional element not found after retries. Skipping step.");
            skipStep(index, flow.length);
          } else {
            failFlow(`Could not locate target element for: "${step.description}"`);
          }
        }
      }
    }

    tryFindAndExecute();
  });
}

function nextStep(currentIndex, totalSteps) {
  const nextIndex = currentIndex + 1;
  chrome.storage.local.set({ currentStepIndex: nextIndex }, () => {
    chrome.runtime.sendMessage({ action: "update_ui" });
    if (nextIndex < totalSteps) {
      executeCurrentStep();
    } else {
      // Complete flow
      chrome.storage.local.set({ isPlaying: false }, () => {
        chrome.runtime.sendMessage({ action: "update_ui" });
        alert("🎉 Aegis Flow completed successfully!");
      });
    }
  });
}

function updateStepIndex(index, callback) {
  chrome.storage.local.set({ currentStepIndex: index }, () => {
    chrome.runtime.sendMessage({ action: "update_ui" });
    if (callback) callback();
  });
}

function failFlow(reason) {
  console.error("Flow failed:", reason);
  chrome.storage.local.set({ isPlaying: false }, () => {
    chrome.runtime.sendMessage({ action: "update_ui" });
    alert(`❌ Flow Failed: ${reason}`);
  });
}

// Resilient Element Finder
function findTargetElement(step) {
  // 1. Try CSS selectors in order
  if (step.selectors && step.selectors.length > 0) {
    for (const sel of step.selectors) {
      try {
        const el = document.querySelector(sel);
        if (el && isElementVisible(el)) {
          console.log(`Found element using selector: "${sel}"`);
          return el;
        }
      } catch (err) {
        // Selector syntax error or not found
      }
    }
  }

  // 2. Try XPath query if selector fails
  if (step.selectors) {
    for (const sel of step.selectors) {
      if (sel.startsWith('/') || sel.startsWith('(')) {
        try {
          const result = document.evaluate(sel, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
          const el = result.singleNodeValue;
          if (el && isElementVisible(el)) {
            console.log(`Found element using XPath: "${sel}"`);
            return el;
          }
        } catch (err) {}
      }
    }
  }

  // 3. Semantic Element Matching Fallback
  if (step.semanticTarget) {
    const tgt = step.semanticTarget;
    console.log("Attempting semantic targeting fallback for:", tgt);
    
    // Find all candidate elements matching tag
    const candidates = document.querySelectorAll(tgt.tag || 'button, a, input, select, textarea');
    for (const el of candidates) {
      if (!isElementVisible(el)) continue;
      
      // Match ID
      if (tgt.idAttr && el.id === tgt.idAttr) return el;
      
      // Match Name
      if (tgt.name && el.getAttribute('name') === tgt.name) return el;
      
      // Match Placeholder
      if (tgt.placeholder && el.getAttribute('placeholder') === tgt.placeholder) return el;
      
      // Match Role
      if (tgt.role && el.getAttribute('role') === tgt.role) return el;

      // Match Inner Text (fuzzy match)
      if (tgt.text && el.innerText) {
        const txtA = el.innerText.trim().toLowerCase();
        const txtB = tgt.text.trim().toLowerCase();
        if (txtA.includes(txtB) || txtB.includes(txtA)) {
          return el;
        }
      }
    }
  }

  return null;
}

function isElementVisible(el) {
  const rect = el.getBoundingClientRect();
  if (rect.width === 0 || rect.height === 0) return false;
  const style = window.getComputedStyle(el);
  return style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
}

function highlightElement(el) {
  const originalOutline = el.style.outline;
  const originalTransition = el.style.transition;
  
  el.style.transition = 'outline 0.2s ease-in-out';
  el.style.outline = '4px solid #818cf8';
  
  setTimeout(() => {
    el.style.outline = '2px solid #818cf8';
    setTimeout(() => {
      el.style.outline = originalOutline;
      el.style.transition = originalTransition;
    }, 800);
  }, 200);
}

function performAction(el, step) {
  try {
    el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    
    if (step.action === "click") {
      el.focus();
      // Trigger mouse events to simulate actual human clicks
      const mousedown = new MouseEvent('mousedown', { bubbles: true, cancelable: true, view: window });
      const mouseup = new MouseEvent('mouseup', { bubbles: true, cancelable: true, view: window });
      const click = new MouseEvent('click', { bubbles: true, cancelable: true, view: window });
      
      el.dispatchEvent(mousedown);
      el.dispatchEvent(mouseup);
      el.click();
      return true;
    }
    
    if (step.action === "type") {
      el.focus();
      el.value = step.value;
      
      // Dispatch necessary dynamic UI input events
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      el.dispatchEvent(new Event('blur', { bubbles: true }));
      return true;
    }
    
    if (step.action === "select") {
      el.focus();
      // Try setting selected index or matching value/text
      let matched = false;
      for (let i = 0; i < el.options.length; i++) {
        if (el.options[i].text === step.value || el.options[i].value === step.value) {
          el.selectedIndex = i;
          matched = true;
          break;
        }
      }
      if (!matched) {
        // Try direct index
        const idx = parseInt(step.value);
        if (!isNaN(idx) && idx < el.options.length) {
          el.selectedIndex = idx;
          matched = true;
        }
      }
      
      if (matched) {
        el.dispatchEvent(new Event('change', { bubbles: true }));
        return true;
      }
      return false;
    }
    
    return false;
  } catch (err) {
    console.error("Action dispatch error:", err);
    return false;
  }
}

function skipStep(currentIndex, totalSteps) {
  const nextIndex = currentIndex + 1;
  chrome.storage.local.get(['skippedSteps'], (storageRes) => {
    const skipped = storageRes.skippedSteps || [];
    if (!skipped.includes(currentIndex)) {
      skipped.push(currentIndex);
    }
    chrome.storage.local.set({ 
      currentStepIndex: nextIndex,
      skippedSteps: skipped
    }, () => {
      chrome.runtime.sendMessage({ action: "update_ui" });
      if (nextIndex < totalSteps) {
        executeCurrentStep();
      } else {
        chrome.storage.local.set({ isPlaying: false }, () => {
          chrome.runtime.sendMessage({ action: "update_ui" });
          alert("🎉 Aegis Flow completed successfully!");
        });
      }
    });
  });
}

function shouldSkipOptionalStep(step) {
  if (!step.optional) return false;
  
  if (step.condition) {
    return !isConditionMet(step.condition);
  }
  
  if (step.selectors && step.selectors.length > 0) {
    for (const sel of step.selectors) {
      try {
        if (document.querySelector(sel)) {
          return false;
        }
      } catch (e) {}
    }
    return true; // None of the selectors exist, skip
  }
  return false;
}

function isConditionMet(cond) {
  if (cond.type === "element_exists") {
    const selectors = Array.isArray(cond.selectors) ? cond.selectors : [cond.selector];
    for (const sel of selectors) {
      try {
        const el = document.querySelector(sel);
        if (el && isElementVisible(el)) {
          return true;
        }
      } catch (err) {}
    }
    return false;
  }
  return true;
}

