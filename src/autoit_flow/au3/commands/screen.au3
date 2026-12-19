; screen.capture / screen.info commands.

#include-once

; Returns monitors with the primary monitor first, so index 1 is the primary
; display. Each entry: [x, y, width, height, primary(bool)].
Func _GetMonitors()
	Local $aMons = _WinAPI_EnumDisplayMonitors()
	Local $aRest[0]
	If @error Or Not IsArray($aMons) Then Return $aRest
	Local $iCount = $aMons[0][0]
	Local $aPrimary = 0
	For $i = 1 To $iCount
		Local $aInfo = _WinAPI_GetMonitorInfo($aMons[$i][0])
		If @error Or Not IsArray($aInfo) Then ContinueLoop
		; $aInfo[0] is the full display rectangle (rcMonitor); $aInfo[1] is the work
		; area (rcWork), which excludes the taskbar. Screenshots and screen
		; coordinates must use the full display rectangle.
		Local $tRect = $aInfo[0]
		Local $iX = DllStructGetData($tRect, 1)
		Local $iY = DllStructGetData($tRect, 2)
		Local $iR = DllStructGetData($tRect, 3)
		Local $iB = DllStructGetData($tRect, 4)
		Local $bPrimary = ($aInfo[2] = 1)
		Local $aEntry[5] = [$iX, $iY, $iR - $iX, $iB - $iY, $bPrimary]
		If $bPrimary Then
			$aPrimary = $aEntry
		Else
			_Push($aRest, $aEntry)
		EndIf
	Next
	If IsArray($aPrimary) Then
		Local $aOut[0]
		_Push($aOut, $aPrimary)
		For $i = 0 To UBound($aRest) - 1
			_Push($aOut, $aRest[$i])
		Next
		Return $aOut
	EndIf
	Return $aRest
EndFunc

Func _GetDpi()
	Local $iDx = 96, $iDy = 96
	Local $aDc = DllCall("user32.dll", "handle", "GetDC", "hwnd", 0)
	If Not @error And $aDc[0] <> 0 Then
		Local $aX = DllCall("gdi32.dll", "int", "GetDeviceCaps", "handle", $aDc[0], "int", 88) ; LOGPIXELSX
		Local $aY = DllCall("gdi32.dll", "int", "GetDeviceCaps", "handle", $aDc[0], "int", 90) ; LOGPIXELSY
		If Not @error And $aX[0] > 0 Then $iDx = $aX[0]
		If Not @error And $aY[0] > 0 Then $iDy = $aY[0]
		DllCall("user32.dll", "int", "ReleaseDC", "hwnd", 0, "handle", $aDc[0])
	EndIf
	Local $d = _NewDict()
	$d.Item("x") = $iDx
	$d.Item("y") = $iDy
	Return $d
EndFunc

Func _CmdScreenInfo($p)
	Local $aMons = _GetMonitors()
	Local $aOut[0]
	For $i = 0 To UBound($aMons) - 1
		Local $d = _NewDict()
		Local $aM = $aMons[$i]
		$d.Item("index") = $i + 1
		$d.Item("x") = $aM[0]
		$d.Item("y") = $aM[1]
		$d.Item("width") = $aM[2]
		$d.Item("height") = $aM[3]
		$d.Item("primary") = $aM[4]
		_Push($aOut, $d)
	Next
	Local $dRes = _NewDict()
	$dRes.Item("monitors") = $aOut
	_Ok($dRes)
EndFunc

Func _CmdScreenCapture($p)
	Local $sOutput = _Get($p, "output", "")
	If Not IsString($sOutput) Or StringStripWS($sOutput, 8) = "" Then
		_Fail("USAGE_ERROR", "output (absolute png path) is required")
		Return
	EndIf
	If Not StringRegExp($sOutput, '^(?:[A-Za-z]:[\\/]|\\\\)') Then
		_Fail("USAGE_ERROR", "output must be an absolute path: " & $sOutput)
		Return
	EndIf
	Local $sDir = StringRegExpReplace($sOutput, '[\\/][^\\/]+$', '')
	If $sDir <> '' Then _EnsureDir($sDir)
	Local $iX = 0, $iY = 0, $iW = 0, $iH = 0, $iMonitor = 0
	Local $bHwndGiven = _Has($p, "hwnd") And _ToNum(_Get($p, "hwnd", 0), 0) > 0
	Local $bRectGiven = _Has($p, "rect") And IsObj(_Get($p, "rect", 0))
	Local $bMonitorGiven = _Has($p, "monitor")
	If $bHwndGiven And $bMonitorGiven Then
		_Fail("USAGE_ERROR", "window/hwnd and monitor cannot be combined; pass window with optional rect, or monitor")
		Return
	EndIf
	If $bRectGiven And $bMonitorGiven And Not $bHwndGiven Then
		_Fail("USAGE_ERROR", "rect and monitor cannot be combined; rect is absolute virtual-desktop coordinates")
		Return
	EndIf
	If $bHwndGiven Then
		Local $h = _ToHwnd(_Get($p, "hwnd", 0))
		If Not _WindowExists($h) Then
			_Fail("TARGET_NOT_FOUND", "window not found: hwnd " & Number($h))
			Return
		EndIf
		If _WinMinimized($h) Then
			_Fail("USAGE_ERROR", "cannot capture a minimized window; restore it first")
			Return
		EndIf
		Local $aRect = _WinVisibleRect($h)
		$iX = $aRect[0]
		$iY = $aRect[1]
		$iW = $aRect[2] - $aRect[0]
		$iH = $aRect[3] - $aRect[1]
		If $bRectGiven Then
			; Relative to the window's visible frame; clip to the window.
			Local $dRect = _Get($p, "rect", 0)
			Local $iRx = Int(_ToNum(_Get($dRect, "x", 0)))
			Local $iRy = Int(_ToNum(_Get($dRect, "y", 0)))
			Local $iRw = Int(_ToNum(_Get($dRect, "width", 0)))
			Local $iRh = Int(_ToNum(_Get($dRect, "height", 0)))
			If $iRw <= 0 Or $iRh <= 0 Then
				_Fail("USAGE_ERROR", "rect width and height must be positive")
				Return
			EndIf
			If $iRx < 0 Then
				$iRw += $iRx
				$iRx = 0
			EndIf
			If $iRy < 0 Then
				$iRh += $iRy
				$iRy = 0
			EndIf
			If $iRx + $iRw > $iW Then $iRw = $iW - $iRx
			If $iRy + $iRh > $iH Then $iRh = $iH - $iRy
			If $iRw <= 0 Or $iRh <= 0 Then
				_Fail("USAGE_ERROR", "rect is outside the target window")
				Return
			EndIf
			$iX = $iX + $iRx
			$iY = $iY + $iRy
			$iW = $iRw
			$iH = $iRh
		EndIf
	ElseIf $bRectGiven Then
		Local $dRect = _Get($p, "rect", 0)
		$iX = Int(_ToNum(_Get($dRect, "x", 0)))
		$iY = Int(_ToNum(_Get($dRect, "y", 0)))
		$iW = Int(_ToNum(_Get($dRect, "width", 0)))
		$iH = Int(_ToNum(_Get($dRect, "height", 0)))
		If $iW <= 0 Or $iH <= 0 Then
			_Fail("USAGE_ERROR", "rect width and height must be positive")
			Return
		EndIf
	Else
		Local $aMons = _GetMonitors()
		Local $iIdx = 1
		If _Has($p, "monitor") Then $iIdx = Int(_ToNum(_Get($p, "monitor", 1), 1))
		If $iIdx < 1 Or $iIdx > UBound($aMons) Then
			_Fail("USAGE_ERROR", "monitor index out of range: " & $iIdx)
			Return
		EndIf
		Local $aM = $aMons[$iIdx - 1]
		$iX = $aM[0]
		$iY = $aM[1]
		$iW = $aM[2]
		$iH = $aM[3]
		$iMonitor = $iIdx
	EndIf
	If $iW <= 0 Or $iH <= 0 Then
		_Fail("USAGE_ERROR", "capture rectangle has zero size")
		Return
	EndIf
	; _ScreenCapture_Capture takes inclusive right/bottom coordinates.
	Local $bSaved = _ScreenCapture_Capture($sOutput, $iX, $iY, $iX + $iW - 1, $iY + $iH - 1, False)
	If @error Or Not $bSaved Or Not FileExists($sOutput) Then
		_Fail("EXECUTOR_ERROR", "screen capture failed (output: " & $sOutput & ")")
		Return
	EndIf
	Local $d = _NewDict()
	$d.Item("path") = $sOutput
	$d.Item("x") = $iX
	$d.Item("y") = $iY
	$d.Item("width") = $iW
	$d.Item("height") = $iH
	If $iMonitor > 0 Then $d.Item("monitor") = $iMonitor
	$d.Item("dpi") = _GetDpi()
	_Ok($d)
EndFunc
