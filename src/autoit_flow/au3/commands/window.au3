; window.* and cursor.position commands.

#include-once

Global $g_aEnumHwnds[1] = [0]

Func _AfEnumWindowsCb($hWnd, $lParam)
	$g_aEnumHwnds[0] += 1
	ReDim $g_aEnumHwnds[$g_aEnumHwnds[0] + 1]
	$g_aEnumHwnds[$g_aEnumHwnds[0]] = $hWnd
	Return 1
EndFunc

Func _EnumTopWindows()
	Local $aOut[0]
	$g_aEnumHwnds[0] = 0
	Local $hProc = DllCallbackRegister("_AfEnumWindowsCb", "bool", "hwnd;lparam")
	If $hProc = 0 Then Return SetError(1, 0, $aOut)
	DllCall("user32.dll", "bool", "EnumWindows", "ptr", DllCallbackGetPtr($hProc), "lparam", 0)
	DllCallbackFree($hProc)
	Local $iN = $g_aEnumHwnds[0]
	If $iN <= 0 Then Return $aOut
	Local $aList[$iN]
	For $i = 1 To $iN
		$aList[$i - 1] = $g_aEnumHwnds[$i]
	Next
	Return $aList
EndFunc

Func _WindowInfo($h)
	Local $d = _NewDict()
	Local $aRect = _WinVisibleRect($h)
	Local $iPid = _WinPid($h)
	Local $iLeft = $aRect[0], $iTop = $aRect[1], $iRight = $aRect[2], $iBottom = $aRect[3]
	$d.Item("hwnd") = Number($h)
	$d.Item("title") = _WinText($h)
	$d.Item("class") = _WinClass($h)
	$d.Item("process") = _ProcExeName($iPid)
	$d.Item("pid") = $iPid
	$d.Item("x") = $iLeft
	$d.Item("y") = $iTop
	$d.Item("width") = $iRight - $iLeft
	$d.Item("height") = $iBottom - $iTop
	Local $dRect = _NewDict()
	$dRect.Item("x") = $iLeft
	$dRect.Item("y") = $iTop
	$dRect.Item("width") = $iRight - $iLeft
	$dRect.Item("height") = $iBottom - $iTop
	$d.Item("rect") = $dRect
	$d.Item("visible") = _WinVisible($h)
	$d.Item("minimized") = _WinMinimized($h)
	$d.Item("active") = (_GetForeground() = $h)
	Return $d
EndFunc

Func _CmdWindowList($p)
	Local $bVisibleOnly = _ToBool(_Get($p, "visibleOnly", True), True)
	; Helper / shell surfaces that are technically top-level windows but never
	; useful automation targets. Only skipped when visibleOnly is in effect.
	Local $dSkip = _NewDict()
	Local $aSkip = ["Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "DV2ControlHost", "ForegroundStaging", "MultitaskingViewFrame", "Windows.UI.Core.CoreWindow", "ApplicationManager_DesktopShellWindow"]
	For $i = 0 To UBound($aSkip) - 1
		$dSkip.Item($aSkip[$i]) = True
	Next
	Local $aHwnds = _EnumTopWindows()
	Local $aOut[0]
	For $i = 0 To UBound($aHwnds) - 1
		Local $h = $aHwnds[$i]
		If Not _WindowExists($h) Then ContinueLoop
		Local $bVis = _WinVisible($h)
		If $bVisibleOnly And Not $bVis Then ContinueLoop
		Local $aRect = _WinVisibleRect($h)
		Local $iW = $aRect[2] - $aRect[0], $iH = $aRect[3] - $aRect[1]
		If $bVisibleOnly And ($iW <= 0 Or $iH <= 0) Then ContinueLoop
		Local $sCls = _WinClass($h)
		If $bVisibleOnly And $dSkip.Exists($sCls) Then ContinueLoop
		_Push($aOut, _WindowInfo($h))
	Next
	Local $dRes = _NewDict()
	$dRes.Item("windows") = $aOut
	_Ok($dRes)
EndFunc

Func _CmdWindowInfo($p)
	Local $h = _GetValidWindow($p)
	If $h = 0 Then Return
	_Ok(_WindowInfo($h))
EndFunc

Func _WaitForeground($h, $iTimeoutMs = 500)
	Local $t0 = TimerInit()
	While TimerDiff($t0) < $iTimeoutMs
		If _GetForeground() = $h Then Return True
		Sleep(20)
	WEnd
	Return (_GetForeground() = $h)
EndFunc

; Best-effort foreground activation that works around the Windows foreground
; lock for processes that did not start the target (executor is spawned fresh
; per command). Tries WinActivate, then an ALT-key unlock, then thread-input
; attachment + SetForegroundWindow/BringWindowToTop.
Func _ForceWindowForeground($h)
	If _GetForeground() = $h Then Return True
	WinActivate($h)
	WinWaitActive($h, "", 1)
	If _GetForeground() = $h Then Return True
	; ALT press/release makes the calling process eligible to change foreground.
	DllCall("user32.dll", "none", "keybd_event", "byte", 0x12, "byte", 0, "dword", 0, "ptr", 0)
	Sleep(25)
	DllCall("user32.dll", "none", "keybd_event", "byte", 0x12, "byte", 0, "dword", 2, "ptr", 0)
	Sleep(25)
	WinActivate($h)
	If WinWaitActive($h, "", 1) Then
		If _GetForeground() = $h Then Return True
	EndIf
	Local $aSelf = DllCall("kernel32.dll", "dword", "GetCurrentThreadId")
	If @error Then Return (_GetForeground() = $h)
	Local $iSelfTid = $aSelf[0]
	Local $aTarget = DllCall("user32.dll", "dword", "GetWindowThreadProcessId", "hwnd", $h, "dword*", 0)
	Local $aFG = DllCall("user32.dll", "dword", "GetWindowThreadProcessId", "hwnd", _GetForeground(), "dword*", 0)
	Local $iTargetTid = 0, $iFGTid = 0
	If Not @error Then
		If UBound($aTarget) >= 1 Then $iTargetTid = $aTarget[0]
		If UBound($aFG) >= 1 Then $iFGTid = $aFG[0]
	EndIf
	If $iFGTid <> 0 Then DllCall("user32.dll", "bool", "AttachThreadInput", "dword", $iSelfTid, "dword", $iFGTid, "bool", True)
	If $iTargetTid <> 0 Then DllCall("user32.dll", "bool", "AttachThreadInput", "dword", $iSelfTid, "dword", $iTargetTid, "bool", True)
	DllCall("user32.dll", "bool", "BringWindowToTop", "hwnd", $h)
	DllCall("user32.dll", "bool", "SetForegroundWindow", "hwnd", $h)
	DllCall("user32.dll", "hwnd", "SetActiveWindow", "hwnd", $h)
	DllCall("user32.dll", "hwnd", "SetFocus", "hwnd", $h)
	If $iTargetTid <> 0 Then DllCall("user32.dll", "bool", "AttachThreadInput", "dword", $iSelfTid, "dword", $iTargetTid, "bool", False)
	If $iFGTid <> 0 Then DllCall("user32.dll", "bool", "AttachThreadInput", "dword", $iSelfTid, "dword", $iFGTid, "bool", False)
	Return _WaitForeground($h, 700)
EndFunc

Func _CmdWindowActivate($p)
	Local $h = _GetValidWindow($p)
	If $h = 0 Then Return
	If _WinMinimized($h) Then
		WinSetState($h, "", 9) ; SW_RESTORE
		Sleep(80)
	EndIf
	If Not _ForceWindowForeground($h) Then
		Local $hForeground = _GetForeground()
		_Fail("EXECUTOR_ERROR", "could not bring window to the foreground (target hwnd " & Number($h) & "; foreground hwnd " & Number($hForeground) & ")")
		Return
	EndIf
	_Ok(_WindowInfo($h))
EndFunc

Func _CmdWindowClose($p)
	Local $h = _GetValidWindow($p)
	If $h = 0 Then Return
	Local $bForce = _ToBool(_Get($p, "force", False), False)
	Local $iPid = _WinPid($h)
	WinClose($h)
	Local $t0 = TimerInit()
	While TimerDiff($t0) < 1500
		If Not _WindowExists($h) Then ExitLoop
		Sleep(50)
	WEnd
	Local $bClosed = Not _WindowExists($h)
	If Not $bClosed And $bForce Then
		If $iPid > 0 And $iPid <> @AutoItPID Then
			ProcessClose($iPid)
			$t0 = TimerInit()
			While TimerDiff($t0) < 2000
				If Not _WindowExists($h) Then ExitLoop
				Sleep(50)
			WEnd
			$bClosed = Not _WindowExists($h)
		EndIf
	EndIf
	Local $d = _NewDict()
	$d.Item("closed") = $bClosed
	_Ok($d)
EndFunc

Func _CmdWindowShow($p)
	Local $h = _GetValidWindow($p)
	If $h = 0 Then Return
	Local $sState = StringLower(StringStripWS(_Get($p, "state", ""), 8))
	Local $iSw
	Switch $sState
		Case "maximize"
			$iSw = 3
		Case "minimize"
			$iSw = 6
		Case "restore"
			$iSw = 9
		Case Else
			_Fail("USAGE_ERROR", "state must be one of: maximize, minimize, restore")
			Return
	EndSwitch
	WinSetState($h, "", $iSw)
	Sleep(80)
	Local $d = _NewDict()
	$d.Item("hwnd") = Number($h)
	_Ok($d)
EndFunc

Func _CmdWindowMove($p)
	Local $h = _GetValidWindow($p)
	If $h = 0 Then Return
	If Not _Has($p, "x") Or Not _Has($p, "y") Or Not _Has($p, "width") Or Not _Has($p, "height") Then
		_Fail("USAGE_ERROR", "x, y, width and height are required")
		Return
	EndIf
	Local $iX = _ToNum(_Get($p, "x", 0))
	Local $iY = _ToNum(_Get($p, "y", 0))
	Local $iW = _ToNum(_Get($p, "width", 0))
	Local $iH = _ToNum(_Get($p, "height", 0))
	If $iW <= 0 Or $iH <= 0 Then
		_Fail("USAGE_ERROR", "width and height must be positive")
		Return
	EndIf
	; WinMove positions the raw Win32 window rect (GetWindowRect). window.info
	; reports the DWM visible frame (excluding the invisible Win10/11 resize
	; border, which the OS may report anywhere from 1 to 8 px depending on window
	; state), so the two can differ slightly for non-maximized windowed apps;
	; full-screen windows and maximized windows have no visible discrepancy.
	Local $iRet = WinMove($h, "", $iX, $iY, $iW, $iH)
	If $iRet = 0 Then
		_Fail("EXECUTOR_ERROR", "WinMove failed for hwnd " & Number($h))
		Return
	EndIf
	Sleep(50)
	Local $d = _NewDict()
	$d.Item("hwnd") = Number($h)
	_Ok($d)
EndFunc

Func _ControlNode($h, $iDepth)
	Local $d = _NewDict()
	Local $aRect = _WinRect($h)
	If @error Then
		Local $aZero[4] = [0, 0, 0, 0]
		$aRect = $aZero
	EndIf
	Local $aId = DllCall("user32.dll", "int", "GetDlgCtrlID", "hwnd", $h)
	Local $iId = 0
	If Not @error Then $iId = $aId[0]
	$d.Item("hwnd") = Number($h)
	$d.Item("class") = _WinClass($h)
	$d.Item("text") = _ControlText($h)
	$d.Item("controlId") = $iId
	$d.Item("x") = $aRect[0]
	$d.Item("y") = $aRect[1]
	$d.Item("width") = $aRect[2] - $aRect[0]
	$d.Item("height") = $aRect[3] - $aRect[1]
	$d.Item("visible") = _WinVisible($h)
	$d.Item("enabled") = _WinEnabled($h)
	$d.Item("depth") = $iDepth
	Return $d
EndFunc

Func _CollectTree($hParent, $iDepth, $iMaxDepth, $iMaxNodes, ByRef $iCount)
	Local $aOut[0]
	If $iDepth > $iMaxDepth Then Return $aOut
	Local $aFirst = DllCall("user32.dll", "hwnd", "GetWindow", "hwnd", $hParent, "uint", 5) ; GW_CHILD
	If @error Then Return $aOut
	Local $hCur = $aFirst[0]
	While $hCur <> 0 And $iCount < $iMaxNodes
		$iCount += 1
		Local $dNode = _ControlNode($hCur, $iDepth)
		If $iDepth < $iMaxDepth And $iCount < $iMaxNodes Then
			Local $aKids = _CollectTree($hCur, $iDepth + 1, $iMaxDepth, $iMaxNodes, $iCount)
			If UBound($aKids) > 0 Then $dNode.Item("children") = $aKids
		EndIf
		_Push($aOut, $dNode)
		Local $aNext = DllCall("user32.dll", "hwnd", "GetWindow", "hwnd", $hCur, "uint", 2) ; GW_HWNDNEXT
		If @error Then ExitLoop
		$hCur = $aNext[0]
	WEnd
	Return $aOut
EndFunc

Func _CmdWindowTree($p)
	Local $h = _GetValidWindow($p)
	If $h = 0 Then Return
	Local $iMaxDepth = _ToNum(_Get($p, "depth", 8), 8)
	If $iMaxDepth < 0 Then $iMaxDepth = 0
	If $iMaxDepth > 32 Then $iMaxDepth = 32
	Local $iMaxNodes = _ToNum(_Get($p, "maxNodes", 500), 500)
	If $iMaxNodes <= 0 Then $iMaxNodes = 500
	If $iMaxNodes > 10000 Then $iMaxNodes = 10000
	Local $iCount = 0
	Local $aControls = _CollectTree($h, 1, $iMaxDepth, $iMaxNodes, $iCount)
	Local $d = _NewDict()
	$d.Item("controls") = $aControls
	_Ok($d)
EndFunc

Func _CursorPos()
	Local $tPt = DllStructCreate("long X;long Y")
	Local $a = DllCall("user32.dll", "bool", "GetCursorPos", "struct*", $tPt)
	If @error Or Not $a[0] Then Return SetError(1, 0, 0)
	Local $aRet[2] = [DllStructGetData($tPt, "X"), DllStructGetData($tPt, "Y")]
	Return $aRet
EndFunc

Func _CmdCursorPosition($p)
	Local $aPos = _CursorPos()
	If @error Then
		_Fail("EXECUTOR_ERROR", "GetCursorPos failed")
		Return
	EndIf
	Local $d = _NewDict()
	$d.Item("x") = $aPos[0]
	$d.Item("y") = $aPos[1]
	_Ok($d)
EndFunc
