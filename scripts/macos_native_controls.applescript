on checkpoint(windowElements)
    tell application "System Events"
        repeat with windowElement in windowElements
            try
                if role of windowElement is "AXTextArea" then
                    set logText to value of windowElement
                    if logText is not missing value then return "Checkpoint log" & linefeed & (logText as text)
                end if
            end try
        end repeat
    end tell
    return "Checkpoint log unavailable"
end checkpoint

on run argv
    set operation to item 1 of argv
    tell application "System Events"
        if not UI elements enabled then error "Accessibility access is unavailable; native GUI acceptance cannot run."
        get name of application processes
    end tell
    if operation is "preflight" then return "GUI access available"
    if operation is "close-app-window" then
        tell application "System Events"
            repeat with candidate in (application processes whose bundle identifier is "org.pdomain.ocr-simple-gui")
                if (count windows of candidate) > 0 then
                    set appWindow to first window of candidate
                    click (first button of appWindow whose subrole is "AXCloseButton")
                    return "Closed OCR Simple GUI window"
                end if
            end repeat
        end tell
        error "No OCR Simple GUI window is open"
    end if

    set buttonName to item 2 of argv
    set messageMarker to item 3 of argv
    set deadline to (current date) + (item 4 of argv as integer)
    repeat while (current date) < deadline
        try
            tell application "System Events"
                repeat with candidate in (application processes whose name is "osascript" or bundle identifier is "org.pdomain.ocr-simple-gui.installer" or bundle identifier is "org.pdomain.ocr-simple-gui.uninstaller")
                    repeat with candidateWindow in windows of candidate
                        set messageText to name of candidateWindow as text
                        set windowElements to entire contents of candidateWindow
                        repeat with labelElement in windowElements
                            try
                                if role of labelElement is "AXStaticText" then set messageText to messageText & (value of labelElement as text)
                            end try
                        end repeat
                        if messageText contains "Installation failed." then error "Native installer reported failure: " & messageText
                        if operation is "observe" then
                            if messageText contains messageMarker then return my checkpoint(windowElements)
                            if messageText contains "Installation complete." or messageText contains "Removal complete." then return "Window reached completion before progress was observed"
                        end if
                        if messageText contains messageMarker then
                            repeat with buttonElement in windowElements
                                if role of buttonElement is "AXButton" and title of buttonElement is buttonName then
                                    if not (enabled of buttonElement) then exit repeat
                                    if operation is "click" then
                                        click buttonElement
                                        return "Clicked " & buttonName & " in the expected OCR window"
                                    end if
                                    return my checkpoint(windowElements)
                                end if
                            end repeat
                        end if
                    end repeat
                end repeat
            end tell
        on error errText number errNum
            if errText contains "Native installer reported failure" then error errText number errNum
            -- The process list changes when a dialog exits. Keep waiting.
            if errNum is not -10000 and errNum is not -1712 and errNum is not -1719 and errNum is not -600 and errNum is not -609 then error errText number errNum
        end try
        delay 0.2
    end repeat
    if operation is "observe" then return "Progress was not observed before timeout"
    error "Timed out waiting for " & buttonName & " in OCR dialog containing: " & messageMarker
end run
