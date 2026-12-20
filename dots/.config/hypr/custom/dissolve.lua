-- Hyprland owns selection and signal delivery. The timeout only frees snapshots.
local escape, expiry
local function clear()
    if escape then escape:remove(); escape = nil end
    if expiry then expiry:set_enabled(false); expiry = nil end
end
hl.unbind("SUPER + SHIFT + ALT + Q")
hl.bind("SUPER + SHIFT + ALT + Q", function()
    clear()
    -- Kill mode handles Escape before ordinary binds. Observe the standard XKB
    -- Escape press only while armed, leaving native cancellation untouched.
    escape = hl.on("input.keyboard.key", function(code, _, state)
        if code ~= 9 or state ~= 1 then return end
        clear()
        hl.dispatch(hl.dsp.global("quickshell:cancelDissolve"))
    end)
    hl.dispatch(hl.dsp.global("quickshell:armDissolve"))
    hl.exec_cmd("hyprctl kill")
    expiry = hl.timer(clear, {timeout = 6000, type = "oneshot"})
end, {description = "Window: Forcefully zap a window"})
hl.on("window.kill", clear)
hl.layer_rule({match = {namespace = "^quickshell:dissolve$"}, no_anim = true})
