; input.* commands: mouse and keyboard synthesis via SendInput.

#include-once

; ---------------------------------------------------------------------------
; Low-level SendInput helpers
; ---------------------------------------------------------------------------

Func _SendMouseInput($iFlags, $iDx, $iDy, $iData)
	Local $t
	If @AutoItX64 Then
		$t = DllStructCreate("dword type; dword pad1; long dx; long dy; long mouseData; dword dwFlags; dword time; dword pad2; ptr extra")
		DllStructSetData($t, "type", 0)
		DllStructSetData($t, "pad1", 0)
		DllStructSetData($t, "dx", $iDx)
		DllStructSetData($t, "dy", $iDy)
		DllStructSetData($t, "mouseData", $iData)
		DllStructSetData($t, "dwFlags", $iFlags)
		DllStructSetData($t, "time", 0)
		DllStructSetData($t, "pad2", 0)
		DllStructSetData($t, "extra", 0)
	Else
		$t = DllStructCreate("dword type; long dx; long dy; long mouseData; dword dwFlags; dword time; ptr extra")
		DllStructSetData($t, "type", 0)
		DllStructSetData($t, "dx", $iDx)
		DllStructSetData($t, "dy", $iDy)
		DllStructSetData($t, "mouseData", $iData)
		DllStructSetData($t, "dwFlags", $iFlags)
		DllStructSetData($t, "time", 0)
		DllStructSetData($t, "extra", 0)
	EndIf
	Local $a = DllCall("user32.dll", "uint", "SendInput", "uint", 1, "struct*", $t, "int", DllStructGetSize($t))
	If @error Then Return False
	Return $a[0] = 1
EndFunc

; $iVk: virtual key (0 for unicode); $iScan: scan code or unicode char code.
Func _SendKeyInput($iVk, $iScan, $iFlags)
	Local $t
	If @AutoItX64 Then
		$t = DllStructCreate("dword type; dword pad1; word wVk; word wScan; dword dwFlags; dword time; dword pad2; ptr extra; byte pad[8]")
		DllStructSetData($t, "type", 1)
		DllStructSetData($t, "pad1", 0)
		DllStructSetData($t, "wVk", $iVk)
		DllStructSetData($t, "wScan", $iScan)
		DllStructSetData($t, "dwFlags", $iFlags)
		DllStructSetData($t, "time", 0)
		DllStructSetData($t, "pad2", 0)
		DllStructSetData($t, "extra", 0)
	Else
		$t = DllStructCreate("dword type; word wVk; word wScan; dword dwFlags; dword time; ptr extra; byte pad[8]")
		DllStructSetData($t, "type", 1)
		DllStructSetData($t, "wVk", $iVk)
		DllStructSetData($t, "wScan", $iScan)
		DllStructSetData($t, "dwFlags", $iFlags)
		DllStructSetData($t, "time", 0)
		DllStructSetData($t, "extra", 0)
	EndIf
	Local $a = DllCall("user32.dll", "uint", "SendInput", "uint", 1, "struct*", $t, "int", DllStructGetSize($t))
	If @error Then Return False
	Return $a[0] = 1
EndFunc

Func _ScanCode($iVk)
	Local $a = DllCall("user32.dll", "uint", "MapVirtualKeyW", "uint", $iVk, "uint", 0)
	If @error Then Return 0
	Return BitAND($a[0], 0xFF)
EndFunc

Func _KeyDownVk($iVk, $bExtended)
	Local $iFlags = 0
	If $bExtended Then $iFlags = 1
	Return _SendKeyInput($iVk, _ScanCode($iVk), $iFlags)
EndFunc

Func _KeyUpVk($iVk, $bExtended)
	Local $iFlags = 2
	If $bExtended Then $iFlags = 3
	Return _SendKeyInput($iVk, _ScanCode($iVk), $iFlags)
EndFunc

Func _SendUnicodeChar($iChar, $bDown)
	Local $iFlags = 4
	If Not $bDown Then $iFlags = 6
	Return _SendKeyInput(0, $iChar, $iFlags)
EndFunc

; ---------------------------------------------------------------------------
; Mouse helpers
; ---------------------------------------------------------------------------

Func _VirtualScreen()
	Local $aLeft = DllCall("user32.dll", "int", "GetSystemMetrics", "int", 76)
	Local $aTop = DllCall("user32.dll", "int", "GetSystemMetrics", "int", 77)
	Local $aW = DllCall("user32.dll", "int", "GetSystemMetrics", "int", 78)
	Local $aH = DllCall("user32.dll", "int", "GetSystemMetrics", "int", 79)
	Local $aRet[4] = [0, 0, 0, 0]
	If Not @error Then
		$aRet[0] = $aLeft[0]
		$aRet[1] = $aTop[0]
		$aRet[2] = $aW[0]
		$aRet[3] = $aH[0]
	EndIf
	Return $aRet
EndFunc

Func _MouseEvent($iFlags, $iX, $iY)
	Local $aVS = _VirtualScreen()
	Local $iDx = 0, $iDy = 0
	If BitAND($iFlags, 0x8000) <> 0 Then
		If $aVS[2] > 1 Then
			$iDx = Round(($iX - $aVS[0]) * 65535 / ($aVS[2] - 1))
		EndIf
		If $aVS[3] > 1 Then
			$iDy = Round(($iY - $aVS[1]) * 65535 / ($aVS[3] - 1))
		EndIf
	EndIf
	Return _SendMouseInput($iFlags, $iDx, $iDy, 0)
EndFunc

Func _MouseMoveAbs($iX, $iY)
	; MOVE (0x0001) | ABSOLUTE (0x8000) | VIRTUALDESK (0x4000): coordinates are
	; normalized against the whole virtual desktop (multi-monitor aware).
	Return _MouseEvent(0xC001, $iX, $iY)
EndFunc

Func _SendMouseWheel($iDelta, $bHorizontal)
	Local $iFlags = 0x0800 ; MOUSEEVENTF_WHEEL
	If $bHorizontal Then $iFlags = 0x1000 ; MOUSEEVENTF_HWHEEL
	Return _SendMouseInput($iFlags, 0, 0, $iDelta)
EndFunc

; ---------------------------------------------------------------------------
; Process integrity preflight (Windows UIPI drops input into higher-integrity
; windows without an error). Return -1 when the level cannot be determined.
; ---------------------------------------------------------------------------

Func _AfIntegrityLevel($hProcess)
	If Not $hProcess Then Return -1
	Local $hToken = _Security__OpenProcessToken($hProcess, 0x0008) ; TOKEN_QUERY
	If @error Or Not $hToken Then Return SetError(1, 0, -1)
	Local $tInfo = _Security__GetTokenInformation($hToken, 25) ; TokenIntegrityLevel
	Local $iErr = @error
	DllCall("kernel32.dll", "bool", "CloseHandle", "handle", $hToken)
	If $iErr Or Not IsDllStruct($tInfo) Then Return SetError(1, 0, -1)
	Local $tLabel = DllStructCreate("ptr Sid; dword Attributes", DllStructGetPtr($tInfo))
	Local $pSid = DllStructGetData($tLabel, "Sid")
	If $pSid = 0 Then Return -1
	Local $aCount = DllCall("advapi32.dll", "ptr", "GetSidSubAuthorityCount", "ptr", $pSid)
	If @error Or Not IsArray($aCount) Or $aCount[0] = 0 Then Return -1
	Local $tCount = DllStructCreate("byte", $aCount[0])
	Local $iCount = DllStructGetData($tCount, 1)
	If $iCount <= 0 Then Return -1
	Local $aRid = DllCall("advapi32.dll", "ptr", "GetSidSubAuthority", "ptr", $pSid, "dword", $iCount - 1)
	If @error Or Not IsArray($aRid) Or $aRid[0] = 0 Then Return -1
	Local $tRid = DllStructCreate("dword", $aRid[0])
	Return DllStructGetData($tRid, 1)
EndFunc

Func _AfIntegrityName($iRid)
	Switch $iRid
		Case 0x0000
			Return "Untrusted"
		Case 0x1000
			Return "Low"
		Case 0x2000
			Return "Medium"
		Case 0x3000
			Return "High"
		Case 0x4000
			Return "System"
		Case 0x5000
			Return "Protected"
	EndSwitch
	If $iRid < 0 Then Return "unknown"
	Return "0x" & Hex($iRid)
EndFunc

Func _AfWindowIntegrity($hWnd)
	Local $iPid = _WinPid($hWnd)
	If $iPid <= 0 Then Return -1
	Local $aProc = DllCall("kernel32.dll", "handle", "OpenProcess", "dword", 0x1000, "bool", False, "dword", $iPid)
	If @error Or Not IsArray($aProc) Or Not $aProc[0] Then Return -1
	Local $iLevel = _AfIntegrityLevel($aProc[0])
	DllCall("kernel32.dll", "bool", "CloseHandle", "handle", $aProc[0])
	Return $iLevel
EndFunc

Func _AfWindowAtPoint($iX, $iY)
	Local $tPoint = DllStructCreate("long X;long Y")
	DllStructSetData($tPoint, "X", $iX)
	DllStructSetData($tPoint, "Y", $iY)
	Return _WinAPI_WindowFromPoint($tPoint)
EndFunc

Func _AfAssertInputAllowed($hWnd)
	If Not $hWnd Then Return True
	Local $iSelf = _AfIntegrityLevel(_WinAPI_GetCurrentProcess())
	If $iSelf < 0 Then Return True
	Local $iTarget = _AfWindowIntegrity($hWnd)
	If $iTarget < 0 Then Return True
	If $iSelf >= $iTarget Then Return True
	_Fail("UIPI_BLOCKED", "input target has higher integrity than this Runtime (target=" & _AfIntegrityName($iTarget) & ", runtime=" & _AfIntegrityName($iSelf) & "). Windows UIPI drops synthetic input silently. Start the hot Runtime daemon from a Medium/High-integrity interactive desktop session instead of a Low-integrity sandboxed shell.")
	Return False
EndFunc

Func _MouseButtonFlags($sButton)
	Switch StringLower($sButton)
		Case "", "left", "l"
			Return 0x0002 ; down flag; up = flag << 1
		Case "right", "r"
			Return 0x0008
		Case "middle", "m"
			Return 0x0020
		Case "x1", "xbutton1"
			Return 0x0080
		Case "x2", "xbutton2"
			Return 0x0100
	EndSwitch
	Return 0
EndFunc

Func _MouseDown($iDownFlag, $iData)
	Return _SendMouseInput($iDownFlag, 0, 0, $iData)
EndFunc

Func _MouseUp($iDownFlag, $iData)
	; Up flags are always double the down flag (LEFTDOWN 0x2 -> LEFTUP 0x4, etc.).
	Return _SendMouseInput($iDownFlag * 2, 0, 0, $iData)
EndFunc

; Splits a "ctrl+shift" style modifier string into an array of modifier names.
Func _ParseMods($vMods)
	Local $aOut[0]
	Local $s = ""
	If IsString($vMods) Then
		$s = $vMods
	ElseIf IsArray($vMods) Then
		For $i = 0 To UBound($vMods) - 1
			$s &= "," & String($vMods[$i])
		Next
	EndIf
	$s = StringLower($s)
	Local $aParts = StringSplit($s, ",+")
	For $i = 1 To $aParts[0]
		Local $p = StringStripWS($aParts[$i], 8)
		If $p = "" Then ContinueLoop
		Switch $p
			Case "ctrl", "control"
				_Push($aOut, "ctrl")
			Case "shift"
				_Push($aOut, "shift")
			Case "alt"
				_Push($aOut, "alt")
			Case "win", "lwin"
				_Push($aOut, "win")
			Case Else
				; unknown modifiers are ignored
		EndSwitch
	Next
	Return $aOut
EndFunc

Func _ModVk($sMod)
	Switch $sMod
		Case "ctrl"
			Return 0x11
		Case "shift"
			Return 0x10
		Case "alt"
			Return 0x12
		Case "win"
			Return 0x5B
	EndSwitch
	Return 0
EndFunc

Func _ModsDown($aMods)
	For $i = 0 To UBound($aMods) - 1
		_KeyDownVk(_ModVk($aMods[$i]), False)
		Sleep(10)
	Next
EndFunc

Func _ModsUp($aMods)
	For $i = UBound($aMods) - 1 To 0 Step -1
		_KeyUpVk(_ModVk($aMods[$i]), False)
		Sleep(10)
	Next
EndFunc

; ---------------------------------------------------------------------------
; Key name table
; ---------------------------------------------------------------------------

; Returns [vk, extended(bool)] or Null-ish empty array on failure.
Func _NamedKey($sName)
	Local $aOut[2] = [0, False]
	Switch $sName
		Case "enter", "return"
			$aOut[0] = 0x0D
		Case "esc", "escape"
			$aOut[0] = 0x1B
		Case "tab"
			$aOut[0] = 0x09
		Case "space", "spacebar"
			$aOut[0] = 0x20
		Case "backspace", "bs"
			$aOut[0] = 0x08
		Case "delete", "del"
			$aOut[0] = 0x2E
			$aOut[1] = True
		Case "insert", "ins"
			$aOut[0] = 0x2D
			$aOut[1] = True
		Case "home"
			$aOut[0] = 0x24
			$aOut[1] = True
		Case "end"
			$aOut[0] = 0x23
			$aOut[1] = True
		Case "pgup", "pageup"
			$aOut[0] = 0x21
			$aOut[1] = True
		Case "pgdn", "pagedown"
			$aOut[0] = 0x22
			$aOut[1] = True
		Case "up"
			$aOut[0] = 0x26
			$aOut[1] = True
		Case "down"
			$aOut[0] = 0x28
			$aOut[1] = True
		Case "left"
			$aOut[0] = 0x25
			$aOut[1] = True
		Case "right"
			$aOut[0] = 0x27
			$aOut[1] = True
		Case "capslock", "caps"
			$aOut[0] = 0x14
		Case "numlock"
			$aOut[0] = 0x90
		Case "scrolllock", "scroll"
			$aOut[0] = 0x91
		Case "printscreen", "prtsc"
			$aOut[0] = 0x2C
			$aOut[1] = True
		Case "pause"
			$aOut[0] = 0x13
		Case "win", "lwin"
			$aOut[0] = 0x5B
		Case "rwin"
			$aOut[0] = 0x5C
			$aOut[1] = True
		Case "apps", "menu"
			$aOut[0] = 0x5D
			$aOut[1] = True
		Case "ctrl", "control"
			$aOut[0] = 0x11
		Case "shift"
			$aOut[0] = 0x10
		Case "alt"
			$aOut[0] = 0x12
		Case "plus"
			$aOut[0] = 0xBB
		Case "minus"
			$aOut[0] = 0xBD
		Case "comma"
			$aOut[0] = 0xBC
		Case "period", "dot"
			$aOut[0] = 0xBE
		Case "slash"
			$aOut[0] = 0xBF
		Case "backslash"
			$aOut[0] = 0xDC
		Case "semicolon"
			$aOut[0] = 0xBA
		Case "apostrophe", "quote"
			$aOut[0] = 0xDE
		Case "grave", "backtick"
			$aOut[0] = 0xC0
		Case "bracketleft", "lbracket"
			$aOut[0] = 0xDB
		Case "bracketright", "rbracket"
			$aOut[0] = 0xDD
		Case "numpad0", "numpad1", "numpad2", "numpad3", "numpad4", "numpad5", "numpad6", "numpad7", "numpad8", "numpad9"
			$aOut[0] = 0x60 + Number(StringRight($sName, 1))
		Case "numpadadd", "add"
			$aOut[0] = 0x6B
		Case "numpadsub", "subtract"
			$aOut[0] = 0x6D
		Case "numpadmul", "multiply"
			$aOut[0] = 0x6A
		Case "numpaddiv", "divide"
			$aOut[0] = 0x6F
		Case "numpaddecimal"
			$aOut[0] = 0x6E
		Case Else
			If StringRegExp($sName, '^f(?:[1-9]|1[0-9]|2[0-4])$') = 1 Then
				$aOut[0] = 0x6F + Number(StringTrimLeft($sName, 1)) ; F1=0x70
			EndIf
	EndSwitch
	Return $aOut
EndFunc

; Press a single key token (may itself contain modifiers, e.g. "ctrl+s").
Func _PressCombo($sToken)
	Local $aParts = StringSplit($sToken, "+")
	Local $aKeyParts[0]
	For $i = 1 To $aParts[0]
		_Push($aKeyParts, $aParts[$i])
	Next
	; Trailing empty part means the key is the '+' character ("ctrl++").
	If UBound($aKeyParts) >= 2 And $aKeyParts[UBound($aKeyParts) - 1] = "" Then
		ReDim $aKeyParts[UBound($aKeyParts) - 1]
		_Push($aKeyParts, "plus")
	EndIf
	If UBound($aKeyParts) = 0 Then Return False
	Local $sKey = StringStripWS($aKeyParts[UBound($aKeyParts) - 1], 8)
	If $sKey = "" Then Return False
	Local $aMods[0]
	For $i = 0 To UBound($aKeyParts) - 2
		Local $m = StringLower(StringStripWS($aKeyParts[$i], 8))
		Switch $m
			Case "ctrl", "control"
				_Push($aMods, "ctrl")
			Case "shift"
				_Push($aMods, "shift")
			Case "alt"
				_Push($aMods, "alt")
			Case "win"
				_Push($aMods, "win")
			Case Else
				Return False
		EndSwitch
	Next
	; Resolve the key: single characters go through VkKeyScanW so that case and
	; shifted symbols are handled; multi-character names use the table.
	Local $sCharProbe = $sKey
	Switch $sKey
		Case "plus"
			$sCharProbe = "+"
		Case "minus"
			$sCharProbe = "-"
		Case "comma"
			$sCharProbe = ","
		Case "period", "dot"
			$sCharProbe = "."
		Case "slash"
			$sCharProbe = "/"
		Case "backslash"
			$sCharProbe = "\"
		Case "semicolon"
			$sCharProbe = ";"
		Case "apostrophe", "quote"
			$sCharProbe = "'"
		Case "grave", "backtick"
			$sCharProbe = "`"
		Case "bracketleft", "lbracket"
			$sCharProbe = "["
		Case "bracketright", "rbracket"
			$sCharProbe = "]"
	EndSwitch
	Local $iVk = 0
	Local $bExt = False
	Local $bNeedShift = False
	If StringLen($sCharProbe) = 1 Then
		Local $aVk = DllCall("user32.dll", "short", "VkKeyScanW", "ushort", AscW($sCharProbe))
		If @error Or $aVk[0] = -1 Then Return False
		Local $iState = BitAND($aVk[0], 0xFFFF)
		$iVk = BitAND($iState, 0xFF)
		Local $iMod = BitAND(BitShift($iState, 8), 0xFF)
		$bNeedShift = (BitAND($iMod, 1) <> 0)
		$bExt = False
	Else
		Local $aKey = _NamedKey(StringLower($sKey))
		$iVk = $aKey[0]
		$bExt = $aKey[1]
	EndIf
	If $iVk = 0 Then Return False
	_ModsDown($aMods)
	If $bNeedShift And Not _HasMod($aMods, "shift") Then
		_KeyDownVk(0x10, False)
		Sleep(10)
	EndIf
	_KeyDownVk($iVk, $bExt)
	Sleep(15)
	_KeyUpVk($iVk, $bExt)
	If $bNeedShift And Not _HasMod($aMods, "shift") Then
		Sleep(10)
		_KeyUpVk(0x10, False)
	EndIf
	Sleep(10)
	_ModsUp($aMods)
	Return True
EndFunc

Func _HasMod($aMods, $sMod)
	For $i = 0 To UBound($aMods) - 1
		If $aMods[$i] = $sMod Then Return True
	Next
	Return False
EndFunc

; ---------------------------------------------------------------------------
; Commands
; ---------------------------------------------------------------------------

Func _CmdInputClick($p)
	If Not _Has($p, "x") Or Not _Has($p, "y") Then
		_Fail("USAGE_ERROR", "x and y are required")
		Return
	EndIf
	Local $iX = Round(_ToNum(_Get($p, "x", 0)))
	Local $iY = Round(_ToNum(_Get($p, "y", 0)))
	Local $sButton = _Get($p, "button", "left")
	If Not IsString($sButton) Then $sButton = "left"
	Local $iFlag = _MouseButtonFlags($sButton)
	If $iFlag = 0 Then
		_Fail("USAGE_ERROR", "unsupported mouse button: " & $sButton)
		Return
	EndIf
	Local $aMods = _ParseMods(_Get($p, "mods", ""))
	Local $bDouble = _ToBool(_Get($p, "double", False), False)
	If Not _AfAssertInputAllowed(_AfWindowAtPoint($iX, $iY)) Then Return
	_MouseMoveAbs($iX, $iY)
	Sleep(30)
	_ModsDown($aMods)
	Local $iClicks = 1
	If $bDouble Then $iClicks = 2
	For $i = 1 To $iClicks
		_MouseDown($iFlag, 0)
		Sleep(25)
		_MouseUp($iFlag, 0)
		If $i < $iClicks Then Sleep(80)
	Next
	Sleep(15)
	_ModsUp($aMods)
	Local $d = _NewDict()
	$d.Item("x") = $iX
	$d.Item("y") = $iY
	_Ok($d)
EndFunc

Func _CmdInputScroll($p)
	Local $sDirection = StringLower(StringStripWS(String(_Get($p, "direction", "down")), 8))
	Local $iSteps = Round(_ToNum(_Get($p, "steps", 1), 1))
	If $iSteps < 1 Then
		_Fail("USAGE_ERROR", "steps must be a positive integer")
		Return
	EndIf
	Local $iDelta = 0, $bHorizontal = False
	Switch $sDirection
		Case "up"
			$iDelta = 120
		Case "down"
			$iDelta = -120
		Case "left"
			$iDelta = -120
			$bHorizontal = True
		Case "right"
			$iDelta = 120
			$bHorizontal = True
		Case Else
			_Fail("USAGE_ERROR", "direction must be up, down, left, or right")
			Return
	EndSwitch
	Local $bHasX = _Has($p, "x"), $bHasY = _Has($p, "y")
	If $bHasX <> $bHasY Then
		_Fail("USAGE_ERROR", "x and y must be provided together")
		Return
	EndIf
	Local $iX = 0, $iY = 0
	If $bHasX Then
		$iX = Round(_ToNum(_Get($p, "x", 0)))
		$iY = Round(_ToNum(_Get($p, "y", 0)))
		If Not _AfAssertInputAllowed(_AfWindowAtPoint($iX, $iY)) Then Return
		_MouseMoveAbs($iX, $iY)
		Sleep(30)
	Else
		Local $aPos = _CursorPos()
		If @error Then
			_Fail("EXECUTOR_ERROR", "GetCursorPos failed")
			Return
		EndIf
		$iX = $aPos[0]
		$iY = $aPos[1]
		If Not _AfAssertInputAllowed(_AfWindowAtPoint($iX, $iY)) Then Return
	EndIf
	Local $aMods = _ParseMods(_Get($p, "mods", ""))
	Local $bModsDown = False
	If UBound($aMods) > 0 Then
		_ModsDown($aMods)
		$bModsDown = True
	EndIf
	For $i = 1 To $iSteps
		If Not _SendMouseWheel($iDelta, $bHorizontal) Then
			If $bModsDown Then _ModsUp($aMods)
			_Fail("EXECUTOR_ERROR", "SendInput mouse wheel failed")
			Return
		EndIf
		If $i < $iSteps Then Sleep(30)
	Next
	If $bModsDown Then _ModsUp($aMods)
	Local $aAfter = _CursorPos()
	Local $iCursorError = @error
	Local $d = _NewDict()
	$d.Item("direction") = $sDirection
	$d.Item("steps") = $iSteps
	$d.Item("delta") = $iDelta * $iSteps
	$d.Item("horizontal") = $bHorizontal
	If Not $iCursorError Then
		$d.Item("x") = $aAfter[0]
		$d.Item("y") = $aAfter[1]
	Else
		$d.Item("x") = $iX
		$d.Item("y") = $iY
	EndIf
	_Ok($d)
EndFunc

Func _MoveSmooth($iFromX, $iFromY, $iToX, $iToY, $iDurationMs, $iSteps)
	If $iSteps < 1 Then $iSteps = 1
	Local $t0 = TimerInit()
	For $i = 1 To $iSteps
		Local $f = $i / $iSteps
		Local $iX = Round($iFromX + ($iToX - $iFromX) * $f)
		Local $iY = Round($iFromY + ($iToY - $iFromY) * $f)
		_MouseMoveAbs($iX, $iY)
		If $iDurationMs > 0 Then
			Local $iTarget = $iDurationMs * $i / $iSteps
			Local $iWait = $iTarget - TimerDiff($t0)
			If $iWait > 1 Then Sleep($iWait)
		EndIf
	Next
	; Guarantee the final position is exact.
	_MouseMoveAbs($iToX, $iToY)
EndFunc

; Move along a polyline while the mouse button is held. Steps are distributed
; evenly over the total duration so speed does not jump at segment boundaries.
Func _MoveStrokePath($aPoints, $iDurationMs, $iSteps)
	Local $iCount = UBound($aPoints)
	Local $aSegLen[$iCount - 1]
	Local $fTotal = 0
	For $i = 1 To $iCount - 1
		Local $dx = $aPoints[$i][0] - $aPoints[$i - 1][0]
		Local $dy = $aPoints[$i][1] - $aPoints[$i - 1][1]
		Local $len = Sqrt($dx * $dx + $dy * $dy)
		$aSegLen[$i - 1] = $len
		$fTotal += $len
	Next
	If $fTotal <= 0 Then
		_MouseMoveAbs($aPoints[$iCount - 1][0], $aPoints[$iCount - 1][1])
		Return
	EndIf
	Local $t0 = TimerInit()
	For $s = 1 To $iSteps
		Local $fDist = $fTotal * $s / $iSteps
		Local $acc = 0
		Local $si = $iCount - 2
		For $i = 0 To $iCount - 2
			If $fDist <= $acc + $aSegLen[$i] Then
				$si = $i
				ExitLoop
			EndIf
			$acc += $aSegLen[$i]
		Next
		Local $f = 0
		If $aSegLen[$si] > 0 Then $f = ($fDist - $acc) / $aSegLen[$si]
		If $f < 0 Then $f = 0
		If $f > 1 Then $f = 1
		Local $ix = Round($aPoints[$si][0] + ($aPoints[$si + 1][0] - $aPoints[$si][0]) * $f)
		Local $iy = Round($aPoints[$si][1] + ($aPoints[$si + 1][1] - $aPoints[$si][1]) * $f)
		_MouseMoveAbs($ix, $iy)
		If $iDurationMs > 0 Then
			Local $iTarget = $iDurationMs * $s / $iSteps
			Local $iWait = $iTarget - TimerDiff($t0)
			If $iWait > 1 Then Sleep($iWait)
		EndIf
	Next
	_MouseMoveAbs($aPoints[$iCount - 1][0], $aPoints[$iCount - 1][1])
EndFunc

Func _CmdInputMove($p)
	If Not _Has($p, "x") Or Not _Has($p, "y") Then
		_Fail("USAGE_ERROR", "x and y are required")
		Return
	EndIf
	Local $iX = Round(_ToNum(_Get($p, "x", 0)))
	Local $iY = Round(_ToNum(_Get($p, "y", 0)))
	Local $aPos = _CursorPos()
	Local $iFromX = 0, $iFromY = 0
	If Not @error Then
		$iFromX = $aPos[0]
		$iFromY = $aPos[1]
	EndIf
	Local $iDuration = _ToNum(_Get($p, "durationMs", 0), 0)
	If Not _AfAssertInputAllowed(_AfWindowAtPoint($iX, $iY)) Then Return
	If $iDuration > 0 Then
		Local $iSteps = _ToNum(_Get($p, "steps", 0), 0)
		If $iSteps <= 0 Then $iSteps = Round($iDuration / 10) + 1
		If $iSteps > 2000 Then $iSteps = 2000
		_MoveSmooth($iFromX, $iFromY, $iX, $iY, $iDuration, $iSteps)
	Else
		_MouseMoveAbs($iX, $iY)
	EndIf
	Local $d = _NewDict()
	$d.Item("x") = $iX
	$d.Item("y") = $iY
	_Ok($d)
EndFunc

Func _CmdInputDrag($p)
	Local $vFrom = _Get($p, "from", 0)
	Local $vTo = _Get($p, "to", 0)
	If Not IsObj($vFrom) Or Not IsObj($vTo) Then
		_Fail("USAGE_ERROR", "from and to objects with x and y are required")
		Return
	EndIf
	Local $iFromX = Round(_ToNum(_Get($vFrom, "x", 0)))
	Local $iFromY = Round(_ToNum(_Get($vFrom, "y", 0)))
	Local $iToX = Round(_ToNum(_Get($vTo, "x", 0)))
	Local $iToY = Round(_ToNum(_Get($vTo, "y", 0)))
	Local $iDuration = _ToNum(_Get($p, "durationMs", 300), 300)
	If $iDuration <= 0 Then $iDuration = 300
	Local $iSteps = _ToNum(_Get($p, "steps", 0), 0)
	If $iSteps <= 0 Then
		$iSteps = Round($iDuration / 8)
		If $iSteps < 20 Then $iSteps = 20
	EndIf
	If $iSteps > 2000 Then $iSteps = 2000
	Local $sButton = _Get($p, "button", "left")
	If Not IsString($sButton) Then $sButton = "left"
	Local $iFlag = _MouseButtonFlags($sButton)
	If $iFlag = 0 Then
		_Fail("USAGE_ERROR", "unsupported mouse button: " & $sButton)
		Return
	EndIf
	Local $aMods = _ParseMods(_Get($p, "mods", ""))
	_MouseMoveAbs($iFromX, $iFromY)
	Sleep(40)
	_ModsDown($aMods)
	_MouseDown($iFlag, 0)
	Sleep(30)
	_MoveSmooth($iFromX, $iFromY, $iToX, $iToY, $iDuration, $iSteps)
	Sleep(40)
	_MouseUp($iFlag, 0)
	Sleep(15)
	_ModsUp($aMods)
	Local $d = _NewDict()
	Local $dFrom = _NewDict()
	$dFrom.Item("x") = $iFromX
	$dFrom.Item("y") = $iFromY
	Local $dTo = _NewDict()
	$dTo.Item("x") = $iToX
	$dTo.Item("y") = $iToY
	$d.Item("from") = $dFrom
	$d.Item("to") = $dTo
	$d.Item("durationMs") = $iDuration
	$d.Item("steps") = $iSteps
	_Ok($d)
EndFunc

Func _CmdInputStroke($p)
	Local $vPoints = _Get($p, "points", Null)
	If Not IsArray($vPoints) Or UBound($vPoints) < 2 Then
		_Fail("USAGE_ERROR", "points must be an array of at least two {x,y} points")
		Return
	EndIf
	Local $aPts[UBound($vPoints)][2]
	For $i = 0 To UBound($vPoints) - 1
		Local $vPt = $vPoints[$i]
		If Not IsObj($vPt) Or Not _Has($vPt, "x") Or Not _Has($vPt, "y") Then
			_Fail("USAGE_ERROR", "points[" & $i & "] requires numeric x and y")
			Return
		EndIf
		$aPts[$i][0] = Round(_ToNum(_Get($vPt, "x", 0)))
		$aPts[$i][1] = Round(_ToNum(_Get($vPt, "y", 0)))
	Next
	Local $iDuration = _ToNum(_Get($p, "durationMs", 300), 300)
	If $iDuration <= 0 Then $iDuration = 300
	Local $iSteps = _ToNum(_Get($p, "steps", 0), 0)
	If $iSteps <= 0 Then
		$iSteps = Round($iDuration / 8)
		If $iSteps < 20 Then $iSteps = 20
	EndIf
	If $iSteps > 2000 Then $iSteps = 2000
	Local $sButton = _Get($p, "button", "left")
	If Not IsString($sButton) Then $sButton = "left"
	Local $iFlag = _MouseButtonFlags($sButton)
	If $iFlag = 0 Then
		_Fail("USAGE_ERROR", "unsupported mouse button: " & $sButton)
		Return
	EndIf
	Local $aMods = _ParseMods(_Get($p, "mods", ""))
	_MouseMoveAbs($aPts[0][0], $aPts[0][1])
	Sleep(40)
	_ModsDown($aMods)
	_MouseDown($iFlag, 0)
	Sleep(30)
	_MoveStrokePath($aPts, $iDuration, $iSteps)
	Sleep(40)
	_MouseUp($iFlag, 0)
	Sleep(15)
	_ModsUp($aMods)
	Local $d = _NewDict()
	$d.Item("pointCount") = UBound($aPts)
	$d.Item("durationMs") = $iDuration
	$d.Item("steps") = $iSteps
	$d.Item("button") = $sButton
	Local $dStart = _NewDict()
	$dStart.Item("x") = $aPts[0][0]
	$dStart.Item("y") = $aPts[0][1]
	Local $dEnd = _NewDict()
	$dEnd.Item("x") = $aPts[UBound($aPts) - 1][0]
	$dEnd.Item("y") = $aPts[UBound($aPts) - 1][1]
	$d.Item("start") = $dStart
	$d.Item("end") = $dEnd
	_Ok($d)
EndFunc

Func _CmdInputKey($p)
	Local $vKeys = _Get($p, "keys", "")
	Local $aKeys[0]
	If IsString($vKeys) Then
		If StringStripWS($vKeys, 8) <> "" Then _Push($aKeys, $vKeys)
	ElseIf IsArray($vKeys) Then
		For $i = 0 To UBound($vKeys) - 1
			_Push($aKeys, String($vKeys[$i]))
		Next
	EndIf
	If UBound($aKeys) = 0 Then
		_Fail("USAGE_ERROR", "keys must be a non-empty string or string array")
		Return
	EndIf
	If Not _AfAssertInputAllowed(_GetForeground()) Then Return
	Local $iDelay = _ToNum(_Get($p, "delayMs", 40), 40)
	If $iDelay < 0 Then $iDelay = 0
	For $i = 0 To UBound($aKeys) - 1
		If Not _PressCombo($aKeys[$i]) Then
			_Fail("USAGE_ERROR", "unsupported key: " & $aKeys[$i])
			Return
		EndIf
		If $i < UBound($aKeys) - 1 And $iDelay > 0 Then Sleep($iDelay)
	Next
	Local $d = _NewDict()
	$d.Item("ok") = True
	_Ok($d)
EndFunc

; Type text using a clipboard paste. Returns True when the paste was issued.
; The clipboard is intentionally left holding the typed text: restoring the
; previous content immediately after Ctrl+V races with the target application
; reading the clipboard and can paste stale text instead.
Func _TypeViaClipboard($sText)
	ClipPut($sText)
	If @error Then Return False
	Sleep(60)
	_KeyDownVk(0x11, False)
	Sleep(15)
	_KeyDownVk(0x56, False)
	Sleep(25)
	_KeyUpVk(0x56, False)
	Sleep(15)
	_KeyUpVk(0x11, False)
	Sleep(150)
	Return True
EndFunc

Func _TypeViaSendInput($sText)
	Local $iLen = StringLen($sText)
	For $i = 1 To $iLen
		Local $sCh = StringMid($sText, $i, 1)
		Local $iCode = AscW($sCh)
		If $iCode < 0 Then $iCode += 65536
		If $sCh = @CR Then ContinueLoop
		If $sCh = @LF Then
			_KeyDownVk(0x0D, False)
			Sleep(15)
			_KeyUpVk(0x0D, False)
		ElseIf $sCh = @TAB Then
			_KeyDownVk(0x09, False)
			Sleep(15)
			_KeyUpVk(0x09, False)
		Else
			_SendUnicodeChar($iCode, True)
			Sleep(4)
			_SendUnicodeChar($iCode, False)
		EndIf
		Sleep(4)
	Next
	Return True
EndFunc

Func _CmdInputType($p)
	Local $vText = _Get($p, "text", Null)
	If IsKeyword($vText) Or Not IsString($vText) Then
		_Fail("USAGE_ERROR", "text (string) is required")
		Return
	EndIf
	Local $sText = $vText
	If $sText = "" Then
		Local $d = _NewDict()
		$d.Item("ok") = True
		_Ok($d)
		Return
	EndIf
	Local $sMethod = StringLower(StringStripWS(_Get($p, "method", "auto"), 8))
	If $sMethod = "" Then $sMethod = "auto"
	If $sMethod <> "auto" And $sMethod <> "send" And $sMethod <> "clipboard" Then
		_Fail("USAGE_ERROR", "method must be one of: auto, send, clipboard")
		Return
	EndIf
	If Not _AfAssertInputAllowed(_GetForeground()) Then Return
	Local $iDelay = _ToNum(_Get($p, "delayMs", 0), 0)
	Local $bAscii = True
	For $i = 1 To StringLen($sText)
		If AscW(StringMid($sText, $i, 1)) > 126 Or AscW(StringMid($sText, $i, 1)) < 32 Then
			If AscW(StringMid($sText, $i, 1)) <> 9 And AscW(StringMid($sText, $i, 1)) <> 10 And AscW(StringMid($sText, $i, 1)) <> 13 Then
				$bAscii = False
				ExitLoop
			EndIf
		EndIf
	Next
	Local $bOk = True
	If $sMethod = "clipboard" Then
		$bOk = _TypeViaClipboard($sText)
	ElseIf $sMethod = "send" Then
		$bOk = _TypeViaSendInput($sText)
	Else
		If $bAscii Then
			$bOk = _TypeViaSendInput($sText)
		Else
			$bOk = _TypeViaClipboard($sText)
		EndIf
	EndIf
	If Not $bOk Then
		_Fail("EXECUTOR_ERROR", "failed to type text")
		Return
	EndIf
	If $iDelay > 0 Then Sleep($iDelay)
	Local $d = _NewDict()
	$d.Item("ok") = True
	_Ok($d)
EndFunc
