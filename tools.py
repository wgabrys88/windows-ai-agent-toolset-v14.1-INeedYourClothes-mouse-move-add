""" 
Docstring for tools.py

"""

import ctypes
import ctypes.wintypes as w
import time

# Constants for SendInput events
INPUT_MOUSE    = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE      = 0x0001
MOUSEEVENTF_ABSOLUTE  = 0x8000
MOUSEEVENTF_LEFTDOWN  = 0x0002
MOUSEEVENTF_LEFTUP    = 0x0004
MOUSEEVENTF_WHEEL     = 0x0800
MOUSEEVENTF_HWHEEL    = 0x01000

KEYEVENTF_KEYUP   = 0x0002
KEYEVENTF_UNICODE = 0x0004

ULONG_PTR = ctypes.c_size_t  # Unsigned pointer-sized type for dwExtraInfo

# Define INPUT structures for SendInput
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", w.LONG),
        ("dy", w.LONG),
        ("mouseData", w.DWORD),
        ("dwFlags", w.DWORD),
        ("time", w.DWORD),
        ("dwExtraInfo", ULONG_PTR)
    ]

class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", w.WORD),
        ("wScan", w.WORD),
        ("dwFlags", w.DWORD),
        ("time", w.DWORD),
        ("dwExtraInfo", ULONG_PTR)
    ]

class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", w.DWORD),
        ("wParamL", w.WORD),
        ("wParamH", w.WORD)
    ]

class _INPUTunion(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]

class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [("type", w.DWORD), ("union", _INPUTunion)]

# Load User32 and define SendInput function
user32 = ctypes.WinDLL("user32", use_last_error=True)
SendInput = user32.SendInput
SendInput.argtypes = (w.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
SendInput.restype  = w.UINT

def set_dpi_awareness():
    """
    Enable high-DPI awareness for the process to ensure full-resolution screenshots.
    """
    try:
        shcore = ctypes.WinDLL("Shcore", use_last_error=True)
        # Set process DPI awareness to Per-Monitor DPI Aware (value 2)
        shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

def mouse_move(x_pixel, y_pixel):
    """
    Move the mouse to the specified pixel coordinates without clicking.
    """
    # Normalize coordinates to 0–65535 for absolute positioning (for SendInput)
    screen_width  = user32.GetSystemMetrics(0)
    screen_height = user32.GetSystemMetrics(1)
    abs_x = int(x_pixel * 65535 / (screen_width - 1))
    abs_y = int(y_pixel * 65535 / (screen_height - 1))
    
    # Prepare INPUT event: move only
    inputs = (INPUT * 1)()
    # Mouse move (absolute position)
    inputs[0].type = INPUT_MOUSE
    inputs[0].mi = MOUSEINPUT(abs_x, abs_y, 0,
                               MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                               0, 0)
    
    # Inject event
    sent = SendInput(1, inputs, ctypes.sizeof(INPUT))
    if sent != 1:
        raise ctypes.WinError(ctypes.get_last_error())
    time.sleep(0.05)  # 50ms delay for Windows to process input events

def mouse_click(x_pixel, y_pixel):
    """
    Move the mouse to the specified pixel coordinates and perform a left click.
    """
    # Normalize coordinates to 0–65535 for absolute positioning (for SendInput)
    screen_width  = user32.GetSystemMetrics(0)
    screen_height = user32.GetSystemMetrics(1)
    abs_x = int(x_pixel * 65535 / (screen_width - 1))
    abs_y = int(y_pixel * 65535 / (screen_height - 1))
    
    # Prepare three INPUT events: move, left down, left up
    inputs = (INPUT * 3)()
    # Mouse move (absolute position)
    inputs[0].type = INPUT_MOUSE
    inputs[0].mi = MOUSEINPUT(abs_x, abs_y, 0,
                               MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                               0, 0)
    # Left button down
    inputs[1].type = INPUT_MOUSE
    inputs[1].mi = MOUSEINPUT(abs_x, abs_y, 0,
                               MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_LEFTDOWN,
                               0, 0)
    # Left button up
    inputs[2].type = INPUT_MOUSE
    inputs[2].mi = MOUSEINPUT(abs_x, abs_y, 0,
                               MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_LEFTUP,
                               0, 0)
    
    # Inject all events
    sent = SendInput(3, inputs, ctypes.sizeof(INPUT))
    if sent != 3:
        raise ctypes.WinError(ctypes.get_last_error())
    time.sleep(0.05)  # 50ms delay for Windows to process input events

def type_text(text):
    """
    Type the given text string via synthetic keyboard events (Unicode).
    """
    for char in text:
        # Encode character in UTF-16 (little-endian) for Unicode input
        utf16 = char.encode('utf-16le')
        # Send one or two code units depending on the character
        for i in range(0, len(utf16), 2):
            code_unit = utf16[i] | (utf16[i+1] << 8)
            # Key down (with UNICODE flag)
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.ki = KEYBDINPUT(0, code_unit, KEYEVENTF_UNICODE, 0, 0)
            if SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
                raise ctypes.WinError(ctypes.get_last_error())
            # Key up (set KEYEVENTF_KEYUP flag)
            inp.ki.dwFlags |= KEYEVENTF_KEYUP
            if SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
                raise ctypes.WinError(ctypes.get_last_error())
    time.sleep(0.05)  # 50ms delay after typing

def scroll(dx=0, dy=0):
    """
    Scroll the mouse wheel. dy for vertical scroll (positive=up, negative=down),
    dx for horizontal scroll (positive=right, negative=left).
    """
    events = []
    # Vertical scroll
    if dy != 0:
        steps = max(1, abs(int(dy)) // 100)  # number of wheel notches
        delta = 120 * (1 if dy > 0 else -1)
        for _ in range(steps):
            inp = INPUT(type=INPUT_MOUSE)
            inp.mi = MOUSEINPUT(0, 0, delta, MOUSEEVENTF_WHEEL, 0, 0)
            events.append(inp)
    # Horizontal scroll
    if dx != 0:
        steps = max(1, abs(int(dx)) // 100)
        delta = 120 * (1 if dx > 0 else -1)
        for _ in range(steps):
            inp = INPUT(type=INPUT_MOUSE)
            inp.mi = MOUSEINPUT(0, 0, delta, MOUSEEVENTF_HWHEEL, 0, 0)
            events.append(inp)
    if not events:
        return
    arr = (INPUT * len(events))(*events)
    sent = SendInput(len(events), arr, ctypes.sizeof(INPUT))
    if sent != len(events):
        raise ctypes.WinError(ctypes.get_last_error())
    time.sleep(0.05)  # 50ms delay for scroll to complete
