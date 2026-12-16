; control.click / control.settext commands.

#include-once

Global $g_aCtlHwnds[1] = [0]
Global $g_iCtlId = -1
Global $g_sCtlClass = ""
Global $g_sCtlText = ""
Global $g_bCtlHasId = False
Global $g_bCtlHasClass = False
Global $g_bCtlHasText = False
Global $g_hCtlFound = 0

Func _AfEnumChildCb($hWnd, $lParam)
	If $g_hCtlFound <> 0 Then Return 0
	Local $bMatch = True
	If $g_bCtlHasId Then
		Local $aId = DllCall("user32.dll", "int", "GetDlgCtrlID", "hwnd", $hWnd)
		If @error Or $aId[0] <> $g_iCtlId Then $bMatch = False
	EndIf
	If $bMatch And $g_bCtlHasClass Then
		If StringLower(_WinClass($hWnd)) <> StringLower($g_sCtlClass) Then $bMatch = False
	EndIf
	If $bMatch And $g_bCtlHasText Then
		Local $sT = _ControlText($hWnd)
		If StringInStr(StringLower($sT), StringLower($g_sCtlText)) = 0 Then $bMatch = False
	EndIf
	If $bMatch Then
		$g_hCtlFound = $hWnd
		Return 0
	EndIf
	Return 1
EndFunc

; Resolve a child control by controlId / class / text. Returns 0 on failure.
Func _FindControl($hParent, $iControlId, $sClass, $sText)
	Local $bHasId = False
	If $iControlId <> -1 Then $bHasId = True
	If Not $bHasId And $sClass = "" And $sText = "" Then Return 0
	$g_bCtlHasId = $bHasId
	$g_bCtlHasClass = ($sClass <> "")
	$g_bCtlHasText = ($sText <> "")
	$g_iCtlId = $iControlId
	$g_sCtlClass = $sClass
	$g_sCtlText = $sText
	$g_hCtlFound = 0
	; Check the direct-child / descendant tree via EnumChildWindows (includes grandchildren).
	Local $hProc = DllCallbackRegister("_AfEnumChildCb", "bool", "hwnd;lparam")
	If $hProc = 0 Then Return 0
	DllCall("user32.dll", "bool", "EnumChildWindows", "hwnd", $hParent, "ptr", DllCallbackGetPtr($hProc), "lparam", 0)
	DllCallbackFree($hProc)
	Return $g_hCtlFound
EndFunc

; Reads controlId/class/text params and returns the handle; fails when unresolved.
Func _ResolveControlParam($p)
	Local $hWin = _GetValidWindow($p)
	If $hWin = 0 Then Return 0
	Local $iId = -1
	Local $bGiven = False
	If _Has($p, "controlId") Then
		$iId = Int(_ToNum(_Get($p, "controlId", 0), 0))
		$bGiven = True
	EndIf
	Local $sClass = ""
	If IsString(_Get($p, "class", "")) Then $sClass = StringStripWS(_Get($p, "class", ""), 8)
	Local $sText = ""
	If IsString(_Get($p, "text", "")) Then $sText = _Get($p, "text", "")
	If Not $bGiven And $sClass = "" And $sText = "" Then
		_Fail("USAGE_ERROR", "at least one of controlId, class or text is required")
		Return 0
	EndIf
	Local $hCtl = _FindControl($hWin, $iId, $sClass, $sText)
	If $hCtl = 0 Then
		_Fail("TARGET_NOT_FOUND", "control not found in window hwnd " & Number($hWin))
		Return 0
	EndIf
	Return $hCtl
EndFunc

Func _CmdControlClick($p)
	Local $hCtl = _ResolveControlParam($p)
	If $hCtl = 0 Then Return
	Local $sButton = _Get($p, "button", "left")
	If Not IsString($sButton) Or $sButton = "" Then $sButton = "left"
	Local $a = ControlClick("", "", $hCtl, $sButton, 1)
	If @error Or $a = 0 Then
		_Fail("EXECUTOR_ERROR", "ControlClick failed for control hwnd " & Number($hCtl))
		Return
	EndIf
	Local $d = _NewDict()
	$d.Item("ok") = True
	_Ok($d)
EndFunc

Func _CmdControlSetText($p)
	Local $hCtl = _ResolveControlParam($p)
	If $hCtl = 0 Then Return
	Local $vValue = _Get($p, "value", Null)
	If IsKeyword($vValue) Or Not IsString($vValue) Then
		_Fail("USAGE_ERROR", "value (string) is required")
		Return
	EndIf
	Local $a = ControlSetText("", "", $hCtl, $vValue)
	If @error Or $a = 0 Then
		_Fail("EXECUTOR_ERROR", "ControlSetText failed for control hwnd " & Number($hCtl))
		Return
	EndIf
	Local $d = _NewDict()
	$d.Item("ok") = True
	_Ok($d)
EndFunc
