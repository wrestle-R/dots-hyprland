-- Only arm the visual on the native kill picker. Never choose or signal a client here.
local armed = false
local expiry
local function clear()
    armed = false
    if expiry then expiry:set_enabled(false); expiry = nil end
end
local function cancel()
    if not armed then return end
    clear()
    hl.exec_cmd("qs -c ii ipc call dissolve cancel")
end
hl.unbind("SUPER + SHIFT + ALT + Q")
hl.bind("SUPER + SHIFT + ALT + Q", function()
    clear()
    armed = true
    hl.dispatch(hl.dsp.global("quickshell:armDissolve"))
    hl.exec_cmd("hyprctl kill")
    expiry = hl.timer(clear, {timeout = 6000, type = "oneshot"})
end, {description = "Window: Forcefully zap a window"})
hl.bind("Escape", cancel, {transparent = true, non_consuming = true})
hl.on("window.close", function(window)
    if not armed or not window or not window.monitor then return end
    local p, at, size, m = hl.get_cursor_pos(), window.at, window.size, window.monitor
    if not p or p.x < at.x or p.y < at.y or p.x >= at.x + size.x or p.y >= at.y + size.y then return end
    clear()
    if not m.name:match("^[%w_.%-]+$") then return end
    hl.exec_cmd(string.format("qs -c ii ipc call dissolve play %s %d %d %d %d",
        m.name, math.floor(at.x - m.x), math.floor(at.y - m.y), math.floor(size.x), math.floor(size.y)))
end)
hl.layer_rule({match = {namespace = "^quickshell:dissolve$"}, no_anim = true})
