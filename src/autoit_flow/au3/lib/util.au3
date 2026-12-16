; Shared helpers for the AutoIt Flow executor (ASCII source only).

#include-once

Global $g_sReqFile = ""
Global $g_sRespFile = ""
Global $g_bOk = False
Global $g_vData = 0
Global $g_sErrCode = ""
Global $g_sErrMsg = ""

Global $g_dProcNameCache = 0
Global $g_dProcPathCache = 0

Func _Ok($vData)
	$g_bOk = True
	$g_vData = $vData
	Return 1
EndFunc

Func _Fail($sCode, $sMsg)
	$g_bOk = False
	$g_sErrCode = $sCode
	$g_sErrMsg = $sMsg
	Return 0
EndFunc

Func _NewDict()
	Local $d = ObjCreate("Scripting.Dictionary")
	$d.CompareMode = 0
	Return $d
EndFunc

Func _EmptyArr()
	Local $a[0]
	Return $a
EndFunc

Func _Get($dObj, $sKey, $vDefault = 0)
	If IsObj($dObj) Then
		If $dObj.Exists($sKey) Then Return $dObj.Item($sKey)
	EndIf
	Return $vDefault
EndFunc

Func _Has($dObj, $sKey)
	If IsObj($dObj) Then Return $dObj.Exists($sKey)
	Return False
EndFunc

Func _Push(ByRef $aArray, $vValue)
	Local $iN = UBound($aArray)
	ReDim $aArray[$iN + 1]
	$aArray[$iN] = $vValue
EndFunc

Func _ToNum($v, $fDefault = 0)
	If IsNumber($v) Then Return $v
	If IsString($v) Then
		Local $s = StringStripWS($v, 8)
		If StringRegExp($s, '^-?[0-9]+(\.[0-9]+)?$') Then Return Number($s)
	EndIf
	Return $fDefault
EndFunc

Func _ToBool($v, $bDefault = False)
	If IsBool($v) Then Return $v
	If IsNumber($v) Then Return ($v <> 0)
	If IsString($v) Then
		Local $s = StringLower(StringStripWS($v, 8))
		If $s = "true" Or $s = "1" Or $s = "yes" Then Return True
		If $s = "false" Or $s = "0" Or $s = "no" Then Return False
	EndIf
	Return $bDefault
EndFunc

Func _ToHwnd($v)
	If IsNumber($v) Then
		If $v = 0 Then Return 0
		; AutoIt Win* functions require a real HWnd type (a plain number would
		; be treated as a window title). HWnd() returns 0 for stale handles, so
		; fall back to the raw number: _WindowExists then reports
		; TARGET_NOT_FOUND instead of USAGE_ERROR.
		Local $h = HWnd($v)
		If $h <> 0 Then Return $h
		Return Number($v)
	EndIf
	If IsString($v) Then
		Local $s = StringStripWS($v, 8)
		If StringRegExp($s, '^[0-9]+$') Then
			Local $n = Number($s)
			Local $h = HWnd($n)
			If $h <> 0 Then Return $h
			Return $n
		EndIf
		If StringRegExp($s, '^0[xX][0-9A-Fa-f]+$') Then
			Local $n = Dec(StringMid($s, 3))
			Local $h = HWnd($n)
			If $h <> 0 Then Return $h
			Return $n
		EndIf
	EndIf
	Return 0
EndFunc

; Reads params.hwnd; fails with USAGE_ERROR when missing/invalid.
Func _GetHwndParam($dParams)
	If Not _Has($dParams, "hwnd") Then
		_Fail("USAGE_ERROR", "hwnd is required")
		Return 0
	EndIf
	Local $h = _ToHwnd(_Get($dParams, "hwnd", 0))
	If $h = 0 Then
		_Fail("USAGE_ERROR", "hwnd must be a non-zero number")
		Return 0
	EndIf
	Return $h
EndFunc

; Reads params.hwnd, validates that the window still exists.
Func _GetValidWindow($dParams)
	Local $h = _GetHwndParam($dParams)
	If $h = 0 Then Return 0
	If Not _WindowExists($h) Then
		_Fail("TARGET_NOT_FOUND", "window not found: hwnd " & Number($h))
		Return 0
	EndIf
	Return $h
EndFunc

Func _WindowExists($h)
	If $h = 0 Then Return False
	Local $a = DllCall("user32.dll", "bool", "IsWindow", "hwnd", $h)
	If @error Then Return False
	Return $a[0] <> 0
EndFunc

Func _EnsureDir($sDir)
	Local $s = StringRegExpReplace(StringStripWS($sDir, 3), '[\\/]+$', '')
	If $s = '' Then Return True
	If StringLen($s) = 2 And StringRight($s, 1) = ":" Then Return True
	If FileExists($s) Then Return True
	Local $sParent = StringRegExpReplace($s, '[\\/][^\\/]+$', '')
	If $sParent <> $s And $sParent <> '' Then _EnsureDir($sParent)
	If FileExists($s) Then Return True
	Return DirCreate($s) <> 0
EndFunc

Func _ReadUtf8($sPath)
	Local $h = FileOpen($sPath, 0 + 256)
	If $h = -1 Then Return SetError(1, 0, "")
	Local $s = FileRead($h)
	FileClose($h)
	Return $s
EndFunc

Func _WriteUtf8($sPath, $sText)
	Local $h = FileOpen($sPath, 2 + 256)
	If $h = -1 Then Return False
	FileWrite($h, $sText)
	FileClose($h)
	Return True
EndFunc

Func _BaseName($sPath)
	If $sPath = "" Then Return ""
	Return StringRegExpReplace($sPath, '^.*[\\/]', '')
EndFunc

Func _ProcExeName($iPid)
	If Not IsObj($g_dProcNameCache) Then $g_dProcNameCache = _NewDict()
	Local $sKey = String($iPid)
	If $g_dProcNameCache.Exists($sKey) Then Return $g_dProcNameCache.Item($sKey)
	Local $sName = ""
	If $iPid > 0 Then
		$sName = _BaseName(_WinAPI_GetProcessFileName($iPid))
	EndIf
	$g_dProcNameCache.Item($sKey) = $sName
	Return $sName
EndFunc

Func _ProcFullPath($iPid)
	If Not IsObj($g_dProcPathCache) Then $g_dProcPathCache = _NewDict()
	Local $sKey = String($iPid)
	If $g_dProcPathCache.Exists($sKey) Then Return $g_dProcPathCache.Item($sKey)
	Local $sPath = ""
	If $iPid > 0 Then $sPath = _WinAPI_GetProcessFileName($iPid)
	$g_dProcPathCache.Item($sKey) = $sPath
	Return $sPath
EndFunc

; Case-insensitive process-name match; ".exe" may be omitted on either side.
Func _ProcNameMatches($sName, $sFilter)
	Local $a = StringLower(StringStripWS($sName, 8))
	Local $b = StringLower(StringStripWS($sFilter, 8))
	If $b = "" Then Return False
	If $a = $b Then Return True
	Local $a2 = $a, $b2 = $b
	If StringRight($a2, 4) <> ".exe" Then $a2 &= ".exe"
	If StringRight($b2, 4) <> ".exe" Then $b2 &= ".exe"
	Return $a2 = $b2
EndFunc

Func _WinText($h)
	Local $a = DllCall("user32.dll", "int", "GetWindowTextW", "hwnd", $h, "wstr", "", "int", 4096)
	If @error Or $a[0] <= 0 Then Return ""
	Return $a[2]
EndFunc

Func _WinClass($h)
	Local $a = DllCall("user32.dll", "int", "GetClassNameW", "hwnd", $h, "wstr", "", "int", 512)
	If @error Or $a[0] <= 0 Then Return ""
	Return $a[2]
EndFunc

Func _WinVisible($h)
	Local $a = DllCall("user32.dll", "bool", "IsWindowVisible", "hwnd", $h)
	If @error Then Return False
	Return $a[0] <> 0
EndFunc

Func _WinMinimized($h)
	Local $a = DllCall("user32.dll", "bool", "IsIconic", "hwnd", $h)
	If @error Then Return False
	Return $a[0] <> 0
EndFunc

Func _WinEnabled($h)
	Local $a = DllCall("user32.dll", "bool", "IsWindowEnabled", "hwnd", $h)
	If @error Then Return False
	Return $a[0] <> 0
EndFunc

Func _GetForeground()
	Local $a = DllCall("user32.dll", "hwnd", "GetForegroundWindow")
	If @error Then Return 0
	Return $a[0]
EndFunc

Func _WinPid($h)
	Local $a = DllCall("user32.dll", "dword", "GetWindowThreadProcessId", "hwnd", $h, "dword*", 0)
	If @error Then Return 0
	Return $a[2]
EndFunc

Func _WinRect($h)
	Local $tRect = DllStructCreate("long Left;long Top;long Right;long Bottom")
	Local $a = DllCall("user32.dll", "bool", "GetWindowRect", "hwnd", $h, "struct*", $tRect)
	If @error Or Not $a[0] Then Return SetError(1, 0, 0)
	Local $aRet[4] = [DllStructGetData($tRect, "Left"), DllStructGetData($tRect, "Top"), DllStructGetData($tRect, "Right"), DllStructGetData($tRect, "Bottom")]
	Return $aRet
EndFunc

; Visible on-screen rect: DWM extended frame bounds when available (excludes
; the invisible resize border / drop shadow of Win10/11 windows), otherwise
; GetWindowRect. Returns [left, top, right, bottom] in physical pixels.
Func _WinVisibleRect($h)
	If Not _WinMinimized($h) Then
		Local $tRect = DllStructCreate("long Left;long Top;long Right;long Bottom")
		Local $a = DllCall("dwmapi.dll", "long", "DwmGetWindowAttribute", "hwnd", $h, "dword", 9, "struct*", $tRect, "dword", 16)
		If Not @error And $a[0] = 0 Then
			Local $aRet[4] = [DllStructGetData($tRect, "Left"), DllStructGetData($tRect, "Top"), DllStructGetData($tRect, "Right"), DllStructGetData($tRect, "Bottom")]
			If ($aRet[2] - $aRet[0]) > 0 And ($aRet[3] - $aRet[1]) > 0 Then Return $aRet
		EndIf
	EndIf
	Local $aFallback = _WinRect($h)
	If @error Then
		Local $aZero[4] = [0, 0, 0, 0]
		Return $aZero
	EndIf
	Return $aFallback
EndFunc

; Screen text of a child control (works across processes for standard controls).
Func _ControlText($h)
	Local $tBuf = DllStructCreate("wchar Text[1024]")
	Local $a = DllCall("user32.dll", "lresult", "SendMessageTimeoutW", "hwnd", $h, "uint", 0x000D, "wparam", 1024, "ptr", DllStructGetPtr($tBuf), "uint", 2, "uint", 100, "dword*", 0)
	If Not @error And $a[0] <> 0 Then Return DllStructGetData($tBuf, "Text")
	Return _WinText($h)
EndFunc
