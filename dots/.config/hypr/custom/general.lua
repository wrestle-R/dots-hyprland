-- Durations are in tenths of a second. Keep the last few frames short on 60 Hz.
hl.curve("quickSettle", { type = "bezier", points = {{0.16, 0.85}, {0.24, 1}} })
hl.curve("quickExit", { type = "bezier", points = {{0.4, 0}, {0.8, 0.4}} })
local function motion(leaf, duration, style, curve)
    hl.animation({ leaf = leaf, enabled = true, speed = duration,
        bezier = curve or "quickSettle", style = style })
end

motion("layersIn", 1.65, "popin 97%")
motion("layersOut", 1.35, "popin 97%", "quickExit")
motion("fadeLayersIn", 0.65)
motion("fadeLayersOut", 1.05, nil, "quickExit")

motion("windowsIn", 1.65, "popin 97%")
motion("windowsOut", 1.3, "popin 96%", "quickExit")
motion("windowsMove", 1.7, "slide")
motion("fadeIn", 1.35)
motion("fadeOut", 1.2, nil, "quickExit")
motion("border", 1.4)
motion("workspaces", 1.8, "slide")
motion("specialWorkspaceIn", 2.0, "slidevert")
motion("specialWorkspaceOut", 1.4, "slidevert", "quickExit")

require("custom.dissolve")
