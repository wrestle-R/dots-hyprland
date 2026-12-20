-- Durations are in tenths of a second. Keep the last few frames short on 60 Hz.
hl.curve("quickSettle", { type = "bezier", points = {{0.16, 0.85}, {0.24, 1}} })
hl.curve("quickExit", { type = "bezier", points = {{0.4, 0}, {0.8, 0.4}} })
local function motion(leaf, duration, style, curve)
    hl.animation({ leaf = leaf, enabled = true, speed = duration,
        bezier = curve or "quickSettle", style = style })
end

motion("layersIn", 1.45, "popin 97%")
motion("layersOut", 1.1, "popin 97%", "quickExit")
motion("fadeLayersIn", 0.65)
motion("fadeLayersOut", 1.05, nil, "quickExit")
