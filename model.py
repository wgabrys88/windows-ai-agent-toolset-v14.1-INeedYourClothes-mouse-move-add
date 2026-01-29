""" 
Docstring for model.py

"""

import json
import urllib.request
import base64

# Configuration for the local VLM API
MODEL_NAME = "qwen3-vl-2b-instruct"  # model identifier loaded in LM Studio
API_URL   = "http://localhost:1234/v1/chat/completions"

def call_vlm(goal, history, image_bytes):
    """
    Send the goal, history, and current screenshot to the Vision-Language Model.
    Returns the model's raw response string.
    """
    # Encode image to base64 data URI
    b64 = base64.b64encode(image_bytes).decode('ascii')
    data_uri = f"data:image/png;base64,{b64}"
    
    # Construct conversation messages for the model
    system_prompt = (
        "You are an AI agent with vision capabilities, controlling a Windows PC via tools. "
        "Output actions in JSON only. Available tools:\n"
        "- click: {\"tool\": \"click\", \"x\": <number 0-1000>, \"y\": <number 0-1000>, \"justification\": \"...\"}\n"
        "- move: {\"tool\": \"move\", \"x\": <number 0-1000>, \"y\": <number 0-1000>, \"justification\": \"...\"}\n"
        "- type: {\"tool\": \"type\", \"text\": \"...\", \"justification\": \"...\"}\n"
        "- scroll: {\"tool\": \"scroll\", \"dx\": <number>, \"dy\": <number>, \"justification\": \"...\"}\n"
        "- done: {\"tool\": \"done\", \"justification\": \"...\"}\n"
        "IMPORTANT: x, y, dx, and dy must be single numbers (not arrays). "
        "Coordinates are normalized 0-1000 (top-left to bottom-right). "
        "Use 'move' to move mouse cursor without clicking. "
        "Provide reasoning in 'justification'. "
        "Respond with a single valid JSON object only, no markdown, no extra text."
    )
    
    user_text = f"Goal: {goal}\n"
    if history:
        user_text += "History:\n"
        for i, (action, justification, result) in enumerate(history, start=1):
            user_text += f"Step {i}: Action = {action}, Justification = {justification}, Result = {result}\n"
    user_text += "Now observe the current screen (image below) and decide the next action."
    
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": [
            {"type": "text",  "text": user_text},
            {"type": "image", "image_url": {"url": data_uri, "detail": "auto"}}
        ]}
    ]
    
    payload = {
        "model": MODEL_NAME,
        "messages": messages,
        "temperature": 0.0
    }
    
    req = urllib.request.Request(API_URL,
                                 data=json.dumps(payload).encode('utf-8'),
                                 headers={"Content-Type": "application/json"})
    
    with urllib.request.urlopen(req, timeout=60) as resp:
        resp_data = json.load(resp)
    
    # Extract assistant's response content
    choices = resp_data.get("choices")
    if not choices:
        raise RuntimeError("No choices in model response")
    message = choices[0].get("message", {})
    content = message.get("content", "")
    
    # If content is provided as a list of parts, concatenate any text parts
    if isinstance(content, list):
        content = "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    
    return content if isinstance(content, str) else str(content)
