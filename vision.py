""" 
Docstring for vision.py - MODIFIED for configurable screenshot downsampling

RESOLUTION CONFIGURATION (change SCREENSHOT_QUALITY to switch):
  SCREENSHOT_QUALITY = 1  →  1536×864 (highest quality, slower)
  SCREENSHOT_QUALITY = 2  →  1024×576 (balanced)
  SCREENSHOT_QUALITY = 3  →  512×288  (fastest, lowest quality) [DEFAULT]

Physical screen remains 1920×1080 for input injection.
Only screenshots sent to model are downsampled.
"""

import ctypes
import ctypes.wintypes as w
import os
import zlib, struct

# ============================================================================
# CONFIGURATION: Set screenshot quality (1=highest, 3=lowest)
# ============================================================================
SCREENSHOT_QUALITY = 3  # Change this value: 1, 2, or 3

# Resolution mapping (do not modify unless changing available options)
_QUALITY_RESOLUTIONS = {
    1: (1536, 864),  # High quality
    2: (1024, 576),  # Medium quality
    3: (512, 288)    # Low quality (default)
}

SCREENSHOT_WIDTH, SCREENSHOT_HEIGHT = _QUALITY_RESOLUTIONS[SCREENSHOT_QUALITY]
# ============================================================================

# Define missing handle types not present in ctypes.wintypes
HICON = w.HANDLE
HCURSOR = w.HANDLE
HBRUSH = w.HANDLE
HGDIOBJ = w.HANDLE

# Structures for bitmap and cursor info (for screen capture)
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize",       w.DWORD),
        ("biWidth",      w.LONG),
        ("biHeight",     w.LONG),
        ("biPlanes",     w.WORD),
        ("biBitCount",   w.WORD),
        ("biCompression", w.DWORD),
        ("biSizeImage",   w.DWORD),
        ("biXPelsPerMeter", w.LONG),
        ("biYPelsPerMeter", w.LONG),
        ("biClrUsed",      w.DWORD),
        ("biClrImportant", w.DWORD)
    ]

class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", ctypes.c_uint * 1)]

class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize",   w.DWORD),
        ("flags",    w.DWORD),
        ("hCursor",  HCURSOR),
        ("ptScreenPos", w.POINT)
    ]

# Load GDI32 and User32 libraries
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Set return type for GDI functions
gdi32.GetStockObject.restype = HGDIOBJ

# Window and layering constants
WS_EX_TOPMOST    = 0x00000008
WS_EX_LAYERED    = 0x00080000
WS_EX_TRANSPARENT= 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP         = 0x80000000
SW_SHOWNOACTIVATE= 4
ULW_ALPHA        = 0x00000002  # UpdateLayeredWindow flag for per-pixel alpha

# Structure for UpdateLayeredWindow blending
class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte)
    ]

# Define signed pointer types for window procedure
LRESULT = ctypes.c_int64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long
WPARAM = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint
LPARAM = ctypes.c_int64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_long

# Define WNDPROC callback type with correct signature
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, WPARAM, LPARAM)

# Explicitly define DefWindowProcW signature
user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT

# Default window procedure (calls DefWindowProcW)
def _wnd_proc(hwnd, msg, wparam, lparam):
    # Minimal handling: we don't intercept any events specially
    if msg == 2:  # WM_DESTROY
        user32.PostQuitMessage(0)
        return 0
    return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

_wnd_proc_func = WNDPROC(_wnd_proc)  # ensure it stays alive

# Window class for overlay
class WNDCLASS(ctypes.Structure):
    _fields_ = [
        ("style",      ctypes.c_uint),
        ("lpfnWndProc", ctypes.c_void_p),  # pointer to window procedure
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance",  w.HINSTANCE),
        ("hIcon",      HICON),
        ("hCursor",    HCURSOR),
        ("hbrBackground", HBRUSH),
        ("lpszMenuName",  w.LPCWSTR),
        ("lpszClassName", w.LPCWSTR)
    ]

# Global variables for overlay components
overlay_hwnd    = None
overlay_hdc     = None
overlay_hbitmap = None
overlay_bits    = None
overlay_width   = 0
overlay_height  = 0

def init_overlay():
    """
    Create a transparent, click-through overlay window for live annotations.
    """
    global overlay_hwnd, overlay_hdc, overlay_hbitmap, overlay_bits, overlay_width, overlay_height
    # Determine screen size for overlay window and bitmap
    overlay_width  = user32.GetSystemMetrics(0)
    overlay_height = user32.GetSystemMetrics(1)
    hInstance = kernel32.GetModuleHandleW(None)
    class_name = "OverlayWindowClass"
    # Register window class for the overlay
    wc = WNDCLASS()
    wc.style = 0
    wc.lpfnWndProc = ctypes.cast(_wnd_proc_func, ctypes.c_void_p)
    wc.cbClsExtra = wc.cbWndExtra = 0
    wc.hInstance = hInstance
    wc.hIcon = None
    wc.hCursor = user32.LoadCursorW(None, ctypes.c_int(32512))  # IDC_ARROW
    wc.hbrBackground = None
    wc.lpszMenuName = None
    wc.lpszClassName = class_name
    atom = user32.RegisterClassW(ctypes.byref(wc))
    if atom == 0:
        err = ctypes.get_last_error()
        if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS
            raise ctypes.WinError(err)
    # Create the overlay window (layered, transparent, topmost, no activation)
    ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE
    style = WS_POPUP
    overlay_hwnd = user32.CreateWindowExW(ex_style, class_name, "Overlay", style,
                                         0, 0, overlay_width, overlay_height,
                                         0, 0, hInstance, None)
    if not overlay_hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    # Create a compatible memory DC and 32-bit bitmap for overlay content
    overlay_hdc = gdi32.CreateCompatibleDC(0)
    bmi = BITMAPINFO()
    ctypes.memset(ctypes.byref(bmi), 0, ctypes.sizeof(bmi))
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = overlay_width
    bmi.bmiHeader.biHeight = -overlay_height  # top-down DIB for correct orientation
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32  # 32-bit with alpha
    bmi.bmiHeader.biCompression = 0  # BI_RGB (no compression)
    bmi.bmiHeader.biSizeImage = 0
    bmi.bmiHeader.biXPelsPerMeter = 0
    bmi.bmiHeader.biYPelsPerMeter = 0
    bmi.bmiHeader.biClrUsed = 0
    bmi.bmiHeader.biClrImportant = 0
    overlay_bits = ctypes.c_void_p()
    overlay_hbitmap = gdi32.CreateDIBSection(0, ctypes.byref(bmi), 0,
                                            ctypes.byref(overlay_bits), None, 0)
    if not overlay_hbitmap:
        raise ctypes.WinError(ctypes.get_last_error())
    gdi32.SelectObject(overlay_hdc, overlay_hbitmap)
    # Initialize overlay as fully transparent
    ctypes.memset(overlay_bits, 0, overlay_width * overlay_height * 4)
    blend = BLENDFUNCTION(0, 0, 255, 1)  # use per-pixel alpha
    size = w.SIZE(overlay_width, overlay_height)
    pt_src = w.POINT(0, 0)
    pt_dest = w.POINT(0, 0)
    user32.UpdateLayeredWindow(overlay_hwnd, 0,
                               ctypes.byref(pt_dest), ctypes.byref(size),
                               overlay_hdc, ctypes.byref(pt_src),
                               0, ctypes.byref(blend), ULW_ALPHA)
    # Show the overlay without taking focus
    user32.ShowWindow(overlay_hwnd, SW_SHOWNOACTIVATE)

def update_overlay(tool, x=None, y=None, dx=None, dy=None, text=None, justification=""):
    """
    Draw an annotation for the given action on the overlay and refresh it.
    - tool: "click", "move", "scroll", "type" (or others if extended)
    - x,y: coordinates for clicks/moves (pixels)
    - dx,dy: scroll deltas
    - text: text being typed (for type tool)
    - justification: the model's justification/reasoning for the action
    """
    if overlay_hwnd is None:
        return  # Overlay not initialized
    # Clear overlay bitmap to fully transparent
    ctypes.memset(overlay_bits, 0, overlay_width * overlay_height * 4)
    # Prepare for drawing
    pix_ptr = ctypes.cast(overlay_bits, ctypes.POINTER(ctypes.c_uint32))
    RED    = 0xFFFF0000  # ARGB: Alpha=FF, Red=FF
    GREEN  = 0xFF00FF00  # ARGB: Alpha=FF, Green=FF
    YELLOW = 0xFFFFFF00  # ARGB: Alpha=FF, Red=FF, Green=FF (yellow)
    
    # Determine shapes and text based on tool
    if tool == "click":
        px = int(x if x is not None else 0)
        py = int(y if y is not None else 0)
        # Draw crosshair (horizontal and vertical lines)
        x1 = 0 if px < 10 else px - 10
        x2 = overlay_width - 1 if px + 10 >= overlay_width else px + 10
        y1 = 0 if py < 10 else py - 10
        y2 = overlay_height - 1 if py + 10 >= overlay_height else py + 10
        for ix in range(x1, x2 + 1):
            pix_ptr[py * overlay_width + ix] = RED
        for iy in range(y1, y2 + 1):
            pix_ptr[iy * overlay_width + px] = RED
        # Position for justification text (offset from click point)
        tx = px + 10
        ty = py + 10
        if tx > overlay_width - 100: tx = px - 100 if px >= 100 else 0
        if ty > overlay_height - 20: ty = py - 20 if py >= 20 else 0
        text_str = justification
    
    elif tool == "move":
        px = int(x if x is not None else 0)
        py = int(y if y is not None else 0)
        # Draw a simple arrow pointing to target location (green color for move)
        # Arrow: start from current cursor position if available, else center
        ci = CURSORINFO()
        ci.cbSize = ctypes.sizeof(CURSORINFO)
        if user32.GetCursorInfo(ctypes.byref(ci)) and ci.flags == 1:
            start_x = ci.ptScreenPos.x
            start_y = ci.ptScreenPos.y
        else:
            start_x = overlay_width // 2
            start_y = overlay_height // 2
        
        # Draw line from start to target
        dx_arrow = px - start_x
        dy_arrow = py - start_y
        length = max(1, int((dx_arrow**2 + dy_arrow**2)**0.5))
        
        for i in range(length):
            line_x = int(start_x + dx_arrow * i / length)
            line_y = int(start_y + dy_arrow * i / length)
            if 0 <= line_x < overlay_width and 0 <= line_y < overlay_height:
                pix_ptr[line_y * overlay_width + line_x] = GREEN
        
        # Draw arrowhead at target (simple triangle)
        for i in range(8):
            for j in range(8):
                arrow_x = px - 4 + i
                arrow_y = py - 4 + j
                if 0 <= arrow_x < overlay_width and 0 <= arrow_y < overlay_height:
                    pix_ptr[arrow_y * overlay_width + arrow_x] = GREEN
        
        # Position for justification text
        tx = px + 10
        ty = py + 10
        if tx > overlay_width - 100: tx = px - 100 if px >= 100 else 0
        if ty > overlay_height - 20: ty = py - 20 if py >= 20 else 0
        text_str = justification
    
    elif tool == "scroll":
        # Draw a rectangle border around the screen
        for ix in range(overlay_width):
            pix_ptr[0 * overlay_width + ix] = RED           # top border
            pix_ptr[(overlay_height - 1) * overlay_width + ix] = RED  # bottom border
        for iy in range(overlay_height):
            pix_ptr[iy * overlay_width + 0] = RED           # left border
            pix_ptr[iy * overlay_width + (overlay_width - 1)] = RED   # right border
        # Draw scroll direction arrows at edges
        cx = overlay_width // 2
        cy = overlay_height // 2
        dx_val = float(dx) if dx is not None else 0.0
        dy_val = float(dy) if dy is not None else 0.0
        if dy_val > 0:  # scroll up (content moves up, arrow at top)
            tip_y = 0; base_y = 10 if overlay_height > 10 else overlay_height - 1
            for i in range(6):
                if cx - i >= 0 and tip_y + i <= base_y:
                    pix_ptr[(tip_y + i) * overlay_width + (cx - i)] = RED
                if cx + i < overlay_width and tip_y + i <= base_y:
                    pix_ptr[(tip_y + i) * overlay_width + (cx + i)] = RED
        if dy_val < 0:  # scroll down (arrow at bottom)
            tip_y = overlay_height - 1; base_y = overlay_height - 11 if overlay_height > 10 else 0
            for i in range(6):
                if cx - i >= 0 and tip_y - i >= base_y:
                    pix_ptr[(tip_y - i) * overlay_width + (cx - i)] = RED
                if cx + i < overlay_width and tip_y - i >= base_y:
                    pix_ptr[(tip_y - i) * overlay_width + (cx + i)] = RED
        if dx_val > 0:  # scroll right (arrow at right)
            tip_x = overlay_width - 1; base_x = overlay_width - 11 if overlay_width > 10 else 0
            for i in range(6):
                if cy - i >= 0 and tip_x - i >= base_x:
                    pix_ptr[(cy - i) * overlay_width + (tip_x - i)] = RED
                if cy + i < overlay_height and tip_x - i >= base_x:
                    pix_ptr[(cy + i) * overlay_width + (tip_x - i)] = RED
        if dx_val < 0:  # scroll left (arrow at left)
            tip_x = 0; base_x = 10 if overlay_width > 10 else overlay_width - 1
            for i in range(6):
                if cy - i >= 0 and tip_x + i <= base_x:
                    pix_ptr[(cy - i) * overlay_width + (tip_x + i)] = RED
                if cy + i < overlay_height and tip_x + i <= base_x:
                    pix_ptr[(cy + i) * overlay_width + (tip_x + i)] = RED
        # Position for justification text (top-left corner)
        tx = 10
        ty = 10
        text_str = justification
    
    elif tool == "type":
        tx = 10
        ty = overlay_height - 30 if overlay_height > 30 else 0
        text_val = str(text) if text is not None else ""
        # Show what is being typed; include justification if available
        if justification:
            text_str = f'{justification} (Typed "{text_val}")'
        else:
            text_str = f'Typed "{text_val}"'
    
    else:
        # Other tools (if any) – just display justification text
        tx = 10
        ty = 10
        text_str = justification
    
    # Draw the text string onto the overlay bitmap using GDI
    if text_str is None:
        text_str = ""
    hfont = gdi32.GetStockObject(17)  # DEFAULT_GUI_FONT
    old_font = gdi32.SelectObject(overlay_hdc, hfont) if hfont else None
    gdi32.SetTextColor(overlay_hdc, 0x00FFFF00)  # Yellow text
    gdi32.SetBkMode(overlay_hdc, 1)  # TRANSPARENT background for text
    c_text = ctypes.c_wchar_p(text_str)
    gdi32.TextOutW(overlay_hdc, tx, ty, c_text, len(text_str))
    if old_font:
        gdi32.SelectObject(overlay_hdc, old_font)
    
    # Ensure text pixels have full opacity (alpha=0xFF) since GDI text drawing might not set alpha
    # We scan a bounding box around the text for any non-transparent pixels and set their alpha.
    text_w = min(len(text_str) * 10, overlay_width - tx)  # rough width estimate
    text_h = 20  # approximate text height
    for j in range(int(text_h)):
        if ty + j < 0 or ty + j >= overlay_height:
            break
        for i in range(int(text_w)):
            if tx + i < 0 or tx + i >= overlay_width:
                break
            idx = (ty + j) * overlay_width + (tx + i)
            # If any color component is non-zero, set alpha to 0xFF
            if pix_ptr[idx] & 0x00FFFFFF:
                pix_ptr[idx] |= 0xFF000000
    
    # Update the layered window with the new overlay bitmap
    size = w.SIZE(overlay_width, overlay_height)
    pt_src = w.POINT(0, 0)
    pt_dest = w.POINT(0, 0)
    blend = BLENDFUNCTION(0, 0, 255, 1)
    user32.UpdateLayeredWindow(overlay_hwnd, 0,
                               ctypes.byref(pt_dest), ctypes.byref(size),
                               overlay_hdc, ctypes.byref(pt_src),
                               0, ctypes.byref(blend), ULW_ALPHA)

def close_overlay():
    """
    Destroy the overlay window and release GDI resources.
    """
    global overlay_hwnd, overlay_hdc, overlay_hbitmap, overlay_bits
    if overlay_hwnd:
        user32.DestroyWindow(overlay_hwnd)
    if overlay_hbitmap:
        gdi32.DeleteObject(overlay_hbitmap)
    if overlay_hdc:
        gdi32.DeleteDC(overlay_hdc)
    # Optionally unregister the window class (not strictly necessary on process exit)
    class_name = "OverlayWindowClass"
    hInstance = kernel32.GetModuleHandleW(None)
    user32.UnregisterClassW(class_name, hInstance)
    overlay_hwnd = None
    overlay_hdc = None
    overlay_hbitmap = None
    overlay_bits = None

def _bilinear_downsample(src_bgra, src_w, src_h, dst_w, dst_h):
    """
    Downsample BGRA image using bilinear interpolation.
    Returns downsampled BGRA bytes.
    """
    dst_size = dst_w * dst_h * 4
    dst_bgra = bytearray(dst_size)
    
    x_ratio = (src_w - 1) / dst_w
    y_ratio = (src_h - 1) / dst_h
    
    for dst_y in range(dst_h):
        for dst_x in range(dst_w):
            src_x = dst_x * x_ratio
            src_y = dst_y * y_ratio
            
            x1 = int(src_x)
            y1 = int(src_y)
            x2 = min(x1 + 1, src_w - 1)
            y2 = min(y1 + 1, src_h - 1)
            
            x_weight = src_x - x1
            y_weight = src_y - y1
            
            # Sample 4 neighboring pixels
            idx_tl = (y1 * src_w + x1) * 4
            idx_tr = (y1 * src_w + x2) * 4
            idx_bl = (y2 * src_w + x1) * 4
            idx_br = (y2 * src_w + x2) * 4
            
            dst_idx = (dst_y * dst_w + dst_x) * 4
            
            for channel in range(4):  # B, G, R, A
                tl = src_bgra[idx_tl + channel]
                tr = src_bgra[idx_tr + channel]
                bl = src_bgra[idx_bl + channel]
                br = src_bgra[idx_br + channel]
                
                top = tl * (1 - x_weight) + tr * x_weight
                bottom = bl * (1 - x_weight) + br * x_weight
                value = top * (1 - y_weight) + bottom * y_weight
                
                dst_bgra[dst_idx + channel] = int(value)
    
    return bytes(dst_bgra)

def capture_screen(filename, annotation=None):
    """
    Capture the entire primary screen (with cursor), annotate if requested, 
    downsample to configured resolution, save to a PNG file, and return the image bytes.
    """
    # Get screen dimensions
    screen_dc = user32.GetDC(0)
    src_width  = user32.GetSystemMetrics(0)
    src_height = user32.GetSystemMetrics(1)
    
    # Target downscaled resolution (from configuration)
    dst_width  = SCREENSHOT_WIDTH
    dst_height = SCREENSHOT_HEIGHT
    
    # Create a compatible memory DC and a 32-bit DIB section bitmap
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    bmi = BITMAPINFO()
    ctypes.memset(ctypes.byref(bmi), 0, ctypes.sizeof(bmi))
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = src_width
    bmi.bmiHeader.biHeight = -src_height  # top-down DIB
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32  # 32-bit BGRA
    bmi.bmiHeader.biCompression = 0  # BI_RGB
    bmi.bmiHeader.biSizeImage = 0
    bmi.bmiHeader.biXPelsPerMeter = 0
    bmi.bmiHeader.biYPelsPerMeter = 0
    bmi.bmiHeader.biClrUsed = 0
    bmi.bmiHeader.biClrImportant = 0
    ppvBits = ctypes.c_void_p()
    hbitmap = gdi32.CreateDIBSection(screen_dc, ctypes.byref(bmi), 0,
                                     ctypes.byref(ppvBits), None, 0)
    if not hbitmap:
        raise ctypes.WinError(ctypes.get_last_error())
    gdi32.SelectObject(mem_dc, hbitmap)
    # Blit the screen into the memory DC
    SRCCOPY = 0x00CC0020
    if not gdi32.BitBlt(mem_dc, 0, 0, src_width, src_height, screen_dc, 0, 0, SRCCOPY):
        raise ctypes.WinError(ctypes.get_last_error())
    # Draw the cursor onto the captured image (so cursor position is visible)
    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if user32.GetCursorInfo(ctypes.byref(ci)):
        if ci.flags == 1:  # CURSOR_SHOWING
            cursor_x, cursor_y = ci.ptScreenPos.x, ci.ptScreenPos.y
            user32.DrawIcon(mem_dc, cursor_x, cursor_y, ci.hCursor)
    
    # If annotation data is provided, draw the same annotations on the screenshot
    if annotation:
        try:
            tool = annotation.get("tool", "")
        except AttributeError:
            tool = ""  # annotation might be None or not a dict
        
        if tool == "click":
            px = int(annotation.get("px", 0))
            py = int(annotation.get("py", 0))
            # Draw crosshair at (px, py)
            # Horizontal line
            x1 = 0 if px < 10 else px - 10
            x2 = src_width - 1 if px + 10 >= src_width else px + 10
            for ix in range(x1, x2 + 1):
                gdi32.SetPixel(mem_dc, ix, py, 0x000000FF)  # red (0x00BBGGRR)
            # Vertical line
            y1 = 0 if py < 10 else py - 10
            y2 = src_height - 1 if py + 10 >= src_height else py + 10
            for iy in range(y1, y2 + 1):
                gdi32.SetPixel(mem_dc, px, iy, 0x000000FF)
            # Prepare justification text
            tx = px + 10
            ty = py + 10
            if tx > src_width - 100: tx = px - 100 if px >= 100 else 0
            if ty > src_height - 20: ty = py - 20 if py >= 20 else 0
            text_str = annotation.get("justification", "")
        
        elif tool == "move":
            px = int(annotation.get("px", 0))
            py = int(annotation.get("py", 0))
            # Draw arrow to move target (green color)
            # Get current cursor position
            ci = CURSORINFO()
            ci.cbSize = ctypes.sizeof(CURSORINFO)
            if user32.GetCursorInfo(ctypes.byref(ci)) and ci.flags == 1:
                start_x = ci.ptScreenPos.x
                start_y = ci.ptScreenPos.y
            else:
                start_x = src_width // 2
                start_y = src_height // 2
            
            # Draw line from start to target
            dx_arrow = px - start_x
            dy_arrow = py - start_y
            length = max(1, int((dx_arrow**2 + dy_arrow**2)**0.5))
            
            for i in range(length):
                line_x = int(start_x + dx_arrow * i / length)
                line_y = int(start_y + dy_arrow * i / length)
                if 0 <= line_x < src_width and 0 <= line_y < src_height:
                    gdi32.SetPixel(mem_dc, line_x, line_y, 0x0000FF00)  # green
            
            # Draw arrowhead at target
            for i in range(8):
                for j in range(8):
                    arrow_x = px - 4 + i
                    arrow_y = py - 4 + j
                    if 0 <= arrow_x < src_width and 0 <= arrow_y < src_height:
                        gdi32.SetPixel(mem_dc, arrow_x, arrow_y, 0x0000FF00)
            
            tx = px + 10
            ty = py + 10
            if tx > src_width - 100: tx = px - 100 if px >= 100 else 0
            if ty > src_height - 20: ty = py - 20 if py >= 20 else 0
            text_str = annotation.get("justification", "")
        
        elif tool == "scroll":
            dx = annotation.get("dx", 0)
            dy = annotation.get("dy", 0)
            # Draw border rectangle around screenshot
            for ix in range(src_width):
                gdi32.SetPixel(mem_dc, ix, 0,       0x000000FF)  # top border (red)
                gdi32.SetPixel(mem_dc, ix, src_height-1, 0x000000FF)  # bottom border
            for iy in range(src_height):
                gdi32.SetPixel(mem_dc, 0,       iy, 0x000000FF)  # left border
                gdi32.SetPixel(mem_dc, src_width-1, iy, 0x000000FF)  # right border
            # Draw scroll arrows similar to overlay
            cx = src_width // 2
            cy = src_height // 2
            if float(dy) > 0:  # up arrow at top center
                tip_y = 0; base_y = 10 if src_height > 10 else src_height - 1
                for i in range(6):
                    if cx - i >= 0 and tip_y + i <= base_y:
                        gdi32.SetPixel(mem_dc, cx - i, tip_y + i, 0x000000FF)
                    if cx + i < src_width and tip_y + i <= base_y:
                        gdi32.SetPixel(mem_dc, cx + i, tip_y + i, 0x000000FF)
            if float(dy) < 0:  # down arrow at bottom center
                tip_y = src_height - 1; base_y = src_height - 11 if src_height > 10 else 0
                for i in range(6):
                    if cx - i >= 0 and tip_y - i >= base_y:
                        gdi32.SetPixel(mem_dc, cx - i, tip_y - i, 0x000000FF)
                    if cx + i < src_width and tip_y - i >= base_y:
                        gdi32.SetPixel(mem_dc, cx + i, tip_y - i, 0x000000FF)
            if float(dx) > 0:  # right arrow at right center
                tip_x = src_width - 1; base_x = src_width - 11 if src_width > 10 else 0
                for i in range(6):
                    if cy - i >= 0 and tip_x - i >= base_x:
                        gdi32.SetPixel(mem_dc, tip_x - i, cy - i, 0x000000FF)
                    if cy + i < src_height and tip_x - i >= base_x:
                        gdi32.SetPixel(mem_dc, tip_x - i, cy + i, 0x000000FF)
            if float(dx) < 0:  # left arrow at left center
                tip_x = 0; base_x = 10 if src_width > 10 else src_width - 1
                for i in range(6):
                    if cy - i >= 0 and tip_x + i <= base_x:
                        gdi32.SetPixel(mem_dc, tip_x + i, cy - i, 0x000000FF)
                    if cy + i < src_height and tip_x + i <= base_x:
                        gdi32.SetPixel(mem_dc, tip_x + i, cy + i, 0x000000FF)
            tx = 10
            ty = 10
            text_str = annotation.get("justification", "")
        
        elif tool == "type":
            # For typing, no specific shape; we'll just overlay text
            tx = 10
            ty = src_height - 30 if src_height > 30 else 0
            text_val = str(annotation.get("text", ""))
            if annotation.get("justification"):
                text_str = f'{annotation["justification"]} (Typed "{text_val}")'
            else:
                text_str = f'Typed "{text_val}"'
        else:
            # If no specific tool match, just return the raw image
            text_str = None

        # Draw the annotation text onto the screenshot if we have one
        if text_str:
            hfont = gdi32.GetStockObject(17)  # DEFAULT_GUI_FONT
            old_font = gdi32.SelectObject(mem_dc, hfont) if hfont else None
            gdi32.SetTextColor(mem_dc, 0x00FFFF00)  # yellow text on screenshot
            gdi32.SetBkMode(mem_dc, 1)  # transparent background
            c_text = ctypes.c_wchar_p(text_str)
            gdi32.TextOutW(mem_dc, tx, ty, c_text, len(text_str))
            if old_font:
                gdi32.SelectObject(mem_dc, old_font)
    
    # Retrieve raw pixels from the bitmap (BGRA format)
    src_buf_size = src_width * src_height * 4
    src_bgra = ctypes.string_at(ppvBits.value, src_buf_size)
    
    # Clean up GDI objects
    user32.ReleaseDC(0, screen_dc)
    gdi32.DeleteDC(mem_dc)
    gdi32.DeleteObject(hbitmap)
    
    # Downsample if target resolution differs from source
    if dst_width == src_width and dst_height == src_height:
        # No downsampling needed
        dst_bgra = src_bgra
    else:
        # Downsample using bilinear interpolation
        dst_bgra = _bilinear_downsample(src_bgra, src_width, src_height, dst_width, dst_height)
    
    # Convert BGRA to RGB and encode as PNG (manual PNG encoding as in <SIGNUM> versions)
    row_stride = dst_width * 3
    raw_image = bytearray((row_stride + 1) * dst_height)
    for i in range(dst_height):
        src_row = dst_bgra[i * dst_width * 4 : (i+1) * dst_width * 4]
        dst_index = i * (row_stride + 1)
        raw_image[dst_index] = 0  # filter type 0 for each scanline
        # Copy R, G, B channels (ignore alpha)
        raw_image[dst_index+1 : dst_index+1+row_stride : 3] = src_row[2::4]
        raw_image[dst_index+2 : dst_index+1+row_stride : 3] = src_row[1::4]
        raw_image[dst_index+3 : dst_index+1+row_stride : 3] = src_row[0::4]
    
    compressed_data = zlib.compress(bytes(raw_image))
    
    # Construct PNG file bytes
    png_header = b'\x89PNG\r\n\x1a\n'
    # IHDR chunk
    ihdr_data = struct.pack('>2I5B', dst_width, dst_height, 8, 2, 0, 0, 0)
    ihdr_chunk = struct.pack('>I', len(ihdr_data)) + b'IHDR' + ihdr_data + struct.pack('>I', zlib.crc32(b'IHDR' + ihdr_data))
    # IDAT chunk
    idat_data = compressed_data
    idat_chunk = struct.pack('>I', len(idat_data)) + b'IDAT' + idat_data + struct.pack('>I', zlib.crc32(b'IDAT' + idat_data))
    # IEND chunk
    iend_chunk = struct.pack('>I', 0) + b'IEND' + b'' + struct.pack('>I', zlib.crc32(b'IEND'))
    
    png_bytes = png_header + ihdr_chunk + idat_chunk + iend_chunk
    
    # Save PNG to file
    os.makedirs(os.path.dirname(filename), exist_ok=True)
    with open(filename, 'wb') as f:
        f.write(png_bytes)
    
    return png_bytes
