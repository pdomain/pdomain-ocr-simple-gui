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

on controlLabel(uiElement)
    tell application "System Events"
        repeat with attributeName in {"AXTitle", "AXDescription", "AXValue", "AXName"}
            try
                set labelText to value of attribute (contents of attributeName) of uiElement
                if labelText is not missing value and labelText is not "" then return labelText as text
            end try
        end repeat
        try
            return name of uiElement as text
        end try
    end tell
    return ""
end controlLabel

on findControl(uiRoot, controlRole, expectedText, partialMatch)
    tell application "System Events"
        repeat with uiElement in entire contents of uiRoot
            try
                if role of uiElement is controlRole then
                    set labelText to my controlLabel(uiElement)
                    if expectedText is "" or labelText is expectedText or (partialMatch and labelText contains expectedText) then return contents of uiElement
                end if
            end try
        end repeat
    end tell
    return missing value
end findControl

on waitForAppWindow()
    set deadline to (current date) + 35
    tell application "System Events"
        repeat while (current date) < deadline
            repeat with candidate in (application processes whose bundle identifier is "org.pdomain.ocr-simple-gui")
                try
                    set appWindow to first window of candidate whose name is "OCR Simple GUI"
                    set webArea to my findControl(appWindow, "AXWebArea", "", true)
                    if webArea is not missing value then
                        set fileButton to my findControl(webArea, "AXButton", "Choose file...", false)
                        set folderButton to my findControl(webArea, "AXButton", "Browse folder...", false)
                        if fileButton is not missing value and folderButton is not missing value then
                            set frontmost of candidate to true
                            return {appWindow, webArea}
                        end if
                    end if
                end try
            end repeat
            delay 0.2
        end repeat
    end tell
    error "No rendered OCR Simple GUI web view with file and folder controls was found."
end waitForAppWindow

on pickerSheet(appWindow, prompt)
    set deadline to (current date) + 10
    tell application "System Events"
        repeat while (current date) < deadline
            repeat with candidateSheet in sheets of appWindow
                if my findControl(candidateSheet, "AXButton", prompt, false) is not missing value then return contents of candidateSheet
            end repeat
            delay 0.2
        end repeat
    end tell
    error "Expected a native picker sheet with a " & prompt & " button."
end pickerSheet

on listedItem(picker, itemName)
    set matchPrefix to itemName
    if itemName ends with ".png" then set matchPrefix to text 1 thru -5 of itemName
    tell application "System Events"
        repeat with uiElement in entire contents of picker
            try
                if role of uiElement is in {"AXCell", "AXTextField", "AXStaticText", "AXRow"} then
                    set itemLabel to my controlLabel(uiElement)
                    if itemLabel is itemName or itemLabel is matchPrefix then return contents of uiElement
                end if
            end try
        end repeat
    end tell
    return missing value
end listedItem

on itemSelected(itemElement)
    if itemElement is missing value then return false
    tell application "System Events"
        set currentElement to itemElement
        repeat 4 times
            try
                if value of attribute "AXSelected" of currentElement is true then return true
            end try
            try
                set currentElement to value of attribute "AXParent" of currentElement
            on error
                return false
            end try
        end repeat
    end tell
    return false
end itemSelected

on verifyPicker(argv)
    set kind to item 2 of argv
    set fixtureDirectory to item 3 of argv
    set fileName to item 4 of argv
    set folderName to item 5 of argv
    if kind is "file" then
        set actionName to "Choose file..."
        set prompt to "Choose File"
        set positiveName to fileName
    else if kind is "folder" then
        set actionName to "Browse folder..."
        set prompt to "Choose Folder"
        set positiveName to folderName
    else
        error "Unknown native picker kind."
    end if
    set {appWindow, webArea} to my waitForAppWindow()
    tell application "System Events"
        click (my findControl(webArea, "AXButton", actionName, false))
        set picker to my pickerSheet(appWindow, prompt)
        keystroke "g" using {command down, shift down}
        delay 0.35
        keystroke fixtureDirectory
        key code 36
        delay 0.7
        keystroke "2" using command down
        delay 0.3
        set chooseButton to my findControl(picker, "AXButton", prompt, false)
        if kind is "folder" then
            keystroke (character 1 of fileName)
            delay 0.4
            if my itemSelected(my listedItem(picker, fileName)) and enabled of chooseButton then error "Folder picker allowed confirmation with the fixture file selected."
        end if
        keystroke (character 1 of positiveName)
        set deadline to (current date) + 10
        repeat while (current date) < deadline
            set itemElement to my listedItem(picker, positiveName)
            if my itemSelected(itemElement) then
                if enabled of chooseButton then return "Native picker selected the expected fixture: " & positiveName
            end if
            delay 0.2
        end repeat
    end tell
    error "The native " & kind & " picker did not enable confirmation for " & positiveName
end verifyPicker

on verifyCompute(expectedMessage)
    set {appWindow, webArea} to my waitForAppWindow()
    tell application "System Events"
        set settingsButton to my findControl(webArea, "AXButton", "Settings and preferences", false)
        if settingsButton is missing value then error "Settings button was not found in the installed app."
        click settingsButton
        set deadline to (current date) + 15
        repeat while (current date) < deadline
            set computeButton to my findControl(webArea, "AXButton", "Compute", false)
            if computeButton is missing value then set computeButton to my findControl(webArea, "AXRadioButton", "Compute", false)
            if computeButton is missing value then set computeButton to my findControl(webArea, "AXTab", "Compute", false)
            if computeButton is not missing value then exit repeat
            delay 0.2
        end repeat
        if computeButton is missing value then error "Compute settings control was not found."
        click computeButton
        set deadline to (current date) + 15
        repeat while (current date) < deadline
            if my findControl(webArea, "AXStaticText", expectedMessage, true) is not missing value then
                repeat with uiElement in entire contents of webArea
                    if my controlLabel(uiElement) contains "CUDA setup" then error "Windows/Linux CUDA setup guidance appeared on macOS."
                end repeat
                return "Compute settings show the expected macOS message."
            end if
            delay 0.2
        end repeat
    end tell
    error "Compute settings did not show the expected macOS message: " & expectedMessage
end verifyCompute

on disableSetupOption(optionName, waitSeconds)
    set deadline to (current date) + waitSeconds
    tell application "System Events"
        repeat while (current date) < deadline
            repeat with candidate in (application processes whose bundle identifier is "org.pdomain.ocr-simple-gui.installer")
                repeat with appWindow in windows of candidate
                    set optionButton to my findControl(appWindow, "AXCheckBox", optionName, true)
                    if optionButton is not missing value and enabled of optionButton then
                        if value of optionButton is 1 then click optionButton
                        if value of optionButton is 0 then return "Disabled " & optionName
                    end if
                end repeat
            end repeat
            delay 0.2
        end repeat
    end tell
    error "Could not turn off the setup option: " & optionName
end disableSetupOption

on run argv
    set operation to item 1 of argv
    tell application "System Events"
        if not UI elements enabled then error "Accessibility access is unavailable; native GUI acceptance cannot run."
        get name of application processes
    end tell
    if operation is "preflight" then return "GUI access available"
    if operation is "assert-app-window" then
        set windowAndWebArea to my waitForAppWindow()
        return "Installed AppKit window rendered its WKWebView controls."
    end if
    if operation is "disable-setup-option" then return my disableSetupOption(item 2 of argv, item 3 of argv as integer)
    if operation is "open-picker" then return my verifyPicker(argv)
    if operation is "compute-settings" then return my verifyCompute(item 2 of argv)
    if operation is "cancel-picker" then
        tell application "System Events"
            set candidate to first application process whose bundle identifier is "org.pdomain.ocr-simple-gui"
            set appWindow to first window of candidate whose name is "OCR Simple GUI"
            set cancelButton to my findControl(first sheet of appWindow, "AXButton", "Cancel", false)
            if cancelButton is missing value then error "Picker Cancel button was not found."
            click cancelButton
            set deadline to (current date) + 5
            repeat while (count sheets of appWindow) > 0
                if (current date) > deadline then error "Native picker was still open after Cancel."
                delay 0.1
            end repeat
        end tell
        return "Cancelled native picker."
    end if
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
