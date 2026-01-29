""" 
Docstring for agent.py

Windows AI Agent Toolset - Combined v1-v12 with v13 Live Annotations
https://github.com/wgabrys88/windows-ai-agent-toolset-v1
https://github.com/wgabrys88/windows-ai-agent-toolset-v12-The-Mask
https://github.com/wgabrys88/windows-ai-agent-toolset-v13-annotations

This agent integrates all features from versions 1-12 and adds the live visual 
annotation overlay from v13. The overlay draws the model's chosen actions 
(crosshair for clicks, rectangles/arrows for scrolls, text for typing) on a 
topmost transparent window, and embeds the same annotations into screenshots.
It retains high-DPI support, normalized coordinates, JSON tool commands with 
justifications, and robust logging from <SIGNUM> versions.

External References:
- Wojciech Gabrys - Windows AI Agent Toolset v2 (LinkedIn) - High-DPI scaling, 
  resolution independence.
- Wojciech Gabrys - Windows AI Agent Toolset v4 (LinkedIn) - JSON messaging, 
  dual-image comparison, debug log parsing.
- Windows AI Agent Toolset v13 (GitHub) - Live annotation overlay (transparent, 
  click-through, always on top) for visual action cues.
- Dariusz K. - "Generating a PNG File in Python" (2021) - Manual PNG encoding 
  inspiration (writing PNG chunks via zlib compression).
"""

import os
import sys
import time
import json
from tools import set_dpi_awareness, mouse_click, mouse_move, type_text, scroll
from vision import capture_screen, init_overlay, update_overlay, close_overlay
from model import call_vlm

def main():
    # Prompt user for goal
    goal = input("Enter the goal for the AI agent: ").strip()
    if not goal:
        print("No goal provided. <SIGNUM>.")
        return
    # Set up output directory for logs and screenshots
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join("dump", f"run_{timestamp}")
    os.makedirs(run_dir, exist_ok=True)
    log_path = os.path.join(run_dir, "log.txt")
    # Initialize DPI awareness for high-DPI support
    set_dpi_awareness()
    # Initialize the always-on-top overlay for live annotations (v13 feature)
    init_overlay()
    history = []  # store tuples of (action, justification, result)
    step = 0
    with open(log_path, "w", encoding="utf-8") as log_file:
        log_file.write(f"Goal: {goal}\n")
        log_file.flush()
        # Initial screenshot (no annotations yet)
        img_path = os.path.join(run_dir, f"step{step}_screen.png")
        image_bytes = capture_screen(img_path)  # initial state capture
        log_file.write(f"Step {step}: Initial screenshot saved to {img_path}\n")
        log_file.flush()
        # Main action loop (limit to 100 steps to avoid infinite loops)
        for step in range(1, 101):
            # Call the Vision-Language Model to decide next action
            try:
                response = call_vlm(goal, history, image_bytes)
            except Exception as e:
                print(f"Model call failed: {e}")
                log_file.write(f"Error: model call failed at step {step}: {e}\n")
                break
            # Parse JSON command from model response
            response_str = response.strip()
            # Remove markdown code fences if present
            if response_str.startswith("```"):
                response_str = response_str.strip("` \n")
            # Extract JSON object from the response text
            start_idx = response_str.find('{')
            end_idx = response_str.rfind('}')
            if start_idx != -1 and end_idx != -1:
                response_str = response_str[start_idx:end_idx+1]
            try:
                cmd = json.loads(response_str)
            except json.JSONDecodeError as je:
                print(f"Failed to parse JSON at step {step}: {je}")
                log_file.write(f"Error: Failed to parse JSON at step {step}: {je}\n")
                break
            # Ensure a tool command is present in the parsed JSON
            if "tool" not in cmd:
                print("No tool specified by model. Stopping.")
                log_file.write("Error: No tool in model response.\n")
                break
            tool = cmd["tool"]
            justification = cmd.get("justification", "")
            result_text = ""
            try:
                annotation_data = None  # prepare annotation info for screenshot
                if tool == "done":
                    # Agent signals completion
                    log_file.write(f"Step {step}: DONE. Justification: {justification}\n")
                    print("Agent indicated task completion.")
                    break
                elif tool == "click":
                    # Handle both single values and lists (model sometimes returns lists)
                    x_raw = cmd.get("x", 0)
                    y_raw = cmd.get("y", 0)
                    
                    try:
                        x_norm = float(x_raw[0]) if isinstance(x_raw, list) else float(x_raw)
                        y_norm = float(y_raw[0]) if isinstance(y_raw, list) else float(y_raw)
                    except (TypeError, IndexError, ValueError) as e:
                        result_text = f"Invalid coordinates: x={x_raw}, y={y_raw}, error={e}"
                        print(result_text)
                        log_file.write(f"Error at step {step}: {result_text}\n")
                        break
                    
                    # Convert normalized coordinates (0–1000) to actual pixel coordinates
                    import ctypes
                    screen_w = ctypes.windll.user32.GetSystemMetrics(0)
                    screen_h = ctypes.windll.user32.GetSystemMetrics(1)
                    px = int(x_norm * screen_w / 1000.0)
                    py = int(y_norm * screen_h / 1000.0)
                    
                    # Update live overlay: draw crosshair and justification text
                    update_overlay("click", x=px, y=py, justification=justification)
                    mouse_click(px, py)  # perform the actual click
                    result_text = "Click executed"
                    
                    # Prepare annotation data to embed in the screenshot
                    annotation_data = {"tool": "click", "px": px, "py": py, "justification": justification}
                
                elif tool == "move":
                    # Handle both single values and lists
                    x_raw = cmd.get("x", 0)
                    y_raw = cmd.get("y", 0)
                    
                    try:
                        x_norm = float(x_raw[0]) if isinstance(x_raw, list) else float(x_raw)
                        y_norm = float(y_raw[0]) if isinstance(y_raw, list) else float(y_raw)
                    except (TypeError, IndexError, ValueError) as e:
                        result_text = f"Invalid coordinates: x={x_raw}, y={y_raw}, error={e}"
                        print(result_text)
                        log_file.write(f"Error at step {step}: {result_text}\n")
                        break
                    
                    # Convert normalized coordinates (0–1000) to actual pixel coordinates
                    import ctypes
                    screen_w = ctypes.windll.user32.GetSystemMetrics(0)
                    screen_h = ctypes.windll.user32.GetSystemMetrics(1)
                    px = int(x_norm * screen_w / 1000.0)
                    py = int(y_norm * screen_h / 1000.0)
                    
                    # Update live overlay: draw arrow pointing to target
                    update_overlay("move", x=px, y=py, justification=justification)
                    mouse_move(px, py)  # perform the actual move
                    result_text = f"Mouse moved to ({px}, {py})"
                    
                    # Prepare annotation data to embed in the screenshot
                    annotation_data = {"tool": "move", "px": px, "py": py, "justification": justification}
                
                elif tool == "type":
                    text = cmd.get("text", "")
                    # Update live overlay: show what is being typed (justification and text)
                    update_overlay("type", text=str(text), justification=justification)
                    type_text(str(text))
                    result_text = f'Typed "{text}"'
                    annotation_data = {"tool": "type", "text": str(text), "justification": justification}
                
                elif tool == "scroll":
                    dx_raw = cmd.get("dx", 0)
                    dy_raw = cmd.get("dy", 0)
                    
                    try:
                        dx = float(dx_raw[0]) if isinstance(dx_raw, list) else float(dx_raw)
                        dy = float(dy_raw[0]) if isinstance(dy_raw, list) else float(dy_raw)
                    except (TypeError, IndexError, ValueError) as e:
                        result_text = f"Invalid scroll values: dx={dx_raw}, dy={dy_raw}, error={e}"
                        print(result_text)
                        log_file.write(f"Error at step {step}: {result_text}\n")
                        break
                    
                    # Update live overlay: draw scroll region highlight and direction arrow(s)
                    update_overlay("scroll", dx=dx, dy=dy, justification=justification)
                    scroll(dx, dy)
                    result_text = f"Scrolled (dx={dx}, dy={dy})"
                    annotation_data = {"tool": "scroll", "dx": dx, "dy": dy, "justification": justification}
                
                else:
                    result_text = f"Unknown tool '{tool}'"
                    print(f"Unknown tool requested: {tool}")
                    log_file.write(f"Error: Unknown tool '{tool}' at step {step}\n")
                    break
            except Exception as e:
                result_text = f"Action execution failed: {e}"
                print(f"Exception during executing action {tool}: {e}")
            
            # Capture a new screenshot after executing the action (with annotation overlay)
            img_path = os.path.join(run_dir, f"step{step}_screen.png")
            image_bytes = capture_screen(img_path, annotation=annotation_data)
            
            # Check if the screen changed after the action (simple pixel comparison)
            if step >= 1:
                prev_path = os.path.join(run_dir, f"step{step-1}_screen.png")
                try:
                    with open(prev_path, "rb") as fprev, open(img_path, "rb") as fcur:
                        if fprev.read() == fcur.read():
                            result_text += " (Screen unchanged)"
                except Exception:
                    pass
            
            # Log the action, justification, and result
            log_entry = (f"Step {step}: Tool={tool}, Justification=\"{justification}\", "
                         f"Result={result_text}\n")
            log_file.write(log_entry)
            log_file.flush()
            
            # Print progress to console
            print(f"[Step {step}] Tool={tool}, Justification=\"{justification}\", Result={result_text}")
            
            # Update history for the next model prompt
            history.append((tool, justification, result_text))
        else:
            # Loop ended without break (max steps reached)
            print("Max steps reached, stopping.")
            log_file.write("Stopped after reaching max step limit.\n")
    
    # Cleanup: destroy the overlay window after agent finishes
    close_overlay()

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"Agent encountered an error: {e}")
