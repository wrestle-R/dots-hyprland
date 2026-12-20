-- Hyprland alone picks and signals the client. Quickshell listens for its kill event.
local armed = false
local expiry
local function clear()
    armed = false
    if expiry then expiry:set_enabled(false); expiry = nil end
end
hl.unbind("SUPER + SHIFT + ALT + Q")
hl.bind("SUPER + SHIFT + ALT + Q", function()
    clear()
    armed = true
    hl.dispatch(hl.dsp.global("quickshell:armDissolve"))
    hl.exec_cmd("hyprctl kill")
    expiry = hl.timer(clear, {timeout = 6000, type = "oneshot"})
end, {description = "Window: Forcefully zap a window"})
hl.bind("Escape", function()
    if not armed then return end
    clear()
    hl.dispatch(hl.dsp.global("quickshell:cancelDissolve"))
end, {transparent = true, non_consuming = true})
hl.on("window.kill", clear)
hl.layer_rule({match = {namespace = "^quickshell:dissolve$"}, no_anim = true})
